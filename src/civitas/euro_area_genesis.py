"""R1 euro-area genesis: build a CIVITAS scenario whose opening economy has
euro-area proportions.

The builder solves for real quantities (household and government final goods,
investment goods, public and private employment) so that, at the declared
prices, the planned expenditure shares of absorption and the employment rate
equal the sourced euro-area targets in ``euro_area_targets_v1.json``. Opening
stocks (household wealth distribution, firm cash, sovereign debt) are sized from
the same targets. Every number is either

* **sourced** -- read from the target file, or
* **assumption** -- a declared modelling choice recorded in ``ASSUMPTIONS``
  with its reason (units, granularity, or a figure not yet sourced).

This module only *builds a scenario*. It runs nothing, forces nothing and adds
no money after genesis; every period afterwards is the ordinary audited engine.
Planned flows are genesis plans, not targets the engine is pushed towards.
"""
from __future__ import annotations

import math
from dataclasses import replace
from importlib import resources
from pathlib import Path

import numpy as np

from civitas.model import Scenario
from civitas.reality_gap import load_targets, target_value

PERIODS_PER_YEAR = 4

ASSUMPTIONS = {
    "household_size": (2, "two workers per household; euro-area average household size not yet sourced"),
    "labour_force_only": (True, "every agent is a labour-force member (participation 1); population outside "
                                "the labour force is not modelled"),
    "productivity_units_per_worker": (10, "unit choice so one household can buy several final goods per quarter"),
    "wage_cents_per_worker_quarter": (1000, "unit choice; one model cent is an abstract currency unit"),
    "prices_cents": ((170, 340, 520), "raw/part/final opening quotes: cumulative labour cost 100/200/300 plus "
                                     "markups, labour share of final value about 0.58 (labour share unsourced)"),
    "public_wage_share_of_government_consumption": (0.5, "split of government final consumption between public "
                                                          "wages and purchased goods; not yet sourced"),
    "household_share_of_broad_money": (0.6, "share of opening deposits held by households versus firms; "
                                            "not yet sourced"),
    "liquid_wealth_gini_equals_net_wealth_gini": (True, "the sourced 0.73 is a net-wealth Gini; it is applied "
                                                        "to opening deposits as an approximation"),
    "capacity_headroom": (1.25, "opening capacity relative to genesis-planned output"),
    "capital_depreciation_per_quarter": (0.02, "capital-goods depreciation; not yet sourced"),
    "loan_rate_bps_per_quarter": (110, "about 4.5% a year; NFC lending rate not yet sourced"),
    "wage_tax_wedge": ("income tax 25%/40% (household wages above 1000 cents) plus 10% social contribution, "
                       "about 42% for a two-earner household", "engine taxes wages only; VAT, corporate and "
                       "property tax bases are not modelled, so revenue/GDP cannot reach the euro-area level"),
    "dividend_share": (0.5, "share of firm operating surplus paid to owner households; not yet sourced"),
    "treasury_cash_management": ("bond proceeds are held at the central bank and a fixed amount is moved to the "
                                 "Treasury's commercial account each quarter", "deficit financing mechanism"),
    "mpc_income_bps": ((7000, 9800), "heterogeneous propensity to consume out of current income"),
    "mpc_wealth_bps": ((50, 400), "heterogeneous propensity to consume out of liquid wealth per quarter"),
}


def quarterly_rate_bps(annual: float) -> int:
    """Per-quarter rate equivalent to an annual rate by compounding, in bps."""
    return round(((1 + annual) ** (1 / PERIODS_PER_YEAR) - 1) * 10000)


def lognormal_sigma_for_gini(gini: float) -> float:
    """Lognormal shape whose Gini coefficient equals ``gini`` (G = 2*Phi(sigma/sqrt2) - 1)."""
    if not 0 < gini < 1:
        raise ValueError("Gini must be in (0, 1)")
    from statistics import NormalDist
    return math.sqrt(2) * NormalDist().inv_cdf((gini + 1) / 2)


def wealth_vector(seed: int, households: int, total: int, gini: float) -> list[int]:
    """Deterministic lognormal opening wealth summing exactly to ``total`` cents."""
    rng = np.random.default_rng(np.random.SeedSequence([seed, 4021]))
    raw = rng.lognormal(0.0, lognormal_sigma_for_gini(gini), households)
    cents = np.floor(raw / raw.sum() * total).astype(np.int64)
    remainder = total - int(cents.sum())
    order = np.argsort(-(raw / raw.sum() * total - cents), kind="stable")
    cents[order[:remainder]] += 1
    return [int(x) for x in cents]


