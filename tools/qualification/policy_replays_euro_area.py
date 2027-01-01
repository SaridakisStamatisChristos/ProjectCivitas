"""R6: matched policy replays on the calibrated euro-area genesis (diagnostic).

Each policy arm shares its seed, initial state and every rule with its control
until the shock quarter, then changes exactly one declared policy input. Pre-shock
trajectories are checked to be identical; every period passes all accounting
checks. Directions of response are findings, never requirements.

The energy arm is a domestic energy-cost shock (cost-push only): CIVITAS has no
rest-of-world sector, so the higher cost is paid to the Treasury rather than
leaking abroad. The bank-run arm uses the existing M6 deposit-run mechanism.
"""
import argparse
import json
from dataclasses import replace
from pathlib import Path
from statistics import median

from civitas.engine import Simulation
from civitas.euro_area_genesis import quarterly_rate_bps, scenario
from civitas.experiments import atomic_json
from civitas.persistence import config_digest

SHOCK = 16
CHECKS = ('money_discrepancy_cents', 'goods_discrepancy_units', 'loan_discrepancy_cents', 'resource_discrepancy_units')
MARKET = dict(reserve_target_bps=10000, liquidity_premium_bps=50, loss_premium_bps=40, markup_bps=20, cap_bps=1000)


def scale_budget(budget, factor):
    orders = [dict(o, units=max(0, round(o["units"] * factor)), budget_cents=max(0, round(o["budget_cents"] * factor)))
              if o["step"] >= SHOCK else o for o in budget["orders"]]
    payroll = [dict(p, max_workers=max(0, round(p["max_workers"] * factor)), budget_cents=max(0, round(p["budget_cents"] * factor)))
               if p["step"] >= SHOCK else p for p in budget["payroll"]]
    return dict(budget, orders=orders, payroll=payroll)


def tax_from(c, change):
    """Apply ``change(row)`` to the tax schedule in force from the shock quarter on."""
    rows = c.tax_policy["schedule"]
    before, after = [r for r in rows if r["step"] < SHOCK], [r for r in rows if r["step"] >= SHOCK]
    if not after or after[0]["step"] != SHOCK:
        after = [dict(before[-1], step=SHOCK)] + after
    return dict(schema_version=1, schedule=before + [dict(r, **change(r)) for r in after])


def rate_path(c, extra_bps):
    """The policy rate fixed at its genesis level except for eight quarters from the shock."""
    neutral = c.central_bank_rate_bps
    schedule = [] if not extra_bps else [dict(step=SHOCK, rate_bps=max(0, neutral + extra_bps)),
                                         dict(step=SHOCK + 8, rate_bps=neutral)]
    return replace(c, central_bank_rule=dict(mode="scheduled", floor_bps=0, cap_bps=500, schedule=schedule))


def energy_arm(c):
    """Continue the control's state from the shock quarter under a 50% higher
    per-unit production cost (a dated regime switch, so pre-shock paths match)."""
    return ("switch", c, replace(c, resource_extraction_fee_cents_per_unit=round(c.resource_extraction_fee_cents_per_unit * 1.5)))


def arms(seed, households, steps, params, closure=False, firms=5):
    c = scenario(seed=seed, households=households, firms_per_sector=firms, steps=steps, params=params, closure=closure)
    neutral = c.central_bank_rate_bps
    hike = quarterly_rate_bps(0.0275 + 0.0025) - neutral
    yield "fiscal", "control", c
    yield "fiscal", "tax_cut", replace(c, tax_policy=tax_from(
        c, lambda r: dict(brackets=[dict(b, rate_bps=b["rate_bps"] - 500) for b in r["brackets"]])))
    yield "fiscal", "spending_up", replace(c, public_budget=scale_budget(c.public_budget, 1.2))
    yield "fiscal", "austerity", replace(c, public_budget=scale_budget(c.public_budget, 0.8))
    yield "fiscal", "unemployment_support", replace(c, tax_policy=tax_from(
        c, lambda r: dict(benefit_per_worker_cents=round(r["benefit_per_worker_cents"] * 1.5))))
    # In the monetary pair the fixed scenario loan rate would act as a floor above
    # the policy rate and block transmission; set it to the policy rate so new
    # lending is priced by the market-rate rule (policy rate plus premia).
    rates = replace(c, market_rate_policy=MARKET, credit_interest_bps=neutral,
                    central_bank_rule=dict(mode="scheduled", floor_bps=0, cap_bps=500, schedule=[]))
    # Domestic energy-cost shock: the per-unit production cost on all output rises
    # 50% from the shock quarter. Cost-push only: the engine has no rest-of-world
    # sector, so the payment stays domestic (it reaches the Treasury), unlike a
    # real imported-energy shock.
    yield "fiscal", "energy_cost_shock", energy_arm(c)
    # Banking crisis: a run on bank 0 plus a 50% valuation haircut on its first
    # loan at the shock quarter, through the existing M6 crisis mechanisms.
    yield "fiscal", "bank_run", replace(c, deposit_run=dict(step=SHOCK, bank_index=0, share_bps=5000),
                                        contagion_resolution_rounds=4,
                                        deposit_resolution=dict(protected_cap_minor=10**12, protection_budget_minor=0))
    if closure:
        # The closed genesis already prices loans off the policy rate. Its Taylor rule would
        # undo a shock, so both arms fix the rate path; 100 bps a quarter is about 4 points a year.
        yield "monetary", "control", rate_path(c, 0)
        yield "monetary", "rate_up_100", rate_path(c, 100)
        yield "monetary", "rate_up_200", rate_path(c, 200)
        yield "monetary", "rate_cut_to_zero", rate_path(c, -c.central_bank_rate_bps)
        return
    yield "monetary", "control", rates
    yield "monetary", "three_hikes", replace(rates, central_bank_rule=dict(
        mode="scheduled", floor_bps=0, cap_bps=500,
        schedule=[dict(step=SHOCK + i, rate_bps=neutral + (i + 1) * hike) for i in range(3)]))


