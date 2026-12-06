"""B5 controlled synthetic experiment; no empirical bankruptcy inference."""
from __future__ import annotations
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import argparse
import json
from pathlib import Path
import statistics
import subprocess
from civitas.engine import Simulation
from research.run_firm_lifecycle import scenario, engineered_opening

KEYS = ("money_discrepancy_cents","resource_discrepancy_units",
        "goods_discrepancy_units","capital_discrepancy_units",
        "firm_cashflow_discrepancy_cents","household_cashflow_discrepancy_cents",
        "loan_discrepancy_cents","firm_book_equity_discrepancy_cents")
ARMS = ("zero_salvage","funded_salvage","incorporation")

def run(seed, stress, ownership):
    base = replace(scenario(seed), steps=12, ownership_fraction=ownership,
                   firm_identity_mode="legal_entity_v1",
                   creditor_priority_rule="seniority_pro_rata_v1")
    anchor=Simulation(base)
    if stress:
        engineered_opening(anchor)
    arms={}
    for name in ARMS:
        c=replace(base,firm_salvage_enabled=name!="zero_salvage",
                  firm_entry_mode="incorporation_v1" if name=="incorporation" else "existing_owner",
                  incorporation_owner_count=2 if name=="incorporation" else 1)
        sim=Simulation(c,state=deepcopy(anchor.state),rng_state=deepcopy(anchor.rng.bit_generator.state))
        rows=[]
        for _ in range(c.steps):
            p=sim.step()
            assert all(p.metrics[k]==0 for k in KEYS), (seed,stress,ownership,name,p.metrics)
            assert p.book_balance_report["book_equity_discrepancy_cents"]==0
            rows.append(dict(metrics=p.metrics,transactions=p.transactions,
                noncash=p.noncash_transactions,physical=p.physical_transactions,
                lifecycle=p.lifecycle_transactions,identity=p.firm_identity_transactions))
        arms[name]=dict(scenario=c.to_dict(),periods=rows,
            defaults=sum(r["metrics"]["loan_defaults_cents"] for r in rows),
            repayments=sum(r["metrics"]["loan_repayment_cents"] for r in rows),
            liquidations=sum(r["metrics"]["firm_liquidations"] for r in rows),
            reentries=sum(r["metrics"]["firm_reentries"] for r in rows),
            final_production=rows[-1]["metrics"]["production_units"],
            cash_events=sum(len(r["transactions"]) for r in rows),
            physical_events=sum(len(r["physical"]) for r in rows))
    return dict(seed=seed,stress=stress,ownership_fraction=ownership,
                opening_money_cents=anchor.state.initial_total_money,arms=arms)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--seeds",type=int,default=6)
    a=parser.parse_args()
    if a.seeds<1:
        parser.error("seeds must be positive")
    a.output.mkdir(parents=True,exist_ok=True)
    cases=[run(seed,stress,ownership) for seed in range(1,a.seeds+1)
           for stress in (False,True) for ownership in (0.1,0.8)]
    raw=(json.dumps(cases,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode()
    (a.output/"cases.json").write_bytes(raw)
    summaries=[]
    for stress in (False,True):
        for ownership in (0.1,0.8):
            group=[x for x in cases if x["stress"]==stress and x["ownership_fraction"]==ownership]
            summaries.append(dict(stress=stress,ownership_fraction=ownership,
                arms={name:{k:sum(x["arms"][name][k] for x in group)
                            for k in ("defaults","repayments","liquidations","reentries",
                                      "cash_events","physical_events")}
                      for name in ARMS},
                paired_mean_final_output_delta={name:statistics.mean(
                    x["arms"][name]["final_production"]-x["arms"]["zero_salvage"]["final_production"]
                    for x in group) for name in ARMS[1:]}))
    summary=dict(source_sha=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
                 seeds=a.seeds,cases=len(cases),simulations=len(cases)*len(ARMS),
                 audited_periods=len(cases)*len(ARMS)*12,accounting_discrepancies=0,
                 cases_sha256=sha256(raw).hexdigest(),groups=summaries,
                 caveat="Engineered opening stress; no empirical calibration or causal real-world claims.")
    (a.output/"summary.json").write_text(json.dumps(summary,indent=2)+"\n")
    print(json.dumps(summary,indent=2))

if __name__=="__main__":
    main()
