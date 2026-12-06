"""Offline, finite-grid calibration with separated fitting and hold-out data.

No external data is bundled or fetched. Observable definitions are explicit,
not a mapping from model bundles to real national accounts. A synthetic
self-recovery example qualifies the interface, not the economic model.
"""
from __future__ import annotations
from dataclasses import dataclass
from itertools import product
from pathlib import Path
import csv,hashlib,io,math,statistics
from typing import Any
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.experiments import atomic_json,canonical,check_metrics,digest,observe,read_json,runtime,sealed,unseal

# Unit tags describe the simulator, not actual GDP, prices or employment.
OBSERVABLES={
    "employment_rate":"fraction_of_modeled_labor_force",
    "labor_participation_rate":"fraction_of_modeled_population",
    "production_units":"model_output_units_per_period",
    "consumption_units":"model_purchases_per_period",
    "resource_stock":"model_resource_units",
    "firm_cash_share":"fraction_of_base_money",
    "household_cash_share":"fraction_of_base_money",
    "disposable_income_gini":"household_gini",
    "quoted_price_mean_cents":"model_cents_per_posted_bundle",
    "mean_household_disposable_income_cents":"model_cents_per_household_period",
    "household_savings_stock_cents":"model_cents",
}
PARAMETERS={"automation_base","labor_participation","tax_rate","redistribution_share",
    "dividend_share","ownership_fraction","buyer_cheapest_probability","regeneration_rate",
    "output_inventory_buffer","price_adjustment","household_savings_rate",
    "capital_depreciation_rate","capital_investment_budget_share","capital_target_buffer"}
COLUMNS=("split","step","metric","unit","value","scale","weight")
MAX_OBSERVATIONS=10000
MAX_GRID=256
MAX_RUNS=4096
MAX_STEPS=10000
MAX_BYTES=8*1024*1024

@dataclass(frozen=True)
class Target:
    split:str
    step:int
    metric:str
    unit:str
    value:float
    scale:float
    weight:float
    @property
    def key(self):return self.step,self.metric

@dataclass(frozen=True)
class Dataset:
    metadata:dict
    observations:tuple[Target,...]

def _finite(x,positive=False):
    if type(x) not in (int,float) or not math.isfinite(x) or (positive and x<=0):
        raise ValueError("invalid numeric calibration value")
    return float(x)

def load_dataset(csv_path:str|Path,metadata_path:str|Path)->Dataset:
    """Read a local UTF-8 CSV and exact metadata, never silently remap units."""
    path=Path(csv_path);meta_path=Path(metadata_path)
    if path.stat().st_size>MAX_BYTES or meta_path.stat().st_size>MAX_BYTES:
        raise ValueError("dataset exceeds input size limit")
    raw=path.read_bytes();m=read_json(meta_path)
    keys={"schema_version","title","source","license","synthetic","time_basis","mapping","csv_sha256"}
    if type(m) is not dict or set(m)!=keys or type(m["schema_version"]) is not int or m["schema_version"]!=1:
        raise ValueError("invalid dataset metadata")
    if type(m["synthetic"]) is not bool or any(type(m[k]) is not str or not m[k].strip() for k in ("title","source","license","mapping")):
        raise ValueError("explicit source, license and mapping required")
    if m["time_basis"]!="abstract_model_period":
        raise ValueError("external observations require explicit mapping to abstract model periods")
    if m["csv_sha256"]!=hashlib.sha256(raw).hexdigest():raise ValueError("dataset checksum mismatch")
    reader=csv.DictReader(io.StringIO(raw.decode("utf-8"),newline=""))
    if tuple(reader.fieldnames or ())!=COLUMNS:raise ValueError("unexpected calibration CSV columns")
    rows=[];seen=set()
    for r in reader:
        if len(rows)>=MAX_OBSERVATIONS:raise ValueError("too many target observations")
        if set(r)!=set(COLUMNS) or any(v is None or v=="" for v in r.values()):
            raise ValueError("missing or extra target field")
        if r["split"] not in ("train","holdout") or r["metric"] not in OBSERVABLES or r["unit"]!=OBSERVABLES[r["metric"]]:
            raise ValueError("invalid split, observable or unit")
        if not r["step"].isascii() or not r["step"].isdigit() or len(r["step"])>5:
            raise ValueError("invalid observation period")
        step=int(r["step"])
        if not 1<=step<=MAX_STEPS:raise ValueError("invalid observation period")
        value=_finite(float(r["value"]));scale=_finite(float(r["scale"]),True);weight=_finite(float(r["weight"]),True)
        if value<0 or (r["metric"].endswith(("_rate","_share","_gini")) and value>1):
            raise ValueError("target outside observable domain")
        t=Target(r["split"],step,r["metric"],r["unit"],value,scale,weight)
        key=(t.split,t.step,t.metric)
        if key in seen:raise ValueError("duplicate observation within split")
        seen.add(key);rows.append(t)
    if {r.split for r in rows}!={"train","holdout"}:raise ValueError("both training and holdout observations required")
    return Dataset(m,tuple(rows))

