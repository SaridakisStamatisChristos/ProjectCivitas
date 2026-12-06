"""Source-bound, local, resumable factorial experiments.

Cells are immutable complete-run shards. Interrupted cells restart from their
seed; completed cells are validated and reused, never silently overwritten.
Single writer per output directory. No external service or network required.
"""
from __future__ import annotations
from dataclasses import dataclass
from itertools import product
from pathlib import Path
from typing import Any
import hashlib,json,math,os,platform,statistics,tempfile
import numpy as np
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.world_genesis import state_fingerprint
from civitas.numeric import exact_sum

CORE_CHECKS=("money_discrepancy_cents","resource_discrepancy_units",
             "goods_discrepancy_units","capital_discrepancy_units",
             "household_cashflow_discrepancy_cents","firm_cashflow_discrepancy_cents",
             "loan_discrepancy_cents")
DEFAULT_METRICS=("production_units","consumption_units","employment_rate",
                 "disposable_income_gini","firm_cash_share","resource_stock")
MAX_CELLS=4096
MAX_STEPS=10000

def canonical(x: Any)->bytes:
    return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False,ensure_ascii=False).encode("utf-8")

def digest(x: Any)->str:
    return hashlib.sha256(canonical(x)).hexdigest()

def source_digest()->str:
    root=Path(__file__).resolve().parent
    h=hashlib.sha256()
    for path in sorted(root.rglob("*.py")):
        h.update(path.relative_to(root).as_posix().encode()+b"\0"+path.read_bytes())
    return h.hexdigest()

def runtime()->dict:
    return dict(python=platform.python_version(),numpy=np.__version__,machine=platform.machine(),
                system=platform.system(),source_sha256=source_digest())

def atomic_json(path: Path,value: Any)->None:
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix=".civitas-",suffix=".tmp",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as stream:
            stream.write(canonical(value)+b"\n")
            stream.flush();os.fsync(stream.fileno())
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)

def read_json(path: Path)->Any:
    def pairs(xs):
        result={}
        for key,value in xs:
            if key in result:raise ValueError("duplicate JSON key")
            result[key]=value
        return result
    def reject(s):raise ValueError("nonfinite JSON value: "+s)
    return json.loads(path.read_text(encoding="utf-8"),object_pairs_hook=pairs,parse_constant=reject)

def sealed(value: dict)->dict:
    if "sha256" in value:raise ValueError("reserved checksum field")
    return dict(value,sha256=digest(value))

def unseal(value: dict)->dict:
    if not isinstance(value,dict):raise ValueError("expected sealed record")
    record=dict(value);actual=record.pop("sha256",None)
    if actual!=digest(record):raise ValueError("record checksum mismatch")
    return record

@dataclass(frozen=True)
class Cell:
    id:str
    group:str
    seed:int
    factors:dict
    scenario:Scenario

