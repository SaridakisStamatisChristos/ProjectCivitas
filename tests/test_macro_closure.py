"""Closure rules: decisions, consistent genesis, audits, exact restart."""
from copy import deepcopy
from collections import Counter
from dataclasses import replace

import numpy as np
import pytest

from civitas import macro_closure as mc
from civitas.engine import Simulation
import civitas.euro_area_genesis as genesis
from civitas.euro_area_genesis import CLOSURE_RULES, closed_parameters, plan, quarterly_rate_bps, scenario
from civitas.persistence import checkpoint_load, checkpoint_save, config_digest
from civitas.reality_gap import load_targets, target_value
from civitas.world_genesis import state_fingerprint

CHECKS = ("money_discrepancy_cents", "goods_discrepancy_units", "loan_discrepancy_cents", "resource_discrepancy_units")


def small(closure=True, **kw):
    return scenario(households=60, firms_per_sector=3, steps=kw.pop("steps", 8), closure=closure, **kw)


def with_rule(c, **rules):
    return replace(c, macro_closure_policy=dict(c.macro_closure_policy, **rules))


def test_disabled_policy_is_absent_and_legacy_genesis_is_unchanged():
    c = scenario(households=20, steps=2)
    assert c.macro_closure_policy is None and "macro_closure_policy" not in c.to_dict()
    assert "treasury_ceiling_minor" not in c.open_market_policy
    assert "opening_firm_cash_cents" not in c.macro_behaviour_policy
    closed = scenario(households=20, steps=2, closure={"payout": None})
    assert "payout" not in closed.macro_closure_policy and "macro_closure_policy" in closed.to_dict()


@pytest.mark.parametrize("bad", [
    {"schema_version": 2}, {"schema_version": 1, "rescue": True},
    {"schema_version": 1, "stock_adjustment_bps": 0},
    {"schema_version": 1, "payout": {"liquidity_quarters_bps": 1}},
    {"schema_version": 1, "disposable_income_budget": 1},
])
def test_invalid_policies_are_rejected(bad):
    with pytest.raises(ValueError):
        replace(small(), macro_closure_policy=bad).validate()


def test_closed_plan_is_an_income_expenditure_equilibrium():
    t = load_targets()
    p = plan(2000, t)
    params, b = closed_parameters(p, t, None)
    T = p["absorption_cents"]
    # Private surplus equals the public deficit plus the interest banks earn on reserves,
    # which the central bank pays and the plan passes on to households.
    saving = b["disposable_income_cents"] - b["consumption_cents"]
    reserve_interest = 4 * T * target_value(t, "bank_reserves_to_annual_output") * quarterly_rate_bps(
        target_value(t, "policy_rate_deposit_facility")) / 10000
    assert saving == pytest.approx(b["planned_deficit_cents"] + reserve_interest, abs=0.005 * T)
    assert b["planned_deficit_cents"] / T == pytest.approx(-target_value(t, "government_balance_share"), abs=1e-3)
    replacement = params["capital_depreciation_per_quarter"] * 1.25 * (
        p["raw_output_units"] + p["part_output_units"] + p["final_output_units"])
    assert replacement == pytest.approx(0.83 * p["investment_part_units"], rel=0.01)


def test_opening_money_is_declared_and_redistributed_not_added_to_firms():
    c = small()
    s = Simulation(c)
    assert s.state.gov_cash == c.macro_closure_policy["opening_treasury_cents"] > 0
    rule = c.macro_closure_policy["opening_credit"]
    loans, transfers = mc.opening_settlement(c, [int(x) for x in s.state.firm_cash])
    # Opening loans are ordinary credit; what firms hold afterwards is their declared working cash.
    assert sum(loans) == 3 * sum(rule["loan_cents_by_sector"])
    assert sum(n for *_, n in transfers) == sum(rule["household_receipts_cents"])
    after = int(s.state.firm_cash.sum()) + sum(loans) - sum(n for *_, n in transfers)
    assert after == pytest.approx(3 * sum(rule["firm_cash_cents_by_sector"]), abs=9)


def test_budget_income_uses_net_pay_and_last_dividends():
    c = small(closure={"household_bonds": None})

    class S:
        behaviour_dividend_memory = [5, 0]
        step = 1
    assert mc.budget_income(c, S, np.array([100, 50]), np.array([40, 10])).tolist() == [65, 40]
    # Holders of discount bonds also count the yield they earn each quarter, before any is paid.
    saver = small()
    base = np.zeros(60, dtype=np.int64)
    S.behaviour_dividend_memory = [0] * 60
    earned = mc.budget_income(saver, S, base, base)
    held = {r["buyer"] for r in saver.open_market_policy["requests"] if r["kind"] == "omo_household_issue"}
    assert held and {h for h in range(60) if earned[h]} == held
    S.behaviour_dividend_memory = [5, 0]
    legacy = scenario(households=60, firms_per_sector=3, steps=2)
    assert mc.budget_income(legacy, S, np.array([100, 50]), np.array([40, 10])).tolist() == [100, 50]


