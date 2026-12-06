"""Resource scale x consumption mechanism: paired 2x2 experiment."""
import argparse
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
from statistics import mean

from civitas.engine import Simulation
from civitas.experiments import atomic_json, digest, runtime
from civitas.model import Scenario
from research.run_treasury_factorial import paired_initial, POLICY

BUDGET = dict(version=1, income_bps=9000, wealth_bps=1000)
ARMS = {"baseline_cap": (1, False), "abundant_cap": (100, False),
        "baseline_budget": (1, True), "abundant_budget": (100, True)}
METRICS = ("employment_rate", "production_units", "consumption_units")
FIELDS = (*METRICS, "resource_stock", "resource_extracted", "resource_regenerated",
          "household_monetary_assets_cents", "firm_cash_cents", "dividends_cents",
          "quoted_price_mean_cents", "liquid_wealth_gini", "disposable_income_gini",
          "unmet_budget_demand_units", "unmet_stock_demand_units")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--steps", type=int, default=240)
    parser.add_argument("--output", type=Path, required=True)
    a = parser.parse_args()
    if a.steps < 60 or a.output.exists():
        raise ValueError("require >=60 periods and new output")
    base = replace(Scenario.from_file("scenarios/market.json"), seed=a.seed,
                   steps=a.steps, treasury_distribution=POLICY)
    narrow = Simulation(base)
    reference = paired_initial(base, narrow, 1.0, .02)
    s0 = reference.state
    # Worst-case extraction upper bound for these unchanged no-automation sectors.
    upper = int(base.population * max(q.productivity*q.resource_per_unit
                for q in base.sectors) * 1.25) + len(s0.firm_cash)
    assert base.initial_resource*100 > upper*a.steps
    arms = {}
    for name,(scale, budget) in ARMS.items():
        c = replace(reference.scenario, initial_resource=base.initial_resource*scale,
                    resource_capacity=base.resource_capacity*scale,
                    budget_demand=BUDGET if budget else None)
        state = deepcopy(s0)
        state.resource = state.initial_resource = c.initial_resource
        sim = Simulation(c, state=state, rng_state=deepcopy(reference.rng.bit_generator.state))
        rows = []
        for _ in range(a.steps):
            m = sim.step().metrics
            for key, value in m.items():
                if "discrepancy" in key and value is not None:
                    assert value == 0, (name,key,value)
            assert m["total_money_cents"] == state.initial_total_money
            if scale == 100:
                assert m["resource_stock"] > upper
            rows.append(dict(m, firm_cash_cents=sum(map(int,sim.state.firm_cash))))
        first = {k:mean(m[k] for m in rows[:30]) for k in METRICS}
        last = {k:mean(m[k] for m in rows[-30:]) for k in METRICS}
        ratios = {k:last[k]/first[k] if first[k] else None for k in METRICS}
        summary = dict(first30=first,last30=last,ratios=ratios,
            survival_screen=all(v is not None and v>=.8 for v in ratios.values()) and last["employment_rate"]>=.3,
            checkpoints={str(t):{k:rows[t-1][k] for k in FIELDS}
                         for t in (1,12,30,60,120,180,240) if t<=a.steps},
            zero_accounting_residuals=True,end_rng_sha256=digest(sim.rng.bit_generator.state),
            resource_extraction_upper_bound=upper)
        arms[name]=dict(config=c.to_dict(),metrics=rows,summary=summary)
        print("RESOURCE_DEMAND_RESULT "+json.dumps(dict(seed=a.seed,arm=name,**summary),sort_keys=True),flush=True)
    assert len({x["summary"]["end_rng_sha256"] for x in arms.values()})==1
    atomic_json(a.output,dict(seed=a.seed,periods=a.steps,runtime=runtime(),arms=arms))

if __name__=="__main__":
    main()