def compile_plan(plan: dict)->list[Cell]:
    """Validated Cartesian factor grid, stable IDs, explicit supported shocks."""
    allowed={"schema_version","base","seeds","factors","shocks","metrics",
             "require_matched_initial","require_matched_rng"}
    if not isinstance(plan,dict) or set(plan)-allowed or type(plan.get("schema_version")) is not int or plan["schema_version"]!=1:
        raise ValueError("unsupported experiment plan")
    base=Scenario.from_dict(plan["base"])
    seeds=plan["seeds"];factors=plan.get("factors",{})
    if not isinstance(seeds,list) or not seeds or any(type(s) is not int or s<0 for s in seeds) or len(set(seeds))!=len(seeds):
        raise ValueError("seeds must be unique nonnegative integers")
    if not isinstance(factors,dict):raise ValueError("factors must be a mapping")
    keys=sorted(factors)
    valid=set(Scenario.__dataclass_fields__)-{"name","seed","world_genesis"}
    sizes=len(seeds)
    for k in keys:
        v=factors[k]
        if k not in valid or not isinstance(v,list) or not v or len({digest(x) for x in v})!=len(v):
            raise ValueError("invalid or duplicate factor: "+k)
        sizes*=len(v)
        if sizes>MAX_CELLS:raise ValueError("experiment exceeds cell limit")
    if sizes>MAX_CELLS:raise ValueError("experiment exceeds cell limit")
    for flag in ("require_matched_initial","require_matched_rng"):
        if type(plan.get(flag,False)) is not bool:raise ValueError("invalid matching flag")
    metrics=plan.get("metrics",list(DEFAULT_METRICS))
    if not isinstance(metrics,list) or not metrics or any(not isinstance(m,str) or not m for m in metrics) or len(set(metrics))!=len(metrics):
        raise ValueError("invalid metric selection")
    shocks=plan.get("shocks",[])
    if not isinstance(shocks,list):raise ValueError("shocks must be a list")
    scheduled={}
    for s in shocks:
        if not isinstance(s,dict) or set(s)!={"kind","step","value"} or type(s["step"]) is not int or s["step"]<0:
            raise ValueError("invalid shock")
        if s["kind"]=="automation":fields=("automation_shock_step","automation_shock_increase")
        elif s["kind"]=="credit_rate":fields=("credit_rate_shock_step","credit_rate_shock_bps")
        else:raise ValueError("unknown shock kind")
        if any(f in scheduled or f in keys for f in fields):raise ValueError("conflicting shock schedule")
        scheduled.update({fields[0]:s["step"],fields[1]:s["value"]})
    cells=[]
    for values in product(*(factors[k] for k in keys)):
        overrides=dict(zip(keys,values,strict=True))
        group=digest(overrides)
        for seed in sorted(seeds):
            c=Scenario.from_dict({**base.to_dict(),**overrides,**scheduled,"seed":seed})
            if not 1<=c.steps<=MAX_STEPS:raise ValueError("invalid experiment horizon")
            if any(s["step"]>=c.steps for s in shocks):raise ValueError("shock outside experiment horizon")
            cell_id=digest(dict(group=group,seed=seed,scenario=c.to_dict()))
            cells.append(Cell(cell_id,group,seed,overrides,c))
    if len({c.id for c in cells})!=len(cells):raise ValueError("duplicate cells")
    return cells

def descriptor(c: Cell)->dict:
    return dict(id=c.id,group=c.group,seed=c.seed,factors=c.factors,
                config_sha256=digest(c.scenario.to_dict()),scenario=json.loads(canonical(c.scenario.to_dict())))

def manifest(plan: dict,cells: list[Cell])->dict:
    return dict(schema_version=1,experiment_id=digest(plan),plan=json.loads(canonical(plan)),runtime=runtime(),
                cells=[descriptor(c) for c in cells])

def check_metrics(rows: list[dict],steps: int)->None:
    if not isinstance(rows,list) or len(rows)!=steps or [r.get("step") for r in rows]!=list(range(1,steps+1)):
        raise ValueError("missing, duplicate or out-of-order periods")
    for row in rows:
        if any(row.get(k)!=0 for k in CORE_CHECKS):raise ValueError("mandatory accounting discrepancy")
        for key,value in row.items():
            if key.endswith(("_discrepancy_cents","_discrepancy_units")) and value not in (0,None):
                raise ValueError("nonzero accounting discrepancy: "+key)
            if key.endswith("_discrepancies") and (not isinstance(value,dict) or any(v!=0 for v in value.values())):
                raise ValueError("nonzero typed discrepancy: "+key)
        if any(row[k]<0 for k in ("production_units","consumption_units","resource_stock")):
            raise ValueError("negative physical quantity")
    canonical(rows)

