"""Closure rules: decisions, consistent genesis, audits, exact restart."""
from collections import Counter
from dataclasses import replace

import numpy as np
import pytest

from civitas import macro_closure as mc
from civitas.engine import Simulation
from civitas.euro_area_genesis import closed_parameters, plan, scenario
from civitas.persistence import checkpoint_load, checkpoint_save, config_digest
from civitas.reality_gap import load_targets, target_value
from civitas.world_genesis import state_fingerprint

CHECKS = ("money_discrepancy_cents", "goods_discrepancy_units", "loan_discrepancy_cents", "resource_discrepancy_units")


def small(**kw):
    return scenario(households=60, firms_per_sector=3, steps=kw.pop("steps", 8), closure=True, **kw)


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
    # Private sector surplus equals the public deficit: Y_d - C = G + transfers - taxes.
    saving = b["disposable_income_cents"] - b["consumption_cents"]
    assert saving == pytest.approx(b["planned_deficit_cents"], abs=0.005 * T)
    assert b["planned_deficit_cents"] / T == pytest.approx(-target_value(t, "government_balance_share"), abs=1e-3)
    replacement = params["capital_depreciation_per_quarter"] * 1.25 * (
        p["raw_output_units"] + p["part_output_units"] + p["final_output_units"])
    assert replacement == pytest.approx(0.83 * p["investment_part_units"], rel=0.01)


def test_opening_money_is_declared_and_redistributed_not_added_to_firms():
    c, base = small(), scenario(households=60, firms_per_sector=3, steps=8)
    s = Simulation(c)
    assert s.state.gov_cash == c.macro_closure_policy["opening_treasury_cents"] > 0
    assert int(s.state.firm_cash.sum()) == pytest.approx(9 * base.initial_firm_cash_cents, abs=9)


def test_budget_income_uses_net_pay_and_last_dividends():
    c = small()

    class S:
        behaviour_dividend_memory = [5, 0]
    assert mc.budget_income(c, S, np.array([100, 50]), np.array([40, 10])).tolist() == [65, 40]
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
    c = with_rule(small(), investment_finance=dict(debt_share_bps=5000, user_cost_elasticity_bps=0, reference_rate_bps=110))
    assert mc.loan_amount(c, 1000, 0, 10**6) == 500
    assert mc.loan_amount(c, 1000, 700, 10**6) == 700
    assert mc.loan_amount(c, 1000, 0, 120) == 120


def test_public_employees_do_not_press_on_wages():
    c = with_rule(small(), wage_slack={"normal_unemployment_bps": 650})
    prior = dict(workforce=1000, employed=800, public_employed=135)
    assert mc.slack(c, prior) == 0
    assert mc.slack(scenario(households=20, steps=2), prior) == 200


def test_payout_keeps_liquidity_and_equity():
    c = small()
    args = dict(proposed=10, cash=1000, costs=100, inventory_basis=0, capital_basis=0, principal=0, interest=0)
    paid, liquidity = mc.payout(c, **args)
    assert liquidity == 200 and paid == 100
    assert mc.payout(c, **{**args, "cash": 150})[0] == 0
    assert mc.payout(c, **{**args, "principal": 990, "proposed": 500})[0] <= 10


def test_unmet_demand_reaches_the_whole_sector_exactly():
    rows = [dict(source="household", buyer=None, sector=2, requested=7, made=0, units=7, sellers=[6, 7, 8])]
    assert mc.unmet_by_firm(rows) == Counter({6: 3, 7: 2, 8: 2})
    rows.append(dict(source="input", buyer=7, sector=1, requested=2, made=0, units=2, sellers=[3, 4]))
    assert mc.price_pressure(rows, [dict(firm=6)]) == Counter({6: 1, 3: 1, 4: 1})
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
    target = c.macro_closure_policy["opening_treasury_cents"]
    for t in range(8):
        m = s.step().metrics
        for r in m["central_bank_operations"]:
            if r["kind"] == "treasury_sweep_out":
                assert r["cents"] == max(0, min(target - r["deposit_before"], r["wallet_before"]))
        issued = sum(r["cash"] for r in m["central_bank_operations"] if r["kind"] == "omo_issue" and r["status"] == "settled")
        wallet = m["macro_accounts"]["closing"]["central_bank"]["treasury_deposits_minor"]
        assert t == 0 or not issued or wallet <= target


def test_audit_rejects_tampered_decisions():
    c = small(steps=6)
    s = Simulation(c)
    for _ in range(3):
        opening = [int(x) for x in s.state.firm_cash]
        p = s.step()
    mc.audit(c, s.state, p, opening, p.metrics["business_cycle_plans"])
    p.metrics["payout_decisions"][0]["paid"] += 1
    with pytest.raises(AssertionError, match="payout"):
        mc.audit(c, s.state, p, opening, p.metrics["business_cycle_plans"])
    p.metrics["payout_decisions"][0]["paid"] -= 1
    p.metrics["unfilled_orders"].append(dict(source="household", buyer=None, sector=0, requested=3, made=0, units=3, sellers=[0]))
    with pytest.raises(AssertionError, match="household"):
        mc.audit(c, s.state, p, opening, p.metrics["business_cycle_plans"])


def test_restored_history_with_altered_treasury_transfer_is_rejected():
    from civitas.central_bank_period import audit_history
    c = small(steps=6)
    s = Simulation(c)
    for _ in range(3):
        s.step()
    audit_history(s.state, c)
    rows = [dict(r, target_cents=r["target_cents"] - 1) for r in c.central_bank_operations]
    with pytest.raises(AssertionError):
        audit_history(s.state, replace(c, central_bank_operations=rows))