def test_stock_gap_is_closed_gradually():
    c = with_rule(small(), stock_adjustment_bps=2500)
    assert mc.desired_output(c, 100_0000, 200, 100, 10000) == 100  # at rest: produce expected sales
    assert mc.desired_output(c, 100_0000, 200, 60, 10000) == 110
    assert mc.desired_output(c, 100_0000, 200, 140, 10000) == 90
    assert mc.desired_output(scenario(households=20, steps=2), 100_0000, 200, 60, 10000) == 140


def test_user_cost_lowers_desired_capital_when_loans_cost_more():
    c = small()
    ref = c.macro_closure_policy["investment_finance"]["reference_rate_bps"]
    at = [mc.capital_target(c, 1000, r) for r in (ref - 50, ref, ref + 50, ref + 200)]
    assert at == sorted(at, reverse=True) and at[0] > at[1] > at[2] > at[3] > 0


def test_loans_follow_debt_share_but_never_exceed_headroom():
    c = with_rule(small(), investment_finance=dict(debt_share_bps=5000, user_cost_elasticity_bps=0, reference_rate_bps=110, depreciation_bps=150))
    assert mc.loan_amount(c, 1000, 0, 10**6) == 500
    assert mc.loan_amount(c, 1000, 700, 10**6) == 700
    assert mc.loan_amount(c, 1000, 0, 120) == 120


def test_public_employees_do_not_press_on_wages():
    c = with_rule(small(), wage_slack={"normal_unemployment_bps": 650})
    prior = dict(workforce=1000, employed=800, public_employed=135)
    assert mc.slack(c, prior) == 0
    assert mc.slack(scenario(households=20, steps=2), prior) == 200


def test_payout_keeps_liquidity_and_equity():
    c = with_rule(small(), payout={"liquidity_quarters_bps": 20000, "excess_payout_bps": 1250, "min_equity_bps": 0})
    args = dict(proposed=10, cash=1000, costs=100, inventory_basis=0, capital_basis=0, principal=0, interest=0)
    paid, liquidity = mc.payout(c, **args)
    assert liquidity == 200 and paid == 100
    assert mc.payout(c, **{**args, "cash": 150})[0] == 0
    assert mc.payout(c, **{**args, "costs": 0})[0] == 0  # a firm that has produced nothing pays nothing
    assert mc.payout(c, **{**args, "principal": 990, "proposed": 500})[0] <= 10


def test_unmet_demand_reaches_the_whole_sector_exactly():
    rows = [dict(source="household", buyer=None, sector=2, requested=7, made=0, units=7, sellers=[6, 7, 8], near=[])]
    assert mc.unmet_by_firm(rows) == Counter({6: 3, 7: 2, 8: 2})
    rows.append(dict(source="input", buyer=7, sector=1, requested=2, made=0, units=2, sellers=[3, 4], near=[4]))
    # Only quotes a buyer would have considered rise; every seller may plan for the order.
    assert mc.price_pressure(rows, [dict(firm=6)]) == Counter({6: 1, 4: 2})
    assert mc.unmet_by_firm(None, [dict(firm=6), dict(firm=6)]) == Counter({6: 2})


def test_full_run_audits_and_restarts_exactly(tmp_path):
    c = small(steps=10)
    s, other, bought = Simulation(c), None, []
    for t in range(10):
        p = s.step()
        assert not any(p.metrics[k] for k in CHECKS)
        bought.append(sum(r["delivered"] for r in p.metrics["public_budget_orders"]))
        if other is not None:
            q = other.step()
            assert q.metrics == p.metrics and state_fingerprint(other.state) == state_fingerprint(s.state)
        if t == 4:
            checkpoint_save(tmp_path / "c.npz", c, s.state, s.rng.bit_generator.state)
            cfg, state, rng = checkpoint_load(tmp_path / "c.npz")
            assert config_digest(cfg) == config_digest(c) and state.behaviour_dividend_memory == s.state.behaviour_dividend_memory
            other = Simulation(cfg, state=state, rng_state=rng)
    assert min(bought) > 0