def observe(sim: Simulation,metrics: dict)->dict:
    s=sim.state;total=s.total_money()
    observed = dict(metrics,firm_cash_share=exact_sum(s.firm_cash)/total if total else None,
                household_cash_share=exact_sum(s.household_cash)/total if total else None,
                total_inventory_units=exact_sum(s.inventory),
                unemployment_rate=None if metrics["employment_rate"] is None else 1-metrics["employment_rate"])
    if sim.scenario.cost_basis_accounting_enabled:
        from civitas.balance_sheet import capture_book_snapshot
        totals=capture_book_snapshot(s,sim.scenario).totals()
        observed.update({"book_"+k:v for k,v in totals.items() if k.endswith("_cents")})
    return observed

def cell_path(root: Path,c: Cell)->Path:return root/"cells"/(c.id+".json")

def execute_cell(root: Path,c: Cell,meta: dict)->dict:
    path=cell_path(root,c)
    if path.exists():return verify_cell(path,c,meta)
    sim=Simulation(c.scenario)
    initial=state_fingerprint(sim.state);rng=digest(sim.rng.bit_generator.state)
    periods=[observe(sim,sim.step().metrics) for _ in range(c.scenario.steps)]
    check_metrics(periods,c.scenario.steps)
    sim.state.validate()
    rec=dict(schema_version=1,cell=descriptor(c),experiment_id=meta["experiment_id"],
             runtime=meta["runtime"],initial_state_sha256=initial,initial_rng_sha256=rng,
             end_rng_sha256=digest(sim.rng.bit_generator.state),
             final_state_sha256=state_fingerprint(sim.state),periods=periods)
    atomic_json(path,sealed(rec))
    return verify_cell(path,c,meta)

def verify_cell(path: Path,c: Cell,meta: dict)->dict:
    rec=unseal(read_json(path))
    if rec.get("schema_version")!=1 or rec.get("cell")!=descriptor(c) or rec.get("experiment_id")!=meta["experiment_id"] or rec.get("runtime")!=meta["runtime"]:
        raise ValueError("cell provenance mismatch")
    for key in ("initial_state_sha256","initial_rng_sha256","end_rng_sha256","final_state_sha256"):
        value=rec.get(key)
        if not isinstance(value,str) or len(value)!=64 or any(x not in "0123456789abcdef" for x in value):
            raise ValueError("invalid state digest")
    check_metrics(rec["periods"],c.scenario.steps)
    return rec

def estimate(values: list[float|None])->dict:
    vals=[v for v in values if v is not None]
    if any(type(x) not in (int,float) or not math.isfinite(x) for x in vals):
        raise ValueError("nonfinite/non-numeric statistic")
    n=len(vals);mean=statistics.mean(vals) if n else None
    sd=statistics.stdev(vals) if n>1 else None
    half=1.96*sd/math.sqrt(n) if sd is not None else None
    return dict(n=n,missing=len(values)-n,mean=mean,sample_sd=sd,
                approximate_mc95=[mean-half,mean+half] if half is not None else None)

def paired(a: dict[int,float|None],b: dict[int,float|None])->dict:
    if not a or set(a)!=set(b):raise ValueError("paired seed sets differ")
    return estimate([None if a[k] is None or b[k] is None else b[k]-a[k] for k in sorted(a)])