def run(c):
    switch = None
    if isinstance(c, tuple):
        _, c, switch = c
    s = Simulation(c, history_audit_every=25)  # the final replay below covers the whole run
    rows = []
    for t in range(c.steps):
        if switch is not None and t == SHOCK:
            s = Simulation(switch, state=s.state, rng_state=s.rng.bit_generator.state, history_audit_every=25)
        m = s.step().metrics
        if any(m.get(k, 0) for k in CHECKS):
            raise AssertionError(f"accounting discrepancy at {t}")
        ind = m["fiscal_monetary_regime"]["indicators"]
        rows.append(dict(step=t, output=m["macro_reference_net_output_cents"], unemployed=m["total_unemployed"],
                         labour=m["labor_force"], consumption=m["consumption_units"], cpi_bps=m["price_indices"]["cpi_inflation_bps"],
                         balance=ind["overall_cash_balance"], debt=ind["gross_debt"], loans=m["bank_loan_assets_cents"], capital_added=m["capital_added_units"],
                         new_credit_rate=m["macro_chronology"]["new_credit_rate_bps"],
                         market_loan_rate=(min(q["rate_bps"] for q in m["market_lending_quotes"].values())
                                           if m.get("market_lending_quotes") else None),
                         gini=m["modeled_net_worth_gini"],
                         household_liquid=int(s.state.household_cash.sum() + s.state.household_savings.sum())))
    s.verify_history()
    return dict(config_sha256=config_digest(c), switched_config_sha256=config_digest(switch) if switch else None, trajectory=rows)


def summary(rows):
    post = rows[SHOCK:]
    return dict(output_after_shock=sum(r["output"] for r in post),
                final_unemployment_rate=post[-1]["unemployed"] / post[-1]["labour"],
                mean_unemployment_after=sum(r["unemployed"] / r["labour"] for r in post) / len(post),
                cumulative_balance_after=sum(r["balance"] for r in post), final_debt=post[-1]["debt"],
                capital_added_after=sum(r["capital_added"] for r in post),
                mean_unemployment_quarters_5_to_12=sum(r["unemployed"] / r["labour"] for r in post[4:12]) / len(post[4:12]),
                final_loans=post[-1]["loans"], final_household_liquid=post[-1]["household_liquid"],
                missing_cpi_after=sum(r["cpi_bps"] is None for r in post))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--calibration", type=Path)
    p.add_argument("--seeds", type=int, nargs="+", default=[301, 302, 303])
    p.add_argument("--households", type=int, default=600)
    p.add_argument("--firms", type=int, default=5, help="companies per industry")
    p.add_argument("--steps", type=int, default=36)
    p.add_argument("--closure", action="store_true", help="use the closed genesis (macro_closure rules)")
    p.add_argument("--arms", nargs="+", help="run only these arms besides the controls")
    a = p.parse_args()
    params = json.loads(a.calibration.read_text())["best"] if a.calibration else None
    records, deltas = {}, {}
    cache = a.output.with_suffix(".runs.jsonl")
    done = {}
    if cache.exists():
        for line in cache.read_text().splitlines():
            r = json.loads(line)
            done[(r["seed"], r["family"], r["name"], r["households"], r["steps"])] = r["result"]
    for seed in a.seeds:
        group = {}
        for family, name, c in arms(seed, a.households, a.steps, params, a.closure, a.firms):
            if a.arms and name != "control" and name not in a.arms:
                continue
            key = (seed, family, name, a.households, a.steps)
            if key not in done:
                done[key] = run(c)
                with cache.open("a") as handle:
                    handle.write(json.dumps(dict(seed=seed, family=family, name=name, households=a.households,
                                                 steps=a.steps, result=done[key])) + "\n")
            group[(family, name)] = done[key]
        for family in ("fiscal", "monetary"):
            control = group[(family, "control")]
            for (fam, name), r in group.items():
                if fam != family or name == "control":
                    continue
                assert r["trajectory"][:SHOCK] == control["trajectory"][:SHOCK], f"{name} differs before shock"
                cs, rs = summary(control["trajectory"]), summary(r["trajectory"])
                deltas.setdefault(f"{family}:{name}", []).append({k: rs[k] - cs[k] for k in cs})
        records[str(seed)] = {f"{f}:{n}": v for (f, n), v in group.items()}
    ranges = {arm: {k: dict(min=min(d[k] for d in rows), median=median(d[k] for d in rows), max=max(d[k] for d in rows))
                    for k in rows[0]} for arm, rows in deltas.items()}
    result = dict(schema_version=1, shock_quarter=SHOCK, seeds=a.seeds, households=a.households, steps=a.steps, firms_per_sector=a.firms,
                  closure=a.closure, params=params, paired_delta_ranges=ranges, records=records,
                  not_run={"imported_energy_shock": "see energy_2022_euro_area.py for the closed genesis; here a domestic "
                                                    "energy-cost arm is run instead"},
                  limitations="Synthetic matched replays; seed ranges are descriptive, not probabilities or "
                              "empirical multipliers. Directions are findings, not requirements.")
    atomic_json(a.output, result)
    print(json.dumps(ranges, indent=1))
