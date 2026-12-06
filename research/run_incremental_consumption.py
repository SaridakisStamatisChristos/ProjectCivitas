"""Abundant-resource incremental consumption experiment, with preserved first pass."""
import argparse
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
from statistics import mean
import numpy as np
from civitas.engine import Simulation
from civitas.experiments import atomic_json,digest,runtime
from civitas.model import Scenario
from research.run_treasury_factorial import paired_initial,POLICY

ARMS={"unit_cap":None,"incremental_90_10":dict(version=2,income_bps=9000,wealth_bps=1000),
      "incremental_cash":dict(version=2,income_bps=10000,wealth_bps=10000)}
KEYS=("employment_rate","production_units","consumption_units")
FIELDS=(*KEYS,"resource_stock","resource_extracted","resource_regenerated","firm_cash_cents",
        "household_monetary_assets_cents","quoted_price_mean_cents","dividends_cents",
        "liquid_wealth_gini","disposable_income_gini","unmet_budget_demand_units",
        "unmet_stock_demand_units","discretionary_extra_units","discretionary_extra_spending_cents",
        "discretionary_stock_unmet_units")
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--seed",type=int,required=True)
    parser.add_argument("--steps",type=int,default=240)
    parser.add_argument("--output",type=Path,required=True)
    a=parser.parse_args()
    if a.steps<60 or a.output.exists():raise ValueError("require >=60 periods and new output")
    base=replace(Scenario.from_file("scenarios/market.json"),seed=a.seed,steps=a.steps,treasury_distribution=POLICY)
    ref=paired_initial(base,Simulation(base),1.0,.02)
    arms={}
    upper=int(base.population*max(q.productivity*q.resource_per_unit for q in base.sectors)*1.25)+len(ref.state.firm_cash)
    assert base.initial_resource*100>upper*a.steps
    for name,policy in ARMS.items():
        c=replace(ref.scenario,initial_resource=base.initial_resource*100,
                  resource_capacity=base.resource_capacity*100,budget_demand=policy)
        s=deepcopy(ref.state);s.resource=s.initial_resource=c.initial_resource
        if policy is not None:s.prior_dividends_cents=np.zeros(len(s.household_cash),dtype=np.int64)
        sim=Simulation(c,state=s,rng_state=deepcopy(ref.rng.bit_generator.state))
        rows=[]
        for _ in range(a.steps):
            m=sim.step().metrics
            assert m["resource_stock"]>upper and m["total_money_cents"]==s.initial_total_money
            assert all(v==0 for k,v in m.items() if "discrepancy" in k and v is not None)
            rows.append(dict(m,firm_cash_cents=sum(map(int,s.firm_cash))))
        first={k:mean(m[k] for m in rows[:30]) for k in KEYS}
        last={k:mean(m[k] for m in rows[-30:]) for k in KEYS}
        ratios={k:last[k]/first[k] if first[k] else None for k in KEYS}
        summary=dict(first30=first,last30=last,ratios=ratios,
            survival_screen=all(v is not None and v>=.8 for v in ratios.values()) and last["employment_rate"]>=.3,
            checkpoints={str(t):{k:rows[t-1].get(k,0) for k in FIELDS} for t in (1,12,30,60,120,180,240) if t<=a.steps},
            total_extra_units=sum(m.get("discretionary_extra_units",0) for m in rows),
            total_extra_spending_cents=sum(m.get("discretionary_extra_spending_cents",0) for m in rows),
            zero_accounting_residuals=True,end_rng_sha256=digest(sim.rng.bit_generator.state))
        arms[name]=dict(config=c.to_dict(),metrics=rows,summary=summary)
        print("INCREMENTAL_RESULT "+json.dumps(dict(seed=a.seed,arm=name,**summary),sort_keys=True),flush=True)
    assert len({x["summary"]["end_rng_sha256"] for x in arms.values()})==1
    atomic_json(a.output,dict(seed=a.seed,periods=a.steps,runtime=runtime(),arms=arms))
if __name__=="__main__":main()