def summarize(records:list[dict],plan:dict)->dict:
    metrics=plan.get("metrics",list(DEFAULT_METRICS))
    groups={}
    for rec in records:groups.setdefault(rec["cell"]["group"],[]).append(rec)
    matching={}
    for seed in sorted(plan["seeds"]):
        arm=[r for r in records if r["cell"]["seed"]==seed]
        matched_initial=len({r["initial_state_sha256"] for r in arm})==1
        matched_initial_rng=len({r["initial_rng_sha256"] for r in arm})==1
        matched_end_rng=len({r["end_rng_sha256"] for r in arm})==1
        if plan.get("require_matched_initial",False) and not (matched_initial and matched_initial_rng):
            raise ValueError("initial state/RNG not matched")
        if plan.get("require_matched_rng",False) and not (matched_initial_rng and matched_end_rng):
            raise ValueError("RNG streams not matched")
        matching[str(seed)]=dict(initial=matched_initial,initial_rng=matched_initial_rng,end_rng=matched_end_rng)
    results={}
    for group,arms in groups.items():
        by_metric={}
        for metric in metrics:
            if any(metric not in r["periods"][-1] for r in arms):raise ValueError("unknown requested metric "+metric)
            by_metric[metric]=estimate([r["periods"][-1][metric] for r in arms])
        results[group]=dict(factors=arms[0]["cell"]["factors"],terminal=by_metric)
    baseline=next(iter(groups))
    contrasts={}
    for group,arms in groups.items():
        if group==baseline:continue
        contrasts[group]={m:paired({r["cell"]["seed"]:r["periods"][-1][m] for r in groups[baseline]},
                                    {r["cell"]["seed"]:r["periods"][-1][m] for r in arms}) for m in metrics}
    return dict(groups=results,baseline_group=baseline,paired_terminal_deltas=contrasts,
                matching=matching,simulations=len(records),periods=sum(len(r["periods"]) for r in records),
                limitation="Synthetic simulator, approximate Monte Carlo intervals, not empirical uncertainty. Contrasts are seed-paired, not necessarily common-random-number matched.")

def verify_suite(root: str|Path,*,require_current:bool=True)->dict:
    root=Path(root);meta=unseal(read_json(root/"manifest.json"))
    cells=compile_plan(meta["plan"])
    if meta["schema_version"]!=1 or meta["experiment_id"]!=digest(meta["plan"]) or meta["cells"]!=[descriptor(c) for c in cells]:
        raise ValueError("invalid experiment manifest")
    if require_current and meta["runtime"]!=runtime():raise ValueError("experiment runtime/source mismatch")
    expected={c.id+".json" for c in cells};actual={p.name for p in (root/"cells").glob("*.json")}
    if expected!=actual:raise ValueError("missing or unexpected experiment cells")
    records=[verify_cell(cell_path(root,c),c,meta) for c in cells]
    summary=summarize(records,meta["plan"])
    return dict(experiment_id=meta["experiment_id"],manifest_sha256=digest(meta),
                current_runtime_matches=meta["runtime"]==runtime(),**summary)

def run_suite(root: str|Path,plan: dict,*,max_new_cells:int|None=None)->dict:
    root=Path(root);cells=compile_plan(plan);meta=manifest(plan,cells)
    if max_new_cells is not None and (type(max_new_cells) is not int or max_new_cells<0):
        raise ValueError("invalid cell budget")
    root.mkdir(parents=True,exist_ok=True)
    path=root/"manifest.json"
    if path.exists():
        if unseal(read_json(path))!=meta:raise ValueError("cannot resume changed plan/runtime/source")
    else:
        if any(root.iterdir()):raise ValueError("refusing nonempty uninitialized experiment directory")
        atomic_json(path,sealed(meta))
    expected={c.id+".json" for c in cells}
    if {p.name for p in (root/"cells").glob("*.json")}-expected:raise ValueError("unexpected experiment cells")
    new=0
    for c in cells:
        try:
            if cell_path(root,c).exists():verify_cell(cell_path(root,c),c,meta)
            elif max_new_cells is None or new<max_new_cells:
                execute_cell(root,c,meta);new+=1
        except Exception as exc:
            # Append a new immutable failure attempt; never label a failed cell complete.
            folder=root/"failures";folder.mkdir(exist_ok=True)
            attempt=0
            while (folder/f"{c.id}-{attempt}.json").exists():attempt+=1
            atomic_json(folder/f"{c.id}-{attempt}.json",sealed(dict(cell=descriptor(c),error_type=type(exc).__name__,message=str(exc))))
            raise
    complete=sum(cell_path(root,c).exists() for c in cells)
    if complete==len(cells):
        report=verify_suite(root);atomic_json(root/"summary.json",sealed(report));return report
    return dict(experiment_id=meta["experiment_id"],completed=complete,expected=len(cells),new_cells=new,status="partial")
