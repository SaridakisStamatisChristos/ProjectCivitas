"""M1.5 fixed-base integrated foundation: executable, scoped qualification."""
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
from civitas.visualization import from_runs, render, export_data

ROOT = Path(__file__).resolve().parents[2]
ORIGIN = "66a4ae2dddd3be35ffaa5982f44ed7aeffe38171"
ACTIVITY = ("bank_deposits_cents", "bank_loan_origination_cents", "interest_accrued_cents",
            "government_tax_revenue_cents", "fiscal_bond_issuance_cents",
            "intermediate_purchases_cents", "production_units", "loan_defaults_cents",
            "capital_added_units")
PROBE = r"""
import json, sys
from pathlib import Path
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.persistence import checkpoint_save
root=Path(sys.argv[1])
c=Scenario.from_file("scenarios/production_network.json")
s=Simulation(c)
s.run(3)
checkpoint_save(root/"prior.npz",c,s.state,s.rng.bit_generator.state)
rows=[p.metrics for p in s.run(4)]
checkpoint_save(root/"prior-final.npz",c,s.state,s.rng.bit_generator.state)
print(json.dumps(rows,sort_keys=True,allow_nan=False))
"""


def prior_parity(previous, root):
    root.mkdir()
    proc = subprocess.run([sys.executable, "-c", PROBE, str(root)], cwd=previous,
                          env=dict(os.environ, PYTHONPATH=str(previous/"src")),
                          capture_output=True, text=True, check=True)
    expected = json.loads(proc.stdout)
    c, state, rng = checkpoint_load(root/"prior.npz")
    assert c.integrated_macro_version is None
    s = Simulation(c, state=state, rng_state=rng)
    actual = [p.metrics for p in s.run(4)]
    assert actual == expected
    checkpoint_save(root/"candidate-final.npz", c, s.state, s.rng.bit_generator.state)
    a = sdk._checkpoint_content(root/"prior-final.npz")
    b = sdk._checkpoint_content(root/"candidate-final.npz")
    assert a == b
    return dict(origin=ORIGIN, prior_periods=3, compared_periods=4, matched_members=len(a))


def summarize(rows, config):
    for row in rows:
        assert row["macro_base_money_cents"] == rows[0]["macro_base_money_cents"]
        assert row["environment_regenerated"]["ore"] == 0
        assert all(v == 0 for v in row["environment_discrepancies"].values())
        assert all(row[k] == 0 for k in ("money_discrepancy_cents", "goods_discrepancy_units",
                    "firm_book_equity_discrepancy_cents", "loan_discrepancy_cents", "interest_discrepancy_cents"))
    ore = config.production_network["environment"]["resources"][0]["initial"]
    assert ore - sum(row["environment_extracted"]["ore"] for row in rows) == rows[-1]["environment_stocks"]["ore"]
    return dict(population=config.population, seed=config.seed, periods=len(rows),
                config_sha256=config_digest(config),
                totals={k:sum(row[k] for row in rows) for k in ACTIVITY},
                ore_initial=ore, ore_final=rows[-1]["environment_stocks"]["ore"],
                first_ore_exhaustion=next((r["step"] for r in rows if r["environment_stocks"]["ore"]==0),None),
                base_money_cents=rows[-1]["macro_base_money_cents"],
                broad_money_closing_cents=rows[-1]["macro_broad_money_cents"],
                first_employment=rows[0]["employment_rate"], last_employment=rows[-1]["employment_rate"],
                trajectory=[dict(step=r["step"],ore=r["environment_stocks"]["ore"],
                                 employment=r["employment_rate"],production=r["production_units"],
                                 broad_money_cents=r["macro_broad_money_cents"],
                                 net_reference_output_cents=r["macro_reference_net_output_cents"])
                            for r in rows])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--previous",type=Path,required=True)
    parser.add_argument("--source-sha",required=True)
    args=parser.parse_args()
    root=args.output.resolve()
    root.mkdir(parents=True,exist_ok=False)
    t=time.perf_counter()
    c=Scenario.from_file(ROOT/"scenarios/integrated_funded_economy_v1.json")
    full,first,second,large=(root/x for x in ("full","first","second","large"))
    sdk.run(c,full,steps=24)
    sdk.run(c,first,steps=12)
    sdk.resume(first/"checkpoint.npz",second,steps=12)
    scaled=replace(c,population=10000,seed=13,steps=4)
    sdk.run(scaled,large)
    for path in (full,first,second,large):
        assert sdk.audit_run(path)["exact_replay"]
    records=sdk.inspect_run(full)["observations"]
    assert records == sdk.inspect_run(first)["observations"] + sdk.inspect_run(second)["observations"]
    assert sdk._checkpoint_content(full/"checkpoint.npz")==sdk._checkpoint_content(second/"checkpoint.npz")
    small=summarize(records,c)
    big=summarize(sdk.inspect_run(large)["observations"],scaled)
    for k in ACTIVITY[:7]:
        assert small["totals"][k]>0, k
    # Economic outcomes, including complete exhaustion, are NOT gate criteria.
    prior=prior_parity(args.previous.resolve(),root/"main-migration")
    report=sdk.observatory([full],root/"observatory")
    sdk.export_run(full,root/"trajectory.csv")
    for metric,filename in (("environment_stocks:ore","ore-depletion"),("bank_loan_assets_cents","bank-loan-stock")):
        data=from_runs([full],metric)
        render(data,root/(filename+".svg"))
        export_data(data,root/(filename+".csv"))
    files={str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest()
           for p in sorted(root.rglob("*")) if p.is_file()}
    summary=dict(status="PASS",source_sha=args.source_sha,python=sys.version,platform=platform.platform(),
                 small=small,large=big,split=[12,12],exact_final_state=True,main_checkpoint_parity=prior,
                 replayed_periods=52,observatory_files=report["files"],files_sha256=files,
                 wall_seconds=time.perf_counter()-t,
                 limitation="Synthetic software qualification only; single seed per scenario; no economic stability or empirical gate.")
    atomic_json(root/"qualification.json",summary)
    print(json.dumps({k:v for k,v in summary.items() if k!="files_sha256"},sort_keys=True,allow_nan=False))


if __name__=="__main__":
    main()
