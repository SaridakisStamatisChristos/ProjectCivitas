"""E1: restore historical records without altering them; re-run control paths."""
from __future__ import annotations
import argparse, gzip, hashlib, json, platform, subprocess
from dataclasses import replace
from pathlib import Path
import numpy as np
from civitas.engine import Simulation
from research.run_demand_diagnostics import scenarios, diag, sha, CHECKS
from research.run_price_hiring_stability import configs
from research.restore_demand_diagnostics import restore as restore_demand
from research.restore_price_hiring_stability import restore as restore_prices

ROOT=Path(__file__).resolve().parents[1]

def compare(config, archive_cell):
    old=json.loads(gzip.decompress(archive_cell.read_bytes()))
    projected=config.to_dict()
    omitted=[]
    if config.name=="control":
        # The demand archive predates the two price-rule fields. The old
        # model is inspectable at ba54ff516c4d90616a6e54d3594537c10c99f108.
        if projected["price_update_rule"]!="inventory" or projected["price_affordability_floor"]!=0.25:
            raise ValueError("non-historical price settings")
        omitted=["price_update_rule","price_affordability_floor"]
        for key in omitted: del projected[key]
    if old["config_sha256"]!=sha(projected):
        raise ValueError("historical configuration does not match explicit schema projection")
    sim=Simulation(config)
    differences=[]
    rows=[]
    for previous in old["periods"]:
        metrics=sim.step().metrics
        row=diag(sim,metrics)
        if any(row[k]!=0 for k in CHECKS):
            raise AssertionError("current accounting discrepancy")
        for key,value in previous.items():
            if row.get(key)!=value:
                differences.append(dict(step=row["step"],metric=key,old=value,new=row.get(key)))
        rows.append(dict(row,loan_stock_cents=metrics["firm_loan_liabilities_cents"],
                         inequality=metrics["disposable_income_gini"]))
    return dict(seed=config.seed,arm=config.name,population=config.population,
        config_sha256=old["config_sha256"],current_config_sha256=sha(config.to_dict()),schema_projection_omitted=omitted,archive_source=old["source_sha256"],
        archive_cell_sha256=hashlib.sha256(archive_cell.read_bytes()).hexdigest(),
        compared_cells=sum(len(p) for p in old["periods"]),differences=differences,
        old_end_rng=old.get("end_rng_state_sha256",old.get("end_rng_sha256")),
        current_end_rng=sha(sim.rng.bit_generator.state),periods=rows)

def run(output):
    output.mkdir(parents=True,exist_ok=True)
    demand=output/"historical-demand"
    price=output/"historical-price"
    archives={}
    for label,source,target,restore in (
        ("demand",ROOT/"research/v02_demand_diagnostics_raw.zip",demand,restore_demand),
        ("price",ROOT/"research/v02_price_hiring_10000_72_raw.tar.xz",price,restore_prices)):
        archives[label]=dict(archive_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                             audit=(restore(source,target,historical_source_sha256="7fcd60b536713884fe42cf74572c4f15e4c0ecaa45c1141e7d2e45478063df8e") if label=="price" else restore(source,target)))
    cells=[]
    for seed in (1,2,3,4,5,6,7,8):
        cfg=replace(scenarios()[0],seed=seed)
        cells.append(compare(cfg,demand/f"seed_{seed:04d}"/"control.json.gz"))
    for seed in (1,2):
        for cfg in configs():
            cfg=replace(cfg,seed=seed)
            cells.append(compare(cfg,price/f"seed_{seed:04d}"/f"{cfg.name}.json.gz"))
    raw=json.dumps(cells,sort_keys=True,allow_nan=False).encode()
    (output/"replication.json").write_bytes(raw)
    controls=[c for c in cells if c["arm"]=="control"]
    observations={}
    for step in (24,48):
        keys=("production_units","firm_cash_share","household_cash_share",
              "budget_unmet_share_of_attempts","employed","resource_stock",
              "quoted_price_mean_cents","total_inventory_units","loan_stock_cents","inequality")
        observations[str(step)]={key:sum(c["periods"][step-1][key] for c in controls)/len(controls)
                                 for key in keys}
    report=dict(source_sha=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
        environment=dict(python=platform.python_version(),numpy=np.__version__,platform=platform.platform()),
        archive_audits=archives,replications=len(cells),periods=sum(len(c["periods"]) for c in cells),
        compared_cells=sum(c["compared_cells"] for c in cells),
        mismatch_count=sum(len(c["differences"]) for c in cells),
        first_differences=[dict(seed=c["seed"],arm=c["arm"],differences=c["differences"][:4])
                           for c in cells if c["differences"]],
        rng_matches=sum(c["old_end_rng"]==c["current_end_rng"] for c in cells),
        control_means=observations,record_sha256=hashlib.sha256(raw).hexdigest(),
        limitation="Historical synthetic model; matched trajectories are not empirical validation. All differences retained.")
    (output/"summary.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print(json.dumps(report,indent=2,allow_nan=False))
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--output",type=Path,required=True)
    run(p.parse_args().output)
