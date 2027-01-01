"""M2.5 multi-seed banking qualification; synthetic trajectories, not calibration."""
import argparse
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time

from civitas import sdk
from civitas.engine import Simulation
from civitas.experiments import atomic_json
from civitas.model import Scenario
from civitas.persistence import checkpoint_load, checkpoint_save, config_digest

ROOT=Path(__file__).resolve().parents[2]
PRIOR="3a365bb95ac0a0ea356ec0d2da71d43a2ab6e6fe"
SEEDS=(7,13,29)
STEPS=8
STOCKS=("base_money_cents","broad_money_cents","bank_book_equity_cents",
        "bank_loan_assets_cents","bank_interest_assets_cents","bank_deposit_liabilities_cents",
        "bank_pending_payment_cents","bank_interbank_principal_cents",
        "bank_interbank_interest_cents","bank_insolvent_count")
FLOWS=("bank_loan_origination_cents","bank_loan_repayment_cents","bank_interest_paid_cents",
       "loan_defaults_cents","bank_deposit_haircuts_cents","bank_protection_paid_cents",
       "bank_run_demand_cents","bank_run_cohort_settled_cents","bank_interbank_funding_cents",
       "bank_interbank_repayment_cents","bank_interbank_writeoffs_cents","macro_gross_cash_transfer_cents")
ERRORS=("money_discrepancy_cents","goods_discrepancy_units","loan_discrepancy_cents",
        "interest_discrepancy_cents","firm_cashflow_discrepancy_cents",
        "firm_book_equity_discrepancy_cents","bank_discrepancy_cents")
PROBE=r"""
from dataclasses import replace
import json,sys
from pathlib import Path
from civitas.model import Scenario
from civitas.engine import Simulation
from civitas.persistence import checkpoint_save
root=Path(sys.argv[1])
for name in ("integrated_funded_economy_v1","integrated_endogenous_deposits_v1","integrated_two_bank_queued_savings_v1","funding"):
    file="integrated_two_bank_queued_savings_v1" if name=="funding" else name
    c=Scenario.from_file("scenarios/"+file+".json")
    if name=="funding":
        c=replace(c,deposit_run={"step":0,"bank_index":0,"share_bps":5000},
                  deposit_funding={"max_outstanding_minor":30000,"term_periods":2,"rate_bps":100},
                  deposit_prudential={"sector_risk_weights_bps":[10000]*3,"concentration_equity_bps":None,"reserve_buffer_minor":80000},
                  labor_participation=0,capital_investment_budget_share=0,credit_repayment_fraction=0,
                  credit_interest_bps=0,household_savings_rate=0,firm_salvage_enabled=False)
    s=Simulation(c)
    s.run(2)
    checkpoint_save(root/(name+"-prior.npz"),c,s.state,s.rng.bit_generator.state)
    rows=[p.metrics for p in s.run(3)]
    checkpoint_save(root/(name+"-final.npz"),c,s.state,s.rng.bit_generator.state)
    (root/(name+"-rows.json")).write_text(json.dumps(rows,sort_keys=True,allow_nan=False),encoding="utf-8")
"""

def migration(previous,root):
    root.mkdir()
    subprocess.run([sys.executable,"-c",PROBE,str(root)],cwd=previous,
                   env=dict(os.environ,PYTHONPATH=str(previous/"src")),check=True)
    results={}
    for path in sorted(root.glob("*-prior.npz")):
        name=path.name.removesuffix("-prior.npz")
        c,state,rng=checkpoint_load(path)
        assert not c.deposit_cross_bank_credit
        sim=Simulation(c,state=state,rng_state=rng)
        actual=[p.metrics for p in sim.run(3)]
        assert actual==json.loads((root/(name+"-rows.json")).read_text(encoding="utf-8")),name
        end=root/(name+"-candidate.npz")
        checkpoint_save(end,c,sim.state,sim.rng.bit_generator.state)
        prior=sdk._checkpoint_content(root/(name+"-final.npz"))
        assert sdk._checkpoint_content(end)==prior,name
        results[name]={"matched_members":len(prior),"periods":3}
    assert len(results)==4
    return results