def compile_calibration(plan:dict):
    fields={"schema_version","base","parameters","train_seeds","holdout_seeds","tie_tolerance"}
    if type(plan) is not dict or set(plan)!=fields or type(plan["schema_version"]) is not int or plan["schema_version"]!=1:
        raise ValueError("invalid calibration plan")
    base=Scenario.from_dict(plan["base"])
    if base.world_genesis is not None:raise ValueError("use explicit scenario, not frozen world genesis")
    if not 1<=base.steps<=MAX_STEPS:raise ValueError("invalid calibration horizon")
    parameters=plan["parameters"]
    if type(parameters) is not dict or not parameters or set(parameters)-PARAMETERS:
        raise ValueError("unsupported calibration parameters")
    n=1;keys=sorted(parameters)
    for k in keys:
        v=parameters[k]
        if type(v) is not list or not v:raise ValueError("empty candidate parameter")
        for x in v:_finite(x)
        if len(set(v))!=len(v):raise ValueError("duplicate candidate parameter")
        n*=len(v)
        if n>MAX_GRID:raise ValueError("candidate grid exceeds bound")
    tr,ho=plan["train_seeds"],plan["holdout_seeds"]
    for seeds in (tr,ho):
        if type(seeds) is not list or not seeds or any(type(s) is not int or s<0 for s in seeds) or len(set(seeds))!=len(seeds):
            raise ValueError("invalid calibration seeds")
    if set(tr)&set(ho):raise ValueError("training and holdout seeds overlap")
    if n*len(tr)+len(ho)>MAX_RUNS:raise ValueError("calibration run budget exceeded")
    tolerance=_finite(plan["tie_tolerance"])
    if not 0<=tolerance<=1:raise ValueError("invalid tie tolerance")
    candidates=[]
    for values in product(*(parameters[k] for k in keys)):
        overrides=dict(zip(keys,values,strict=True))
        c=Scenario.from_dict({**base.to_dict(),**overrides})
        candidates.append((overrides,c))
    return candidates

def predictions(c:Scenario,seeds:list[int],targets:tuple[Target,...])->dict:
    """Simulate each seed once, extract raw observables at requested periods."""
    if not targets or max(t.step for t in targets)>c.steps:
        raise ValueError("targets outside calibration horizon")
    if c.commodity_catalog is not None:
        # The legacy aggregate is a bundle-count convention, not a physical
        # sum across incompatible typed storage quanta. Refuse ambiguous targets
        # until explicit per-commodity observable contracts are available.
        from civitas.commodities import CommodityCatalog
        catalog=CommodityCatalog.from_dict(c.commodity_catalog)
        units={catalog.commodity(cid).unit for cid in catalog.sector_outputs}
        if len(units)>1 and any(t.metric in {"production_units","consumption_units","quoted_price_mean_cents"} for t in targets):
            raise ValueError("aggregate observable incompatible with mixed commodity units")
    needed=sorted({t.key for t in targets})
    values={k:[] for k in needed}
    for seed in sorted(seeds):
        cfg=Scenario.from_dict({**c.to_dict(),"seed":seed})
        sim=Simulation(cfg)
        periods=[observe(sim,sim.step().metrics) for _ in range(max(t.step for t in targets))]
        check_metrics(periods,len(periods))
        for step,metric in needed:
            v=periods[step-1].get(metric)
            if v is None:raise ValueError(f"undefined observable {metric} at {step}, seed {seed}")
            values[step,metric].append(_finite(v))
    return {k:dict(mean=statistics.mean(v),sample_sd=statistics.stdev(v) if len(v)>1 else None,n=len(v))
            for k,v in values.items()}

