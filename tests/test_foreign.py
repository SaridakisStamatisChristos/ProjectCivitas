"""Foreign trade and outside shocks: funded, audited, exogenous, removable."""
from dataclasses import replace

import pytest

from civitas import foreign
from civitas.engine import Simulation
from civitas.euro_area_genesis import scenario
from civitas.persistence import checkpoint_load, checkpoint_save
from civitas.world_genesis import state_fingerprint


def small(closure=True, steps=8, seed=7):
    return scenario(seed=seed, households=60, firms_per_sector=3, steps=steps, closure=closure)


def with_path(c, rows):
    p = c.macro_closure_policy
    return replace(c, macro_closure_policy=dict(p, foreign=dict(p["foreign"], energy_path=rows)))


def test_trade_pays_for_itself_through_the_external_deposit():
    s = Simulation(small())
    before = None
    for _ in range(4):
        m = s.step().metrics
        assert m["import_payments_cents"] > 0 and m["export_sales_cents"] > 0
        if before is not None:
            assert m["foreign_deposit_cents"] == before + m["import_payments_cents"] - m["export_sales_cents"]
        before = m["foreign_deposit_cents"]
        assert not any(m[k] for k in ("money_discrepancy_cents", "goods_discrepancy_units"))


def test_shocks_depend_on_the_seed_only():
    a, b = small(steps=40), small(steps=40, seed=8)
    path = [foreign.energy_bps(a, t) for t in range(40)]
    assert len(set(path)) > 20 and path == [foreign.energy_bps(a, t) for t in range(40)]
    assert path != [foreign.energy_bps(b, t) for t in range(40)]
    assert len({foreign.demand_bps(a, t) for t in range(40)}) > 20
    assert len({foreign.credit_spread(a, t) for t in range(40)}) > 5


def test_declared_energy_path_replaces_the_random_price_and_raises_the_bill():
    c = small()
    dear = with_path(c, [{"step": 0, "bps": 10000}, {"step": 2, "bps": 20000}])
    assert [foreign.energy_bps(dear, t) for t in range(4)] == [10000, 10000, 20000, 20000]
    out = []
    for scenario_ in (with_path(c, [{"step": 0, "bps": 10000}]), dear):
        s = Simulation(scenario_)
        out.append([s.step().metrics for _ in range(3)][-1])
    assert out[1]["energy_import_cents"] == pytest.approx(2 * out[0]["energy_import_cents"], rel=0.02)
    with pytest.raises(ValueError):
        with_path(c, [{"step": 2, "bps": 1}, {"step": 1, "bps": 1}]).validate()


def test_altered_trade_is_rejected():
    c = small()
    s = Simulation(c)
    s.step()
    opening = s.state.foreign_cash
    p = s.step()
    foreign.audit(c, s.state, p, opening)
    with pytest.raises(AssertionError):
        foreign.audit(c, s.state, p, opening + 1)
    rows = [dict(e, cents=e["cents"] + 1) if e["reason"] == "import_payment" else e for e in p.transactions]
    with pytest.raises(AssertionError):
        foreign.audit(c, s.state, replace(p, transactions=rows), opening)


def test_restart_reproduces_the_same_trade(tmp_path):
    c = small()
    a = Simulation(c)
    for _ in range(3):
        a.step()
    checkpoint_save(tmp_path / "c.npz", c, a.state, a.rng.bit_generator.state)
    cfg, state, rng = checkpoint_load(tmp_path / "c.npz")
    b = Simulation(cfg, state=state, rng_state=rng)
    for _ in range(3):
        a.step(), b.step()
    assert state_fingerprint(a.state) == state_fingerprint(b.state)


def test_trade_can_be_removed():
    c = small(closure={"trade": None})
    m = Simulation(c).step().metrics
    assert c.macro_closure_policy.get("foreign") is None and not m.get("export_sales_cents")


def test_declared_support_reaches_households_and_is_audited():
    c = small()
    aided = replace(c, macro_closure_policy=dict(c.macro_closure_policy, support=[{"step": 2, "cents": 500_000}]))
    a, b = Simulation(c), Simulation(aided)
    paid = []
    for _ in range(3):
        paid = [sum(e["cents"] for e in s.step().transactions if e["reason"] == "transfer") for s in (a, b)]
    assert paid[1] - paid[0] == 500_000
    with pytest.raises(ValueError):
        replace(c, macro_closure_policy=dict(c.macro_closure_policy, support=[{"step": 2}])).validate()