def verify_case(c,path):
    sdk.run(c,path,steps=STEPS)
    audit=sdk.audit_run(path)
    assert audit["exact_replay"]
    records=sdk.inspect_run(path)["observations"]
    assert len(records)==STEPS
    for row in records:
        assert all(row[k]==0 for k in ERRORS if k in row),row["step"]
        assert row["macro_base_money_cents"]==records[0]["macro_base_money_cents"]
        assert all(v==0 for v in row["environment_discrepancies"].values())
        assert row["environment_regenerated"]["ore"]==0
        if "commercial_bank_books" in row:
            books=list(row["commercial_bank_books"].values())
            assert sum(b["reserves"] for b in books)==row["macro_base_money_cents"]
            assert sum(b["interbank_assets"] for b in books)==sum(b["interbank_liabilities"] for b in books) if "interbank_assets" in books[0] else True
    trajectory=[{"step":r["step"],**{k:r[k] for k in STOCKS+FLOWS if k in r},
                 "ore":r["environment_stocks"]["ore"],"production":r["production_units"],
                 "employment":r["employment_rate"],"commercial_bank_books":r.get("commercial_bank_books")} for r in records]
    return {"seed":c.seed,"config_sha256":config_digest(c),"periods":STEPS,"exact_replay":True,
            "totals":{k:sum(r.get(k,0) for r in records) for k in FLOWS},
            "trajectory":trajectory}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--previous",type=Path,required=True)
    parser.add_argument("--source-sha",required=True)
    args=parser.parse_args();root=args.output.resolve();root.mkdir(parents=True,exist_ok=False)
    start=time.perf_counter()
    fixed=Scenario.from_file(ROOT/"scenarios/integrated_funded_economy_v1.json")
    cross=Scenario.from_file(ROOT/"scenarios/integrated_two_bank_cross_credit_v1.json")
    stress=replace(cross,deposit_run={"step":2,"bank_index":0,"share_bps":5000},
                   deposit_funding={"max_outstanding_minor":30000,"term_periods":2,"rate_bps":100},
                   deposit_prudential={"sector_risk_weights_bps":[10000]*3,"concentration_equity_bps":None,"reserve_buffer_minor":80000},
                   deposit_resolution={"protected_cap_minor":1000,"protection_budget_minor":0})
    cases={}
    for label,base in (("fixed",fixed),("cross-credit",cross),("stress",stress)):
        for seed in SEEDS:
            name=f"{label}-{seed}"
            cases[name]=verify_case(replace(base,seed=seed),root/name)
    prior=migration(args.previous.resolve(),root/"migration")
    # Verify a real split checkpoint with cross-bank lending enabled.
    sdk.run(cross,root/"split-first",steps=4)
    sdk.resume(root/"split-first"/"checkpoint.npz",root/"split-second",steps=4)
    for name in ("split-first","split-second"):assert sdk.audit_run(root/name)["exact_replay"]
    assert sdk.inspect_run(root/"cross-credit-7")["observations"]==sdk.inspect_run(root/"split-first")["observations"]+sdk.inspect_run(root/"split-second")["observations"]
    assert sdk._checkpoint_content(root/"cross-credit-7"/"checkpoint.npz")==sdk._checkpoint_content(root/"split-second"/"checkpoint.npz")
    files={str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}
    summary={"status":"PASS","source_sha":args.source_sha,"previous_source":PRIOR,
             "python":sys.version,"platform":platform.platform(),"cases":cases,"migration":prior,
             "exact_split_checkpoint":True,"files_sha256":files,"wall_seconds":time.perf_counter()-start,
             "limitation":"Synthetic software qualification; adverse economic outcomes retained, no stability or empirical gate."}
    atomic_json(root/"qualification.json",summary)
    print(json.dumps({"status":"PASS","source_sha":args.source_sha,"cases":{k:v["totals"] for k,v in cases.items()},"migration":prior,"wall_seconds":summary["wall_seconds"]},sort_keys=True,allow_nan=False))

if __name__=="__main__":main()