def score(targets,predicted):
    # Dimensionless weighted squared residual, not an asserted likelihood.
    rows=[];terms=[];weights=[]
    for t in targets:
        p=predicted[t.key];r=(p["mean"]-t.value)/t.scale
        term=t.weight*r*r
        if not math.isfinite(term):raise ValueError("calibration objective overflows")
        terms.append(term);weights.append(t.weight)
        rows.append(dict(step=t.step,metric=t.metric,unit=t.unit,observed=t.value,
                         scale=t.scale,weight=t.weight,predicted_mean=p["mean"],
                         simulated_sample_sd=p["sample_sd"],n=p["n"],scaled_residual=r))
    cost=math.fsum(terms)/math.fsum(weights)
    if not math.isfinite(cost):raise ValueError("nonfinite calibration objective")
    return cost,rows

def calibrate(plan:dict,dataset:Dataset)->dict:
    candidates=compile_calibration(plan)
    training=tuple(t for t in dataset.observations if t.split=="train")
    holdout=tuple(t for t in dataset.observations if t.split=="holdout")
    if not training or not holdout:raise ValueError("missing calibration split")
    fit=[]
    for parameters,c in candidates:
        try:
            cost,rows=score(training,predictions(c,plan["train_seeds"],training))
            fit.append(dict(parameters=parameters,config_sha256=digest(c.to_dict()),status="evaluated",training_loss=cost,training=rows))
        except (ValueError,AssertionError,OverflowError,ArithmeticError) as e:
            fit.append(dict(parameters=parameters,config_sha256=digest(c.to_dict()),status="failed",error_type=type(e).__name__,message=str(e)))
    valid=[r for r in fit if r["status"]=="evaluated"]
    if not valid:raise ValueError("no valid calibration candidate")
    # Deterministic canonical tie break; near ties remain explicit, not unique estimates.
    best=min(valid,key=lambda r:(r["training_loss"],canonical(r["parameters"])))
    tolerance=plan["tie_tolerance"]
    ties=[r["parameters"] for r in valid if r["training_loss"]<=best["training_loss"]+tolerance]
    selected=next(c for p,c in candidates if p==best["parameters"])
    # Holdout is evaluated ONLY for the training-selected candidate.
    try:
        loss,rows=score(holdout,predictions(selected,plan["holdout_seeds"],holdout))
        validation=dict(status="evaluated",loss=loss,observations=rows)
    except (ValueError,AssertionError,OverflowError,ArithmeticError) as e:
        validation=dict(status="failed",error_type=type(e).__name__,message=str(e))
    return dict(schema_version=1,plan=plan,plan_sha256=digest(plan),dataset=dataset.metadata,
        runtime=runtime(),candidate_count=len(fit),failed_candidates=len(fit)-len(valid),
        candidates=fit,selected_parameters=best["parameters"],training_loss=best["training_loss"],
        holdout=validation,near_optimal_parameters=ties,
        identifiability="nonunique_on_grid" if len(ties)>1 else "single_grid_minimum_not_global_identifiability",
        parameter_provenance="User-declared finite candidate grid; no inferred empirical priors.",
        objective="weighted mean squared scaled residual; scales/weights declared in observations",
        validation_scope="synthetic self-recovery only" if dataset.metadata["synthetic"] else "user-supplied mapped observations; external validity not independently certified",
        limitation="Seed variability is simulator Monte Carlo variability, not empirical or parameter uncertainty. Holdout not used in selection. No policy recommendation.")

def run_calibration(plan_path,observations_path,metadata_path,output):
    plan=read_json(Path(plan_path));dataset=load_dataset(observations_path,metadata_path)
    report=calibrate(plan,dataset)
    atomic_json(Path(output),sealed(report))
    return report
