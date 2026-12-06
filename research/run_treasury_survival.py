"""Paired first-pass survival experiment; no parameter selection or engine edits."""
import argparse
from dataclasses import replace
import hashlib
import json
from pathlib import Path
from statistics import mean

from civitas.engine import Simulation
from civitas.experiments import atomic_json, digest, runtime
from civitas.model import Scenario

ARMS = {
    "legacy65": dict(dividend_share=.65),
    "fixed100": dict(dividend_share=1.0),
    "treasury1": dict(treasury_distribution=dict(version=1, reserve_periods_bps=10000, surplus_payout_bps=10000)),
    "treasury3": dict(treasury_distribution=dict(version=1, reserve_periods_bps=30000, surplus_payout_bps=10000)),
}
METRICS = ("employment_rate", "production_units", "consumption_units")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--steps", type=int, default=240)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.steps < 60 or args.output.exists():
        raise ValueError("require >=60 periods and new output")
    base = replace(Scenario.from_file("scenarios/market.json"), seed=args.seed, steps=args.steps)
    rows = {}
    initial = None
    for name, changes in ARMS.items():
        c = replace(base, **changes)
        sim = Simulation(c)
        state = sim.state
        fingerprint = digest(dict(cash=state.household_cash.tolist(), firms=state.firm_cash.tolist(),
            skills=state.skills.tolist(), participation=state.participation.tolist(),
            owners=[x.tolist() for x in state.firm_owner_households],
            rng=sim.rng.bit_generator.state, resource=state.resource))
        if initial is None:
            initial = fingerprint
        assert initial == fingerprint
        trajectory = []
        for _ in range(args.steps):
            p = sim.step()
            m = p.metrics
            for key, value in m.items():
                if "discrepancy" in key and value is not None:
                    assert value == 0, (name, key, value)
            assert m["total_money_cents"] == sim.state.initial_total_money
            trajectory.append(dict(m, firm_cash_cents=sum(map(int, sim.state.firm_cash))))
        first = {k: mean(m[k] for m in trajectory[:30]) for k in METRICS}
        last = {k: mean(m[k] for m in trajectory[-30:]) for k in METRICS}
        ratios = {k: last[k]/first[k] if first[k] else None for k in METRICS}
        survived = all(v is not None and v >= .8 for v in ratios.values()) and last["employment_rate"] >= .3
        checkpoints = {str(t): {k: trajectory[t-1][k] for k in (
            "employment_rate", "production_units", "consumption_units",
            "household_monetary_assets_cents", "firm_cash_cents", "dividends_cents",
            "resource_stock", "disposable_income_gini", "quoted_price_mean_cents")}
            for t in (1, 12, 30, 60, 120, 240) if t <= args.steps}
        summary = dict(first30=first, last30=last, ratios=ratios, survival_screen=survived,
            checkpoints=checkpoints, zero_accounting_residuals=True,
            end_rng_sha256=digest(sim.rng.bit_generator.state), initial_sha256=fingerprint)
        rows[name] = dict(config=c.to_dict(), metrics=trajectory, summary=summary)
        print("TREASURY_RESULT "+json.dumps(dict(seed=args.seed, arm=name, **summary), sort_keys=True), flush=True)
    atomic_json(args.output, dict(seed=args.seed, periods=args.steps, runtime=runtime(), arms=rows,
        limitation="Synthetic survival screen, not proof of stability or empirical validation."))

if __name__ == "__main__":
    main()
