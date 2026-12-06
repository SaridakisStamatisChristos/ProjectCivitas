"""E4 isolated CPU/RSS measurement and exact restart qualification.

Each case is a separate process. Timeout is a reported deferred cell, never
a success. Compare all period metrics and every saved checkpoint member.
"""
from __future__ import annotations
import argparse,hashlib,json,math,platform,subprocess,sys,tempfile,time
from dataclasses import asdict,replace
from pathlib import Path
import numpy as np
from civitas.engine import Simulation
from civitas.experiments import observe,check_metrics,digest,atomic_json,runtime
from civitas.model import Scenario
from civitas.normalization import audit_initial_endowments,scale_population_exact
from civitas.persistence import checkpoint_save,checkpoint_load

ROOT=Path(__file__).resolve().parents[2]

def cases():
    matrix=[dict(id=f"{mode}-{n}-{steps}",mode=mode,n=n,steps=steps)
            for mode in ("normalized","population_only")
            for n in (1000,10000) for steps in (24,72,240)]
    matrix.extend(dict(id=f"{mode}-100000-3",mode=mode,n=100000,steps=3)
                  for mode in ("normalized","population_only"))
    matrix.extend(dict(id=mode,mode=mode,n=n,steps=steps) for mode,n,steps in
                  (("zero_population",0,24),("zero_resource",1000,72),
                   ("zero_money",1000,24),("max_rates",1000,72),
                   ("integrated_network",1000,72)))
    return matrix

def configuration(cell):
    mode=cell["mode"];n=cell["n"];steps=cell["steps"]
    reference=Scenario.from_file(ROOT/"scenarios/population_normalized/o03_s15_n1000.json")
    if mode=="normalized":c=scale_population_exact(reference,n)
    elif mode=="population_only":c=replace(reference,population=n)
    elif mode=="integrated_network":c=Scenario.from_file(ROOT/"scenarios/production_network.json")
    elif mode=="zero_population":c=replace(reference,population=0)
    elif mode=="zero_resource":c=replace(reference,initial_resource=0)
    elif mode=="zero_money":c=replace(reference,initial_household_cash_cents=0,initial_firm_cash_cents=0)
    elif mode=="max_rates":c=replace(reference,tax_rate=1,redistribution_share=1,household_savings_rate=1,
            capital_depreciation_rate=1,price_adjustment=1,regeneration_rate=1,automation_base=1,
            capital_investment_budget_share=1)
    else:raise ValueError("unknown scale cell")
    c=replace(c,name=cell["id"],population=n,steps=steps,seed=7)
    c.validate()
    return c

def checkpoint_digest(path):
    h=hashlib.sha256()
    with np.load(path,allow_pickle=False) as data:
        for key in sorted(data.files):
            a=data[key]
            h.update(key.encode()+b"\0"+a.dtype.str.encode()+b"\0"+
                     json.dumps(a.shape).encode()+b"\0"+a.tobytes())
    return h.hexdigest()

def peak_rss_bytes():
    try:
        import resource
        x=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(x if sys.platform=="darwin" else x*1024)
    except ImportError:
        # Windows peak resident set (working set), not system-wide memory.
        import ctypes
        from ctypes import wintypes
        class Memory(ctypes.Structure):
            _fields_=[("cb",wintypes.DWORD),("PageFaultCount",wintypes.DWORD)]+[
                (name,ctypes.c_size_t) for name in ("PeakWorkingSetSize","WorkingSetSize","QuotaPeakPagedPoolUsage",
                "QuotaPagedPoolUsage","QuotaPeakNonPagedPoolUsage","QuotaNonPagedPoolUsage","PagefileUsage","PeakPagefileUsage")]
        v=Memory();v.cb=ctypes.sizeof(v)
        k=ctypes.WinDLL("kernel32");p=ctypes.WinDLL("psapi")
        k.GetCurrentProcess.restype=wintypes.HANDLE
        p.GetProcessMemoryInfo.argtypes=[wintypes.HANDLE,ctypes.POINTER(Memory),wintypes.DWORD]
        if not p.GetProcessMemoryInfo(k.GetCurrentProcess(),ctypes.byref(v),v.cb):
            raise OSError("GetProcessMemoryInfo failed")
        return int(v.PeakWorkingSetSize)

