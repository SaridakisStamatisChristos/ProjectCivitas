from dataclasses import replace
import pytest
from civitas.engine import Simulation
from civitas.market_rules import consumption_budget
from civitas.model import Scenario
from civitas.world_genesis import state_fingerprint

def test_budget_analytical_limits():
    assert consumption_budget(100,50,essential=False,emergency_access=True,reserve_cents=60)==40
    assert consumption_budget(100,50,essential=True,emergency_access=True,reserve_cents=200)==150
    assert consumption_budget(100,50,essential=True,emergency_access=False,reserve_cents=200)==100
    assert consumption_budget(100,50,essential=False,emergency_access=False,reserve_cents=200)==0
    assert consumption_budget(100,50,essential=False,emergency_access=False,reserve_cents=0)==100
    with pytest.raises(ValueError): consumption_budget(-1,0,essential=False,emergency_access=False,reserve_cents=0)

def test_zero_reserve_legacy_negative_control():
    c=Scenario(name="reserve",population=80,steps=6,seed=8)
    a=Simulation(c);b=Simulation(replace(c,discretionary_cash_reserve_cents=0))
    assert a.scenario.to_dict()==b.scenario.to_dict()
    assert [a.step().metrics for _ in range(6)]==[b.step().metrics for _ in range(6)]
    assert state_fingerprint(a.state)==state_fingerprint(b.state)
    assert a.rng.bit_generator.state==b.rng.bit_generator.state

def test_high_reserve_does_not_prevent_essential_purchase():
    c=Scenario(name="reserve",population=80,steps=4,seed=4,transaction_trace=True,
               discretionary_cash_reserve_cents=2**63-1)
    s=Simulation(c)
    rows=[s.step().metrics for _ in range(4)]
    assert sum(r["consumption_by_sector"]["food"] for r in rows)>0
    assert sum(r["consumption_by_sector"]["goods"]+r["consumption_by_sector"]["services"] for r in rows)==0
    assert sum(r["discretionary_reserve_blocked_units"] for r in rows)>0
    assert all(r["money_discrepancy_cents"]==r["goods_discrepancy_units"]==0 for r in rows)

@pytest.mark.parametrize("value",[-1,True,0.5,2**63])
def test_bad_reserve(value):
    with pytest.raises(ValueError):Scenario(name="invalid",discretionary_cash_reserve_cents=value).validate()