def test_treasury_issues_only_what_it_needs():
    c = small(steps=8)
    s = Simulation(c)
    targets = {r["step"]: r["target_cents"] for r in c.central_bank_operations if r["kind"] == "treasury_sweep_out"}
    ceiling = c.open_market_policy["treasury_ceiling_minor"]
    for t in range(8):
        m = s.step().metrics
        for r in m["central_bank_operations"]:
            if r["kind"] == "treasury_sweep_out":
                assert r["cents"] == max(0, min(targets[t] - r["deposit_before"], r["wallet_before"]))
        issued = sum(r["cash"] for r in m["central_bank_operations"] if r["kind"] == "omo_issue" and r["status"] == "settled")
        wallet = m["macro_accounts"]["closing"]["central_bank"]["treasury_deposits_minor"]
        assert t == 0 or not issued or wallet <= ceiling


def test_audit_rejects_tampered_decisions():
    c = small(steps=6)
    s = Simulation(c)
    for _ in range(3):
        opening = [int(x) for x in s.state.firm_cash]
        banks = deepcopy(s.state.deposit_bridge.bank_books())
        p = s.step()
    mc.audit(c, s.state, p, opening, p.metrics["business_cycle_plans"], banks)
    p.metrics["payout_decisions"][0]["paid"] += 1
    with pytest.raises(AssertionError, match="payout"):
        mc.audit(c, s.state, p, opening, p.metrics["business_cycle_plans"], banks)
    p.metrics["payout_decisions"][0]["paid"] -= 1
    p.metrics["unfilled_orders"].append(dict(source="household", buyer=None, sector=0, requested=3, made=0, units=3, sellers=[0], near=[]))
    with pytest.raises(AssertionError, match="household"):
        mc.audit(c, s.state, p, opening, p.metrics["business_cycle_plans"], banks)


def test_restored_history_with_altered_treasury_transfer_is_rejected():
    from civitas.central_bank_period import audit_history
    c = small(steps=8)
    s = Simulation(c)
    while not any(e["kind"] == "treasury_sweep_out" for e in s.state.deposit_bridge.event_slice(0)):
        s.step()
    audit_history(s.state, c)
    rows = [dict(r, target_cents=r["target_cents"] - 1) for r in c.central_bank_operations]
    with pytest.raises(AssertionError):
        audit_history(s.state, replace(c, central_bank_operations=rows))


def test_opening_loans_have_mixed_ages_and_carry_the_sourced_debt():
    c = small()
    o = c.macro_closure_policy["opening_credit"]
    rows = mc.opening_tranches(c, 1_000_003)
    assert sum(n for _, n in rows) == 1_000_003 and [t for t, _ in rows] == [r["term"] for r in o["tranches"]]
    # On trend, new lending equal to the solved share of investment keeps the debt ratio constant.
    rate = 0.0075
    lent = 1 / genesis.loan_ages(80, rate)[1]
    repaid = sum(r["weight"] / r["term"] for r in o["tranches"]) / sum(r["weight"] for r in o["tranches"])
    assert lent - repaid == pytest.approx(rate, abs=0.001)
    s = Simulation(c)
    s.step()
    assert {x.term_periods for x in s.state.loans} >= {t for t, _ in rows}


def test_planned_thrift_is_the_thrift_households_actually_have():
    from civitas.macro_behaviour import propensities
    c = scenario(households=400, steps=2, closure=True)
    lo, hi = c.macro_behaviour_policy["consumption"]["mpc_income_bps"]
    mpc, _ = propensities(c, 400)
    assert hi == 10000 and abs(mpc.mean() - (lo + hi) / 2) < 100
    assert c.macro_behaviour_policy["consumption"]["mpc_income_bps"][0] > 6200


def test_scarce_inputs_are_shared_in_proportion_whatever_the_firm_number():
    from civitas.production_network import ProductionNetwork
    c = small()
    s = Simulation(c)
    network = ProductionNetwork.from_scenario(c)
    s.state.inventory[0:3] = [10, 20, 30]
    production = np.array([0, 0, 0, 40, 40, 40, 0, 0, 0])
    assert mc.input_shares(c, s.state, network, production)[3:6] == [20, 20, 20]
    s.state.inventory[0:3] = 100
    assert mc.input_shares(c, s.state, network, production)[3:6] == [40, 40, 40]


def test_buyers_do_not_all_choose_the_single_cheapest_seller():
    c = small()
    s = Simulation(c)
    s.state.prices[6:9] = [52000, 52100, 80000]
    assert mc.competitive(c, s.state, [6, 7, 8]) == [6, 7]


def test_low_stock_raises_a_quote_as_excess_stock_lowers_it():
    c = small()
    assert mc.quote_policy(c, 1)["low_stock_raises_price"] is True
    off = with_rule(c)
    off = replace(off, macro_closure_policy={k: v for k, v in off.macro_closure_policy.items() if k != "low_stock_raises_price"})
    assert "low_stock_raises_price" not in mc.quote_policy(off, 1)


