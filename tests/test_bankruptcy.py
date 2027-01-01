"""Companies fail for declared reasons, every cent is traced, and survivors take over."""
from dataclasses import replace

import pytest

from civitas import macro_closure as mc
from civitas.engine import Simulation
from civitas.euro_area_genesis import scenario


def risky(hazard, steps=8, **closure):
    return scenario(seed=7, households=60, firms_per_sector=4, steps=steps,
                    closure=dict({"accidents": {"quarterly_hazard_bps": hazard}}, **closure))


def test_accidents_are_rare_seeded_and_blind_to_the_company():
    c = risky(25, steps=100)
    s = Simulation(c)
    r = s.state.firm_registry.records[0]
    path = [mc.accident(c, t, r) for t in range(4000)]
    assert path == [mc.accident(c, t, r) for t in range(4000)]
    assert 2 <= sum(x > 0 for x in path) <= 25


def test_ruined_company_closes_and_its_rivals_take_over():
    c = risky(700)
    s, seen = Simulation(c), False
    for _ in range(8):
        before = list(s.state.firm_active)
        m = s.step().metrics
        ruined = {r["firm"] for r in m["accident_claims"] if r["ruined"]}
        assert all(not s.state.firm_active[f] for f in ruined)
        assert m["uninsured_loss_cents"] == sum(r["paid"] for r in m["accident_claims"])
        seen |= bool(ruined) and all(before[f] for f in ruined)
    assert seen


def test_altered_claim_is_rejected():
    c = risky(3000)
    s = Simulation(c)
    p = s.step()
    assert p.metrics["accident_claims"]
    mc.audit_accidents(c, s.state, p, p.firm_period_ids, None)
    rows = [dict(r, owed=r["owed"] + 1) for r in p.metrics["accident_claims"]]
    with pytest.raises(AssertionError):
        mc.audit_accidents(c, s.state, replace(p, metrics=dict(p.metrics, accident_claims=rows)), p.firm_period_ids, None)


def test_unpaid_interest_winds_a_company_up_after_the_declared_time():
    c = risky(0)
    k = c.macro_closure_policy["arrears_limit_quarters"]
    assert not mc.illiquid(c, [(1_000_000, 100, k * 10_000 - 1)]) and mc.illiquid(c, [(1_000_000, 100, k * 10_000)])
    assert not mc.illiquid(risky(0, arrears_limit_quarters=None), [(1_000_000, 100, 10**9)])


def test_survivors_inherit_expected_sales_in_equal_parts():
    c = risky(0)
    rows = {str(f): dict(legal_id=f, forecast=900) for f in range(4)}
    live = {0: 0, 1: None, 2: 2, 3: 3}
    assert [mc.inherited_sales(c, [rows], live, f) for f in range(4)] == [300, 0, 300, 300]


def test_dearer_seller_attracts_fewer_orders_but_not_none():
    c = risky(0)
    s = Simulation(c).state
    s.prices[1] = int(s.prices[0]) * 12 // 10
    w = mc.stock_weights(c, s, [0, 1])
    assert w[1] / w[0] == pytest.approx(1.2 ** -3, rel=0.01)


def test_rates_move_gradually_and_spending_answers_them():
    from civitas.monetary_rule import audit_decision, decision
    c = risky(0)
    s = Simulation(c)
    for _ in range(5):
        s.step()
    h = s.state.deposit_bridge.policy_history
    for t in range(5):
        assert decision(c, t, h[:t]) == audit_decision(c, t, h[:t]) == h[t]["decision"]
    up = replace(c, central_bank_rule=dict(mode="scheduled", floor_bps=0, cap_bps=400,
                                           schedule=[dict(step=0, rate_bps=c.central_bank_rate_bps + 25)]))
    assert mc.saving_factor(up, Simulation(up).state) == 10000 - 50
