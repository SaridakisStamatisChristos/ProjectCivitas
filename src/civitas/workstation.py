"""Offline local workstation: browser presentation, one owned worker, durable period shards."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import threading
from typing import Any
from urllib.parse import parse_qs, urlsplit
import uuid
import webbrowser

from civitas import sdk, visualization as viz
from civitas.experiments import atomic_json, canonical, digest, read_json, runtime, sealed, unseal
from civitas.model import Scenario
from civitas.persistence import config_digest

ID=re.compile(r"[0-9a-f]{32}")
SEGMENT=re.compile(r"[0-9]{6}")
MAX_BODY=2*1024*1024
MAX_PERIODS=10000

class WorkspaceLock:
    """Native advisory lock; released by OS even after process termination."""
    def __init__(self,path: Path):
        self.stream=path.open("a+b")
        try:
            self.stream.seek(0,os.SEEK_END)
            if self.stream.tell()==0:
                self.stream.write(b"\0"); self.stream.flush()
            self.stream.seek(0)
            if os.name=="nt":
                import msvcrt
                msvcrt.locking(self.stream.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(self.stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            self.stream.close()
            raise ValueError("workspace is already owned by another workstation") from None
    def close(self):
        if not self.stream.closed:
            self.stream.close()

class JobStore:
    """A job is immutable configuration plus atomically published one-period runs."""
    def __init__(self,workspace: str|Path):
        self.root=Path(workspace).resolve()
        self.root.mkdir(parents=True,exist_ok=True)
        self.lock=WorkspaceLock(self.root/".workstation.lock")
        self.jobs=self.root/"jobs"
        self.jobs.mkdir(exist_ok=True)
        self.guard=threading.RLock()
        self.active=None
        self.worker=None
        self.stop=threading.Event()
        self.stop_status="paused"
        self.closed=False

    def close(self):
        with self.guard:
            self.closed=True
            self.stop_status="paused"
            self.stop.set()
            worker=self.worker
        if worker is not None:
            worker.join()
        self.lock.close()

    def __enter__(self):return self
    def __exit__(self,*args):self.close()

    def _folder(self,job_id: str) -> Path:
        if type(job_id) is not str or not ID.fullmatch(job_id):
            raise ValueError("invalid job ID")
        p=self.jobs/job_id
        if p.is_symlink() or not p.is_dir():
            raise ValueError("unknown job")
        return p

    def _meta(self,job_id: str) -> dict:
        p=self._folder(job_id)
        m=unseal(read_json(p/"job.json"))
        if set(m)!={"schema_version","id","scenario","config_sha256","runtime","steps"} or m["schema_version"]!=1 or m["id"]!=job_id:
            raise ValueError("invalid job manifest")
        c=sdk.validate_scenario(m["scenario"])
        if config_digest(c)!=m["config_sha256"] or m["steps"]!=c.steps or not 1<=c.steps<=MAX_PERIODS:
            raise ValueError("job configuration mismatch")
        return m

    def _control(self,p:Path,status:str,message:str=""):
        atomic_json(p/"control.json",sealed(dict(status=status,message=message)))

    def _segments(self,p:Path) -> list[Path]:
        folder=p/"segments"
        paths=sorted(x for x in folder.iterdir() if SEGMENT.fullmatch(x.name))
        for i,path in enumerate(paths,1):
            if path.name!=f"{i:06d}" or path.is_symlink() or not path.is_dir():
                raise ValueError("missing, unsafe or out-of-order job segment")
        return paths

    def create(self,scenario: Scenario|dict) -> str:
        c=sdk.validate_scenario(scenario)
        if not 1<=c.steps<=MAX_PERIODS:
            raise ValueError("workstation requires 1–10000 periods")
        with self.guard:
            if self.closed:raise ValueError("workstation is closed")
            job_id=uuid.uuid4().hex
            with tempfile.TemporaryDirectory(prefix=".new-",dir=self.jobs) as tmp:
                stage=Path(tmp)/job_id
                stage.mkdir()
                (stage/"segments").mkdir()
                atomic_json(stage/"job.json",sealed(dict(schema_version=1,id=job_id,scenario=c.to_dict(),
                    config_sha256=config_digest(c),runtime=runtime(),steps=c.steps)))
                self._control(stage,"ready")
                stage.rename(self.jobs/job_id)
            return job_id

    def status(self,job_id: str) -> dict:
        with self.guard:
            p=self._folder(job_id);m=self._meta(job_id)
            control=unseal(read_json(p/"control.json"))
            count=len(self._segments(p))
            if count>m["steps"]:raise ValueError("unexpected extra periods")
            status=control["status"]
            if count==m["steps"] and self.active!=job_id:status="complete"
            elif status=="running" and self.active!=job_id:status="interrupted"
            return dict(id=job_id,name=m["scenario"]["name"],config_sha256=m["config_sha256"],
                        completed=count,steps=m["steps"],status=status,message=control["message"],
                        runtime_matches=m["runtime"]==runtime())

    def list(self) -> list[dict]:
        out=[]
        for p in sorted(self.jobs.iterdir()):
            if ID.fullmatch(p.name):
                try:out.append(self.status(p.name))
                except (ValueError,OSError,KeyError) as exc:
                    out.append(dict(id=p.name,name="Unreadable job",status="invalid",message=str(exc),completed=0,steps=0))
        return out

    def _chain(self,job_id:str,*,require_current:bool=False) -> tuple[dict,list[dict],Path|None]:
        p=self._folder(job_id);m=self._meta(job_id)
        if require_current and m["runtime"]!=runtime():
            raise ValueError("job source/runtime mismatch; historical inspection only")
        rows=[];previous=None
        paths=self._segments(p)
        if len(paths)>m["steps"]:raise ValueError("unexpected extra periods")
        for i,segment in enumerate(paths):
            r=sdk.inspect_run(segment);record=r["manifest"]
            if (record["initial_step"]!=i or record["completed_steps"]!=1 or
                record["config_sha256"]!=m["config_sha256"] or record["runtime"]!=m["runtime"]):
                raise ValueError("job segment provenance mismatch")
            if previous is not None and m["runtime"]==runtime():
                if digest(sdk._checkpoint_content(previous))!=record["opening_sha256"]:
                    raise ValueError("job checkpoint chain mismatch")
            rows.extend(r["observations"])
            previous=segment/"checkpoint.npz"
        return m,rows,previous

    def inspect(self,job_id:str)->dict:
        m,rows,_=self._chain(job_id)
        return dict(job=m,status=self.status(job_id),observations=rows,observed_through=len(rows),
                    limitation="Historical source mismatch prevents executable recovery.")

    def report(self,job_ids:list[str],metric:str)->dict:
        if not job_ids or len(set(job_ids))!=len(job_ids):
            raise ValueError("choose distinct jobs")
        units=[];series=[]
        for job_id in job_ids:
            m,rows,_=self._chain(job_id)
            units.append(viz.metric_unit(Scenario.from_dict(m["scenario"]),metric))
            series.append(dict(id=job_id,label=m["scenario"]["name"]+" · "+job_id[:8],
                points=[viz._point(row["step"],[viz._value(row,metric)]) for row in rows]))
        return dict(metric=metric,unit=viz._compatible(units),series=series,
                    limitation="Observed job trajectories, including incomplete runs; missing is not zero. No empirical inference.")

    def society_report(self,job_id:str)->dict:
        from civitas.observatory import inspect
        m,rows,checkpoint=self._chain(job_id)
        if checkpoint is None:raise ValueError("record at least one period first")
        if m["scenario"].get("demography") is None:raise ValueError("choose a demographic society job")
        # Only completed immutable segments are inspected; do not read worker staging files.
        paths=self._segments(self._folder(job_id))[:len(rows)]
        timeline=[];opening=None;closing=None
        for path in paths:
            record=inspect(path)
            if opening is None:opening=record["opening_network"]
            closing=record["closing_network"]
            timeline.extend(record["timeline"])
        return dict(job_id=job_id,observed_through=len(rows),observations=rows,
                    timeline=timeline,opening_network=opening,closing_network=closing,
                    limitation="Recorded synthetic society; not empirical validation.")

    def start(self,job_id:str):
        with self.guard:
            if self.closed:raise ValueError("workstation is closed")
            if self.active is not None:raise ValueError("another job is running")
            status=self.status(job_id)
            if status["status"]=="complete":raise ValueError("job is already complete")
            if not status["runtime_matches"]:raise ValueError("job source/runtime mismatch")
            self.stop.clear();self.stop_status="paused"
            self.active=job_id
            self._control(self._folder(job_id),"running")
            self.worker=threading.Thread(target=self._work,args=(job_id,),name="civitas-job",daemon=False)
            try:self.worker.start()
            except Exception:
                self.active=None
                self._control(self._folder(job_id),"failed","worker could not start")
                raise

    def request_stop(self,job_id:str,status:str):
        if status not in ("paused","cancelled"):raise ValueError("invalid stop status")
        with self.guard:
            if self.active!=job_id:raise ValueError("job is not running")
            self.stop_status=status
            self.stop.set()

    def _work(self,job_id:str):
        p=self._folder(job_id)
        try:
            m,rows,checkpoint=self._chain(job_id,require_current=True)
            c=sdk.validate_scenario(m["scenario"])
            for i in range(len(rows)+1,m["steps"]+1):
                if self.stop.is_set():break
                dest=p/"segments"/f"{i:06d}"
                if checkpoint is None:sdk.run(c,dest,steps=1)
                else:sdk.resume(checkpoint,dest,steps=1)
                checkpoint=dest/"checkpoint.npz"
            with self.guard:
                status="complete" if len(self._segments(p))==m["steps"] else self.stop_status
                self._control(p,status)
                self.active=None
        except Exception as exc:
            with self.guard:
                try:self._control(p,"failed",f"{type(exc).__name__}: {exc}")
                finally:self.active=None

class LocalServer(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,store:JobStore,port:int=0):
        self.store=store
        self.token=secrets.token_urlsafe(32)
        super().__init__(("127.0.0.1",port),Handler)
        self.origin=f"http://127.0.0.1:{self.server_port}"

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass

    def _send(self,status:int,body:bytes,kind:str="application/json",filename:str|None=None):
        self.send_response(status)
        self.send_header("Content-Type",kind)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        if filename:self.send_header("Content-Disposition",f'attachment; filename="{filename}"')
        self.end_headers();self.wfile.write(body)

    def _json(self,value,status=200):self._send(status,canonical(value),"application/json; charset=utf-8")

    def _authorized(self,api:bool=True,post:bool=False)->bool:
        if self.headers.get("Host")!=self.server.origin.split("//",1)[1]:
            self._json({"error":"invalid host"},403);return False
        if api and not secrets.compare_digest(self.headers.get("X-Civitas-Token",""),self.server.token):
            self._json({"error":"invalid local session token"},403);return False
        if post and self.headers.get("Origin")!=self.server.origin:
            self._json({"error":"invalid origin"},403);return False
        return True

    def do_GET(self):
        url=urlsplit(self.path)
        if not self._authorized(api=url.path!="/"):return
        try:
            store=self.server.store
            q=parse_qs(url.query,keep_blank_values=True)
            def arg(key,default=None):
                values=q.get(key)
                if values is None:return default
                if len(values)!=1:raise ValueError("duplicate query parameter")
                return values[0]
            if url.path=="/":
                html=files("civitas").joinpath("workstation.html").read_text(encoding="utf-8")
                return self._send(200,html.replace("__CIVITAS_TOKEN__",self.server.token).encode(),"text/html; charset=utf-8")
            if url.path=="/api/template":return self._json(Scenario(name="local_world").to_dict())
            if url.path=="/api/society-template":
                from civitas.society_genesis import default_society_plan
                from civitas.world_genesis import resolve_plan
                return self._json(resolve_plan(default_society_plan(mode="configured",population=32)).to_dict())
            if url.path=="/api/society":
                report=store.society_report(arg("id"))
                if arg("format","json")=="json":return self._json(report)
                if arg("format")!="png":raise ValueError("unknown society format")
                from civitas.observatory import render_network
                with tempfile.TemporaryDirectory() as tmp:
                    snapshot=report["closing_network"]
                    if snapshot is None:raise ValueError("social network not enabled")
                    path=render_network(snapshot,Path(tmp)/"network.png")
                    return self._send(200,path.read_bytes(),"image/png","network.png")
            if url.path=="/api/jobs":return self._json(store.list())
            if url.path=="/api/detail":return self._json(store.inspect(arg("id")))
            if url.path=="/api/report":
                ids=[arg("id")]
                if arg("other"):ids.append(arg("other"))
                report=store.report(ids,arg("metric","production_units"))
                fmt=arg("format","json")
                if fmt=="json":return self._json(report)
                if fmt not in ("csv","png","svg"):raise ValueError("unknown output format")
                with tempfile.TemporaryDirectory() as tmp:
                    path=Path(tmp)/("report."+fmt)
                    if fmt=="csv":viz.export_data(report,path)
                    else:viz.render(report,path)
                    types={"csv":"text/csv","png":"image/png","svg":"image/svg+xml"}
                    return self._send(200,path.read_bytes(),types[fmt],"report."+fmt)
            self._json({"error":"unknown route"},404)
        except (ValueError,KeyError,TypeError,OSError,ImportError) as exc:
            self._json({"error":str(exc)},400)

    def do_POST(self):
        if not self._authorized(post=True):return
        try:
            if self.headers.get("Content-Type","").split(";")[0]!="application/json":
                raise ValueError("JSON request required")
            size=int(self.headers.get("Content-Length","0"))
            if not 0<size<=MAX_BODY:raise ValueError("invalid request size")
            def unique(pairs):
                result={}
                for key,value in pairs:
                    if key in result:raise ValueError("duplicate JSON key")
                    result[key]=value
                return result
            body=json.loads(self.rfile.read(size),object_pairs_hook=unique,
                            parse_constant=lambda x: (_ for _ in ()).throw(ValueError("nonfinite JSON")))
            store=self.server.store
            if self.path=="/api/validate":
                return self._json(sdk.validate_scenario(body).to_dict())
            if self.path=="/api/create":
                job_id=store.create(body)
                return self._json(store.status(job_id),201)
            if self.path=="/api/control":
                if not isinstance(body,dict) or set(body)!={"id","action"}:raise ValueError("invalid control request")
                job_id=body["id"];action=body["action"]
                if action=="start":store.start(job_id)
                elif action=="pause":store.request_stop(job_id,"paused")
                elif action=="cancel":store.request_stop(job_id,"cancelled")
                else:raise ValueError("unknown control action")
                return self._json(store.status(job_id))
            self._json({"error":"unknown route"},404)
        except (ValueError,KeyError,TypeError,OSError,ImportError) as exc:
            self._json({"error":str(exc)},400)

def serve(workspace:str|Path,port:int=0,*,open_browser:bool=True)->None:
    with JobStore(workspace) as store:
        with LocalServer(store,port) as server:
            print("CIVITAS workstation:",server.origin,flush=True)
            if open_browser:webbrowser.open(server.origin)
            try:server.serve_forever()
            except KeyboardInterrupt:pass