def plan(households: int, targets: dict | None = None) -> dict:
    """Solve genesis-planned quarterly flows from targets and assumptions."""
    t = load_targets() if targets is None else targets
    labour = households * ASSUMPTIONS["household_size"][0]
    employment = round(labour * (1 - target_value(t, "unemployment_rate")))
    cs, gs, is_ = (target_value(t, k) for k in ("consumption_share_of_absorption",
                                                "government_consumption_share_of_absorption",
                                                "investment_share_of_absorption"))
    q = ASSUMPTIONS["productivity_units_per_worker"][0]
    w = ASSUMPTIONS["wage_cents_per_worker_quarter"][0]
    pr, pp, pf = ASSUMPTIONS["prices_cents"][0]
    pub = ASSUMPTIONS["public_wage_share_of_government_consumption"][0]
    # Per unit of absorption T: x final for households, g final for government,
    # k parts for investment, public workers; total employment equals target.
    x, g, k, public = cs / pf, gs * (1 - pub) / pf, is_ / pp, gs * pub / w
    per_t = (3 * (x + g) + 2 * k) / q + public
    T = employment / per_t
    out = dict(labour_force=labour, employment=employment, absorption_cents=round(T),
               household_final_units=round(x * T), government_final_units=round(g * T),
               investment_part_units=round(k * T), public_workers=round(public * T))
    out["final_output_units"] = out["household_final_units"] + out["government_final_units"]
    out["part_output_units"] = out["final_output_units"] + out["investment_part_units"]
    out["raw_output_units"] = out["part_output_units"]
    out["private_workers"] = employment - out["public_workers"]
    return out


