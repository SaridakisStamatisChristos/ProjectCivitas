from dataclasses import replace
from collections import Counter
import pytest
from civitas.engine import Simulation
from civitas.model import Scenario,Sector
from civitas.ledger_audit import capture_opening,audit_period
from civitas.physical_audit import capture_physical_opening,audit_physical_period
from civitas.persistence import checkpoint_save,checkpoint_load
from research.run_e8c_capital_maintenance import ARMS,build,capital_gate,BASELINE

POLICY=dict(version=3,reserve_periods_bps=30000,surplus_payout_bps=10000)
CASH=dict(version=2,income_bps=10000,wealth_bps=10000)

def cfg(early,full):
    return Scenario(name="priority",population=80,household_size=4,seed=11,
        firms_per_sector=1,sectors=(Sector("food",1.,150,75,1.,2),
        Sector("goods",1.,200,100,1.,3)), initial_resource=10000,resource_capacity=10000,
        regeneration_rate=0.,initial_household_cash_cents=10000,initial_firm_cash_cents=100000,
        capital_enabled=True,cost_basis_accounting_enabled=True,initial_capital_units_per_firm=10,
        capital_output_per_unit=1,capital_depreciation_rate=0.,capital_investment_budget_share=.4,
        capital_target_buffer=.4,treasury_distribution=POLICY,budget_demand=CASH,
        household_savings_rate=0.,credit_enabled=False,price_adjustment=0.,
        transaction_trace=True,capital_maintenance=dict(version=1,
            investment_before_extras=early,preserve_contributed_capital=full))

def prepared(c):
    sim=Simulation(c)
    sim.state.inventory[1]=100
    sim.state.cumulative_output[1]=100
    sim.state.firm_inventory_basis_cents[1]=10000
    return sim

@pytest.mark.parametrize("early",[False,True])
@pytest.mark.parametrize("full",[False,True])
def test_priority_and_audit(tmp_path,early,full):
    c=cfg(early,full)
    a=prepared(c)
    monetary=capture_opening(a.state);physical=capture_physical_opening(a.state)
    q=a.step()
    audit_period(monetary,a.state,q)
    audit_physical_period(physical,a.state,q,c)
    assert q.metrics["firm_book_equity_discrepancy_cents"]==0
    events=q.physical_transactions
    conversions=[i for i,x in enumerate(events) if x["kind"]=="convert_capital"]
    sales=[i for i,x in enumerate(events) if x["kind"]=="consumer_sale"]
    if early:
        assert conversions and min(sales)<min(conversions)<max(sales)
    elif conversions:
        assert max(sales)<min(conversions)
    checkpoint_save(tmp_path/"capital.npz",c,a.state,a.rng.bit_generator.state)
    restored,s,rng=checkpoint_load(tmp_path/"capital.npz")
    assert restored.to_dict()==c.to_dict()
    b=Simulation(restored,state=s,rng_state=rng)
    for _ in range(3):
        m=capture_opening(a.state);p=capture_physical_opening(a.state)
        x,y=a.step(),b.step()
        audit_period(m,a.state,x)
        audit_physical_period(p,a.state,x,c)
        assert x.metrics==y.metrics and x.transactions==y.transactions

def test_explicit_default_preserves_v3():
    c=cfg(False,True)
    a,b=prepared(c),prepared(replace(c,capital_maintenance=None))
    for _ in range(5):
        x,y=a.step(),b.step()
        assert x.metrics==y.metrics and x.transactions==y.transactions
    assert a.rng.bit_generator.state==b.rng.bit_generator.state

@pytest.mark.parametrize("change",[dict(credit_enabled=True),dict(household_savings_rate=.1,savings_emergency_food_enabled=False),
    dict(capital_maintenance={"version":1,"investment_before_extras":1,"preserve_contributed_capital":True}),
    dict(capital_maintenance={"version":True,"investment_before_extras":True,"preserve_contributed_capital":True})])
def test_restricted_contract(change):
    with pytest.raises(ValueError,match="capital maintenance"):
        replace(cfg(True,True),**change).validate()

def test_factorial_pairing():
    assert len(ARMS)==8
    sims=[build(42,k) for k in ARMS]
    assert len({h for _,h in sims})==1
    assert all(s.state.initial_capital_total==15000 for s,_ in sims)
    assert all(s.state.initial_total_money==49500000 for s,_ in sims)

def test_capital_gate():
    assert capital_gate(final_capital=99,opening_late=100,min_firm_capital=1)
    assert not capital_gate(final_capital=98,opening_late=100,min_firm_capital=1)
    assert not capital_gate(final_capital=100,opening_late=100,min_firm_capital=0)
    with pytest.raises(ValueError):
        capital_gate(final_capital=-1,opening_late=100,min_firm_capital=1)