def test_new_firm_quotes_the_going_market_price():
    s = Simulation(small()).state
    s.prices[6:9] = [90000, 100000, 1]
    assert mc.entry_price(small(), s.prices, 8) == 90000


def test_opening_balance_sheet_has_the_sourced_proportions():
    c = small(steps=6)
    s, t = Simulation(c), load_targets()
    s.step()
    annual = 4 * plan(60, t, 100)["absorption_cents"]
    assert int(s.state.firm_loan_liabilities_cents.sum()) / annual == pytest.approx(
        target_value(t, "nfc_debt_to_annual_output"), rel=0.15)


def test_dividends_stop_at_the_minimum_equity_share():
    rule = {"liquidity_quarters_bps": 0, "excess_payout_bps": 10000, "min_equity_bps": 2500}
    c = with_rule(small(), payout=rule)
    args = dict(proposed=0, cash=1000, costs=1, inventory_basis=0, capital_basis=0, interest=0)
    paid, _ = mc.payout(c, principal=600, **args)
    assert paid == 200 and (1000 - paid - 600) / (1000 - paid) == 0.25
    assert mc.payout(c, principal=800, **args)[0] == 0


def test_new_firms_enter_only_where_capacity_is_short():
    c = small()
    row = dict(capacity=100, unmet=0)
    history = lambda sales: [{str(f): dict(row, sales=sales) for f in (3, 4)}]
    assert not mc.entry_room(c, history(80), 5)
    assert mc.entry_room(c, history(95), 5)
    assert mc.entry_room(c, history(80), 0)  # nobody left in that sector
    assert mc.entry_room(scenario(households=20, steps=2), history(10), 5)


@pytest.mark.parametrize("rule", sorted(CLOSURE_RULES))
def test_every_rule_can_be_removed_alone(rule):
    s = Simulation(scenario(households=60, firms_per_sector=3, steps=3, closure={rule: None}))
    for _ in range(3):
        m = s.step().metrics
        assert not any(m[k] for k in CHECKS)


def test_a_basket_is_one_payment_for_several_units():
    s = Simulation(small())
    p = s.step()
    sales = [e for e in p.physical_transactions if e["kind"] == "consumer_sale"]
    assert max(e["units"] for e in sales) == 8
    assert len(sales) == sum(t["reason"] == "sale" for t in p.transactions)
    old = Simulation(scenario(households=60, firms_per_sector=3, steps=2)).step()
    assert {e["units"] for e in old.physical_transactions if e["kind"] == "consumer_sale"} == {1}


def test_smaller_goods_leave_the_opening_economy_the_same_size():
    t = load_targets()
    coarse, fine = plan(400, t), plan(400, t, 100)
    assert fine["household_final_units"] == pytest.approx(8 * coarse["household_final_units"], rel=0.01)
    assert fine["absorption_cents"] == pytest.approx(100 * coarse["absorption_cents"], rel=0.001)
    assert fine["private_workers"] == pytest.approx(coarse["private_workers"], abs=2)


def test_firms_read_the_survey_relative_to_what_their_forecast_already_holds():
    c = small(steps=40, closure={"trade": None})
    path = [mc.outlook(c, t, 8) for t in range(40)]
    assert path[0] == 10000 and len(set(path)) > 10  # nothing new in the first quarter
    mood = [mc.sentiment_factor(c, t, "consumption") for t in range(40)]
    rises = [(a, b) for a, b in zip(zip(mood, mood[1:]), zip(path, path[1:])) if abs(a[1] - a[0]) > 20]
    assert all((m[1] - m[0]) * (q[1] - q[0]) > 0 for m, q in rises)
    # A sector selling only to consumers ignores investors; parts firms follow both.
    assert mc.outlook(c, 20, 8) != mc.outlook(c, 20, 3)
    quiet = small(steps=4, closure={"confidence": None})
    assert "survey" not in quiet.macro_closure_policy and mc.outlook(quiet, 3, 8) == 10000


def test_scheduled_shocks_do_not_depend_on_the_economy():
    a, b = small(steps=10), small(steps=10, closure={"payout": None})
    assert [mc.sentiment_factor(a, t, "investment") for t in range(10)] == [
        mc.sentiment_factor(b, t, "investment") for t in range(10)]


def test_sparse_history_audits_change_nothing_and_still_catch_tampering():
    every, sparse = Simulation(small()), Simulation(small(), history_audit_every=25)
    for _ in range(6):
        assert every.step().metrics == sparse.step().metrics
    sparse.verify_history()
    bridge = sparse.state.deposit_bridge
    row = bridge.policy_history[2]["decision"]
    row["rate_bps"] += 40
    with pytest.raises(Exception):
        sparse.verify_history()
    with pytest.raises(ValueError):
        Simulation(small(), history_audit_every=0)