def scenario(*, seed: int = 7, households: int = 1000, firms_per_sector: int = 5, steps: int = 40,
             consumption_rule: bool = True, targets: dict | None = None) -> Scenario:
    t = load_targets() if targets is None else targets
    p = plan(households, t)
    template = Path(str(resources.files("civitas"))).parents[1] / "scenarios" / "integrated_two_bank_cross_credit_v1.json"
    base = Scenario.from_file(template)
    nf = 3 * firms_per_sector
    q = ASSUMPTIONS["productivity_units_per_worker"][0]
    w = ASSUMPTIONS["wage_cents_per_worker_quarter"][0]
    prices = ASSUMPTIONS["prices_cents"][0]
    head = ASSUMPTIONS["capacity_headroom"][0]
    outputs = (p["raw_output_units"], p["part_output_units"], p["final_output_units"])
    per_firm = [math.ceil(head * o / firms_per_sector) for o in outputs]
    cpu = 2
    capital_units = math.ceil(max(per_firm) / cpu)
    annual = PERIODS_PER_YEAR * p["absorption_cents"]
    broad = round(target_value(t, "broad_money_to_annual_output") * annual)
    hh_share = ASSUMPTIONS["household_share_of_broad_money"][0]
    wealth = wealth_vector(seed, households, round(hh_share * broad), target_value(t, "household_wealth_gini"))
    firm_cash = round((1 - hh_share) * broad / nf)
    debt = round(target_value(t, "government_debt_to_annual_output") * annual)

    sectors = [replace(sec, price_cents=prices[i], wage_cents=w, productivity=q,
                       demand_probability=(0.0, 0.0, 1.0)[i], resource_per_unit=1)
               for i, sec in enumerate(base.sectors)]
    network = {"schema_version": 1, "recipes": [
        {"output": "raw", "capacity_units": per_firm[0], "inputs": []},
        {"output": "part", "capacity_units": per_firm[1], "inputs": [{"commodity": "raw", "numerator": 1, "denominator": 1}]},
        {"output": "final", "capacity_units": per_firm[2], "inputs": [{"commodity": "part", "numerator": 1, "denominator": 1}]}]}
    g_units, i_pub = p["government_final_units"], max(1, round(0.17 * p["investment_part_units"]))
    orders, payroll = [], []
    for step in range(steps):
        orders.append(dict(step=step, sector=2, units=g_units, budget_cents=g_units * prices[2] * 2, purpose="consumption"))
        orders.append(dict(step=step, sector=1, units=i_pub, budget_cents=i_pub * prices[1] * 2, purpose="investment"))
        payroll.append(dict(step=step, max_workers=p["public_workers"], wage_cents=w, budget_cents=p["public_workers"] * w))
    tax = dict(step=0, brackets=[dict(lower_cents=0, rate_bps=2500), dict(lower_cents=w, rate_bps=4000)],
               social_contribution_bps=1000, benefit_per_worker_cents=w * 4 // 10,
               benefit_budget_cents=p["labour_force"] * w)
    planned_spending = (g_units * prices[2] + i_pub * prices[1] + p["public_workers"] * w
                        + (p["labour_force"] - p["employment"]) * w * 4 // 10)
    # Bond proceeds settle at the central bank during period 0, and a sweep settles
    # after that period's purchases, so each sweep funds the following quarter.
    sweeps = [dict(step=k, kind="treasury_sweep_out", cents=planned_spending) for k in range(1, steps)]
    # Sovereign term bond: CIVITAS coupons are one payment at maturity, so the
    # term coupon is the per-quarter yield times the term (assumption: 3.75% a
    # year, between the 2.75% policy rate and the 4.2% ten-year yield).
    auction_face, maturity = debt, steps + 40
    coupon = quarterly_rate_bps(0.0375) * maturity
    market = dict(max_face_minor=auction_face, min_price_bps=8000, max_price_bps=12000,
                  requests=[dict(kind="omo_auction", step=0, currency="CIV", face=auction_face, maturity=maturity,
                                 max_coupon_bps=coupon,
                                 bids=[dict(bank_index=b, face=auction_face // 2 + (auction_face % 2 if b == 0 else 0),
                                            coupon_bps=coupon) for b in range(2)])])
    behaviour = dict(schema_version=1, initial_household_wealth_cents=wealth,
                     opening_inventory_units=[math.ceil(o / firms_per_sector / 2) for o in outputs],
                     planning_baseline_units=[0, p["investment_part_units"], p["final_output_units"]])
    if consumption_rule:
        behaviour["consumption"] = dict(mpc_income_bps=list(ASSUMPTIONS["mpc_income_bps"][0]),
                                        mpc_wealth_bps=list(ASSUMPTIONS["mpc_wealth_bps"][0]),
                                        sector_weights_bps=[0, 0, 10000], max_units_per_sector=50)
    # Rule parameters follow the M4/M6 qualification scenarios, rescaled to this unit system.
    qp = dict(markup_bps=[3000] * nf, stickiness_bps=[5000] * nf,
              inventory_target_units=[max(1, per_firm[f // firms_per_sector] // 4) for f in range(nf)],
              shortage_gain_bps=2500, inventory_gain_bps=1000, cost_pass_bps=3000, competition_bps=1000,
              max_change_bps=2000, cap_cents=prices[2] * 20)
    wp = dict(floor_cents=w // 2, cap_cents=w * 4, reservation_cents=w // 2, reservation_skill_bps=1000,
              vacancy_gain_bps=2000, unemployment_gain_bps=1000, indexation_bps=5000, max_change_bps=2000,
              downward_rigidity_bps=5000)
    bc = dict(schema_version=1, expectation_gain_bps=[5000 if f % 2 == 0 else 8000 for f in range(nf)],
              inventory_buffer_bps=[10000] * nf,
              max_new_workers=[max(20, math.ceil(per_firm[f // firms_per_sector] / q)) for f in range(nf)],
              investment_lag_periods=2, forecast_cap_units=max(per_firm) * 4)
    return replace(base, name="euro_area_genesis_v1", seed=seed, steps=steps, population=p["labour_force"],
                   household_size=ASSUMPTIONS["household_size"][0], firms_per_sector=firms_per_sector,
                   labor_participation=1, sectors=sectors, production_network=network,
                   initial_household_cash_cents=0, initial_firm_cash_cents=firm_cash,
                   initial_capital_units_per_firm=capital_units, capital_output_per_unit=cpu,
                   capital_depreciation_rate=ASSUMPTIONS["capital_depreciation_per_quarter"][0],
                   initial_resource=10**15, resource_capacity=10**15, regeneration_rate=0,
                   credit_interest_bps=ASSUMPTIONS["loan_rate_bps_per_quarter"][0], credit_term_periods=8,
                   central_bank_enabled=True,
                   central_bank_rate_bps=quarterly_rate_bps(target_value(t, "policy_rate_deposit_facility")),
                   central_bank_operations=sweeps, open_market_policy=market, dividend_share=ASSUMPTIONS["dividend_share"][0],
                   public_budget=dict(schema_version=1, orders=orders, payroll=payroll),
                   tax_policy=dict(schema_version=1, schedule=[tax]), redistribution_share=0,
                   fiscal_monetary_regime=dict(schema_version=1, mode="independent_market_finance",
                                               primary_financing="market_only", facilities_permitted=False),
                   quote_policy=qp, wage_policy=wp,
                   price_indices=dict(consumer_basket_units=[0, 0, 1], producer_basket_units=[1, 1, 1]),
                   expectation_policy=dict(mode="adaptive", initial_bps=0, gain_bps=5000, cap_bps=3000,
                                           substitution_pairs=[], cost_expectation_bps=1000),
                   business_cycle_policy=bc, capital_investment_budget_share=0.3,
                   investment_policy=dict(min_sales_bps=0, max_credit_rate_bps=10000, require_operating_surplus=False),
                   macro_behaviour_policy=behaviour)
