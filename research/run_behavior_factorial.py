"""E2 paired 2×2×2 mechanism factorial with preregistered held-out regime."""
from dataclasses import replace
from itertools import product
from pathlib import Path
import argparse,hashlib,json,statistics,subprocess
from civitas.engine import Simulation
from civitas.world_genesis import state_fingerprint
from research.run_demand_diagnostics import scenarios,diag,CHECKS

def run(output):
    output.mkdir(parents=True,exist_ok=True)
    records=[]
    for regime,population,seeds in (("exploratory",1000,(1,2,3,4)),("held_out",2000,(101,102))):
        for seed in seeds:
            anchor=replace(scenarios(population=population,steps=48)[0],seed=seed)
            initials=set();rngs=set()
            for price,hiring,reserve in product(("inventory","affordability_guard"),("adaptive","stationary"),(0,1500)):
                cfg=replace(anchor,price_update_rule=price,hiring_expectation_rule=hiring,discretionary_cash_reserve_cents=reserve)
                sim=Simulation(cfg);initials.add(state_fingerprint(sim.state))
                rows=[]
                for _ in range(cfg.steps):
                    m=sim.step().metrics
                    assert all(m[k]==0 for k in CHECKS)
                    rows.append(dict(diag(sim,m),reserve_blocked=m.get("discretionary_reserve_blocked_units",0),
                                     inequality=m["disposable_income_gini"]))
                rngs.add(json.dumps(sim.rng.bit_generator.state,sort_keys=True))
                records.append(dict(regime=regime,seed=seed,config=cfg.to_dict(),price=price,hiring=hiring,reserve=reserve,periods=rows))
            assert len(initials)==len(rngs)==1
    contrasts={}
    for regime in ("exploratory","held_out"):
        cells=[r for r in records if r["regime"]==regime]
        for price,hiring in product(("inventory","affordability_guard"),("adaptive","stationary")):
            pairs=[]
            for seed in sorted({r["seed"] for r in cells}):
                a,b=[next(r for r in cells if r["seed"]==seed and r["price"]==price and r["hiring"]==hiring and r["reserve"]==q) for q in (0,1500)]
                pairs.append(b["periods"][-1]["production_units"]-a["periods"][-1]["production_units"])
            mean=statistics.mean(pairs);sd=statistics.stdev(pairs)
            half=1.96*sd/len(pairs)**0.5
            contrasts[f"{regime}/{price}/{hiring}"]=dict(n=len(pairs),mean=mean,approx_mc95=[mean-half,mean+half],paired_differences=pairs)
    payload=json.dumps(records,sort_keys=True,allow_nan=False).encode()
    (output/"cells.json").write_bytes(payload)
    report=dict(source_sha=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
        simulations=len(records),periods=sum(len(r["periods"]) for r in records),
        matched_initial_states=True,matched_rng=True,accounting_discrepancies=0,
        raw_sha256=hashlib.sha256(payload).hexdigest(),reserve_effect=contrasts,
        limitation="Synthetic rule comparison; held-out regime fixed before execution; MC intervals are not empirical uncertainty.")
    (output/"summary.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print(json.dumps(report,indent=2))
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--output",type=Path,required=True)
    run(p.parse_args().output)
