import json
from pathlib import Path
import threading
import time
from urllib.request import Request,urlopen
from urllib.error import HTTPError

import pytest

from civitas import sdk
from civitas.model import Scenario
from civitas.workstation import JobStore,LocalServer

def wait(store,job):
    end=time.monotonic()+15
    while time.monotonic()<end:
        s=store.status(job)
        if s["status"]!="running":return s
        time.sleep(.02)
    raise AssertionError("worker did not stop")

def test_period_recovery_and_exact_trajectory(tmp_path,monkeypatch):
    cfg=Scenario(name="recovery",population=20,steps=3)
    path=tmp_path/"work"
    with JobStore(path) as store:
        job=store.create(cfg)
        # Simulate a process interrupted after one atomically published period.
        sdk.run(cfg,store.jobs/job/"segments"/"000001",steps=1)
        store._control(store.jobs/job,"running")
        assert store.status(job)["status"]=="interrupted"
    with JobStore(path) as store:
        assert store.status(job)["completed"]==1
        store.start(job)
        assert (completed:=wait(store,job))["status"]=="complete", completed
        rows=store.inspect(job)["observations"]
        assert [x["step"] for x in rows]==[1,2,3]
        sdk.run(cfg,tmp_path/"reference")
        assert rows==sdk.inspect_run(tmp_path/"reference")["observations"]
        assert len(store.report([job],"production_units")["series"][0]["points"])==3
        with pytest.raises(ValueError):store.create({"name":"bad","population":-1})
        with pytest.raises(ValueError):store.inspect("../escape")
        with pytest.raises(ValueError):JobStore(path)

def test_pause_cancel_at_period_boundary(tmp_path,monkeypatch):
    cfg=Scenario(name="pause",population=20,steps=3)
    original=sdk.run
    began=threading.Event();release=threading.Event()
    def blocked(*args,**kwargs):
        began.set()
        if not release.wait(5):raise RuntimeError("test timed out")
        return original(*args,**kwargs)
    monkeypatch.setattr(sdk,"run",blocked)
    with JobStore(tmp_path) as store:
        job=store.create(cfg);store.start(job)
        assert began.wait(5)
        store.request_stop(job,"paused");release.set()
        stopped=wait(store,job)
        assert stopped["status"]=="paused", stopped
        assert store.status(job)["completed"]==1
        store.start(job)
        assert (completed:=wait(store,job))["status"]=="complete", completed

def test_loopback_http_create_run_inspect_compare_export(tmp_path):
    with JobStore(tmp_path) as store, LocalServer(store) as server:
        t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
        origin=server.origin
        def call(path,body=None,token=True,origin_header=origin):
            h={"X-Civitas-Token":server.token} if token else {}
            if body is not None:h.update({"Content-Type":"application/json","Origin":origin_header})
            req=Request(origin+path,data=None if body is None else json.dumps(body).encode(),headers=h)
            with urlopen(req,timeout=10) as r:return r.read()
        def obj(*args,**kwargs):return json.loads(call(*args,**kwargs))
        try:
            assert b"CIVITAS" in call("/",token=False)
            with pytest.raises(HTTPError) as e:call("/api/jobs",token=False)
            assert e.value.code==403
            c=Scenario(name="http",population=20,steps=2).to_dict()
            with pytest.raises(HTTPError) as e:call("/api/create",c,origin_header="https://untrusted.invalid")
            assert e.value.code==403
            assert obj("/api/validate",c)["population"]==20
            jobs=[]
            for _ in range(2):
                job=obj("/api/create",c)["id"];jobs.append(job)
                obj("/api/control",{"id":job,"action":"start"})
                assert (completed:=wait(store,job))["status"]=="complete", completed
                assert len(obj("/api/detail?id="+job)["observations"])==2
            q="/api/report?id="+jobs[0]+"&other="+jobs[1]+"&metric=production_units"
            assert len(obj(q)["series"])==2
            assert b"series_id" in call(q+"&format=csv")
            if __import__("importlib").util.find_spec("matplotlib"):
                assert call(q+"&format=png")[:8]==b"\x89PNG\r\n\x1a\n"
        finally:
            server.shutdown();t.join()