def run_case(cell,output):
    c=configuration(cell);output.mkdir(parents=True,exist_ok=True)
    split=max(1,c.steps//2)
    start=time.perf_counter();sim=Simulation(c);init=time.perf_counter()-start
    rows=[]
    with tempfile.TemporaryDirectory() as td:
        folder=Path(td);middle=folder/"middle.npz";end=folder/"end.npz";other=folder/"other.npz"
        begin=time.perf_counter()
        for i in range(c.steps):
            p=sim.step();rows.append(observe(sim,p.metrics))
            if i+1==split:checkpoint_save(middle,c,sim.state,sim.rng.bit_generator.state)
        elapsed=time.perf_counter()-begin
        check_metrics(rows,c.steps)
        checkpoint_save(end,c,sim.state,sim.rng.bit_generator.state)
        final=checkpoint_digest(end)
        cfg,state,rng=checkpoint_load(middle);replay=Simulation(cfg,state=state,rng_state=rng)
        begin=time.perf_counter()
        suffix=[observe(replay,replay.step().metrics) for _ in range(c.steps-split)]
        restart_elapsed=time.perf_counter()-begin
        if suffix!=rows[split:]:raise AssertionError("restart metric mismatch")
        checkpoint_save(other,c,replay.state,replay.rng.bit_generator.state)
        if checkpoint_digest(other)!=final:raise AssertionError("restart full persisted state mismatch")
    initial=asdict(audit_initial_endowments(c)) if c.population else None
    if initial is not None:initial={k:str(v) if not isinstance(v,int) else v for k,v in initial.items()}
    production=[r["production_units"] for r in rows]
    metrics=dict(first_output=production[0],last_output=production[-1],
                 peak_output=max(production),min_output=min(production),
                 zero_output_periods=sum(n==0 for n in production),
                 resource_extinction=any(r["resource_stock"]==0 for r in rows),
                 terminal_resource=rows[-1]["resource_stock"],
                 terminal_employment=rows[-1]["employment_rate"],
                 firm_closures=sum(r.get("firm_liquidations",0) for r in rows),
                 output_ratio_last_first=production[-1]/production[0] if production[0] else None,
                 terminal_output_per_person=production[-1]/c.population if c.population else None)
    atomic_json(output/"periods.json",rows)
    result=dict(cell=cell,status="verified",config_sha256=digest(c.to_dict()),scenario=c.to_dict(),
                initial_endowments=initial,initialization_seconds=init,wall_seconds=elapsed,
                restart_seconds=restart_elapsed,peak_rss_bytes=peak_rss_bytes(),restart_split=split,
                restart_periods=c.steps-split,final_checkpoint_content_sha256=final,
                periods_sha256=digest(rows),discrepancies=0,metrics=metrics)
    atomic_json(output/"result.json",result)
    return result

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--cell")
    parser.add_argument("--timeout",type=int,default=300)
    args=parser.parse_args();matrix=cases()
    if args.timeout<1:parser.error("timeout must be positive")
    if args.cell:
        cell=next((x for x in matrix if x["id"]==args.cell),None)
        if cell is None:parser.error("unknown matrix cell")
        run_case(cell,args.output);return
    args.output.mkdir(parents=True,exist_ok=True)
    results=[]
    for cell in matrix:
        out=args.output/cell["id"];out.mkdir(exist_ok=True)
        cmd=[sys.executable,"-m","tools.qualification.scale_matrix","--output",str(out),"--cell",cell["id"]]
        try:
            proc=subprocess.run(cmd,capture_output=True,text=True,timeout=args.timeout)
            (out/"stdout.txt").write_text(proc.stdout,encoding="utf-8")
            (out/"stderr.txt").write_text(proc.stderr,encoding="utf-8")
            if proc.returncode:
                row=dict(cell=cell,status="failed",returncode=proc.returncode,diagnostic=proc.stderr[-4000:])
            else:row=json.loads((out/"result.json").read_text(encoding="utf-8"))
        except subprocess.TimeoutExpired as e:
            row=dict(cell=cell,status="deferred",reason=f"exceeded {args.timeout}s per-cell budget")
            (out/"stderr.txt").write_text(str(e),encoding="utf-8")
        results.append(row)
        print(json.dumps({k:v for k,v in row.items() if k not in ("scenario","initial_endowments")},allow_nan=False),flush=True)
    summary=dict(source_sha=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
                 environment=runtime(),cpu=platform.processor() or platform.machine(),
                 per_cell_budget_seconds=args.timeout,planned=len(matrix),
                 verified=sum(r["status"]=="verified" for r in results),
                 failed=sum(r["status"]=="failed" for r in results),
                 deferred=sum(r["status"]=="deferred" for r in results),
                 periods=sum(r["cell"]["steps"] for r in results if r["status"]=="verified"),
                 restart_periods=sum(r.get("restart_periods",0) for r in results),
                 results=results,limitation="Peak process RSS includes initialization, checkpointing and replay; synthetic, not an empirical forecast.")
    atomic_json(args.output/"summary.json",summary)
    print("SCALE_SUMMARY "+json.dumps({k:v for k,v in summary.items() if k!="results"},allow_nan=False),flush=True)
    if summary["failed"] or not summary["verified"]:raise SystemExit(1)

if __name__=="__main__":main()
