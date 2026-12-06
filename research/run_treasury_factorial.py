"""Matched 2x2 ownership/price factorial with the treasury3 rule held fixed."""
import argparse
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
from statistics import mean

import numpy as np
from civitas.engine import Simulation
from civitas.experiments import atomic_json, digest, runtime
from civitas.model import Scenario

ARMS = {
    "narrow_adaptive": (.08, .02),
    "narrow_fixed": (.08, 0.0),
    "broad_adaptive": (1.0, .02),
    "broad_fixed": (1.0, 0.0),
}
POLICY = dict(version=1, reserve_periods_bps=30000, surplus_payout_bps=10000)
METRICS = ("employment_rate", "production_units", "consumption_units")
CHECKPOINT_METRICS = (*METRICS, "household_monetary_assets_cents", "firm_cash_cents",
                      "dividends_cents", "resource_stock", "disposable_income_gini",
                      "quoted_price_mean_cents", "unmet_budget_demand_units",
                      "unmet_stock_demand_units", "liquid_wealth_gini")

def fingerprint(sim):
    s = sim.state
    return digest(dict(cash=s.household_cash.tolist(), firms=s.firm_cash.tolist(),
        skills=s.skills.tolist(), participation=s.participation.tolist(),
        rng=sim.rng.bit_generator.state, resource=s.resource, prices=s.prices.tolist()))

def paired_initial(base, reference, ownership, adjustment):
    # Legacy owner sampling consumes the market RNG before drawing labor/skills.
    # Clone one opening state and change ONLY ownership, rather than initialize
    # a second simulation whose skills and market random numbers would differ.
    c = replace(base, ownership_fraction=ownership, price_adjustment=adjustment)
    state = deepcopy(reference.state)
    if ownership == 1.0:
        state.firm_owner_households = tuple(
            np.arange(len(state.household_cash), dtype=np.int64)
            for _ in state.firm_owner_households)
    sim = Simulation(c, state=state, rng_state=deepcopy(reference.rng.bit_generator.state))
    assert fingerprint(sim) == fingerprint(reference)
    assert all(len(x) == round(len(state.household_cash) * ownership)
               for x in state.firm_owner_households)
    return sim

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--steps", type=int, default=240)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.steps < 60 or args.output.exists():
        raise ValueError("require >=60 periods and new output")
    base = replace(Scenario.from_file("scenarios/market.json"), seed=args.seed,
                   steps=args.steps, treasury_distribution=POLICY)
    reference = Simulation(base)
    arms = {}
    for name, (ownership, adjustment) in ARMS.items():
        sim = paired_initial(base, reference, ownership, adjustment)
        c = sim.scenario
        initial = fingerprint(sim)
        ownership_digest = digest([x.tolist() for x in sim.state.firm_owner_households])
        owner_union = len(set().union(*(set(map(int, x)) for x in sim.state.firm_owner_households)))
        trajectory = []
        for _ in range(args.steps):
            m = sim.step().metrics
            for key, value in m.items():
                if "discrepancy" in key and value is not None:
                    assert value == 0, (name, key, value)
            assert m["total_money_cents"] == sim.state.initial_total_money
            if adjustment == 0:
                assert np.array_equal(sim.state.prices, reference.state.prices)
            trajectory.append(dict(m, firm_cash_cents=sum(map(int, sim.state.firm_cash))))
        first = {k: mean(m[k] for m in trajectory[:30]) for k in METRICS}
        last = {k: mean(m[k] for m in trajectory[-30:]) for k in METRICS}
        ratios = {k: last[k]/first[k] if first[k] else None for k in METRICS}
        survived = all(v is not None and v >= .8 for v in ratios.values()) and last["employment_rate"] >= .3
        checkpoints = {str(t): {k: trajectory[t-1][k] for k in CHECKPOINT_METRICS}
                       for t in (1, 12, 30, 60, 120, 180, 240) if t <= args.steps}
        summary = dict(first30=first, last30=last, ratios=ratios, survival_screen=survived,
            checkpoints=checkpoints, zero_accounting_residuals=True,
            end_rng_sha256=digest(sim.rng.bit_generator.state), initial_nonownership_sha256=initial,
            ownership_sha256=ownership_digest, households_with_any_shares=owner_union,
            owners_per_firm=len(sim.state.firm_owner_households[0]))
        arms[name] = dict(config=c.to_dict(), metrics=trajectory, summary=summary)
        print("FACTORIAL_RESULT "+json.dumps(dict(seed=args.seed, arm=name, **summary), sort_keys=True), flush=True)
    assert len({a["summary"]["end_rng_sha256"] for a in arms.values()}) == 1
    atomic_json(args.output, dict(seed=args.seed, periods=args.steps, runtime=runtime(), arms=arms,
        limitation="Matched synthetic factorial, not proof of stability or empirical validation."))

if __name__ == "__main__":
    main()
