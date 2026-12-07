from dataclasses import replace
import numpy as np
import pytest

from civitas.engine import Simulation
from civitas.model import Scenario, Sector
from civitas.ledger_audit import capture_opening, audit_period
from civitas.physical_audit import capture_physical_opening, audit_physical_period
from civitas.persistence import checkpoint_save, checkpoint_load
from civitas.reserve_savings import bounded_deposit


def cfg(withdrawal=True):
    return Scenario(name="reserve",population=80,household_size=4,seed=11,
        firms_per_sector=1,sectors=(Sector("food",1.,150,75,1.,2),
        Sector("goods",1.,200,100,1.,3)), initial_resource=10000,resource_capacity=10000,
        regeneration_rate=0.,initial_household_cash_cents=10000,initial_firm_cash_cents=100000,
        capital_enabled=True,cost_basis_accounting_enabled=True,initial_capital_units_per_firm=10,
        capital_output_per_unit=1,capital_depreciation_rate=0.,capital_investment_budget_share=.4,
        capital_target_buffer=.4,treasury_distribution=dict(version=3,reserve_periods_bps=30000,surplus_payout_bps=10000),
        budget_demand=dict(version=2,income_bps=10000,wealth_bps=10000),
        household_savings_rate=.1,credit_enabled=False,price_adjustment=0.,
        transaction_trace=True,capital_maintenance=dict(version=1,
            investment_before_extras=True,preserve_contributed_capital=False),
        savings_emergency_food_enabled=withdrawal,
        reserve_savings=dict(version=1,target_cents=450,withdrawal=withdrawal))


@pytest.mark.parametrize("args,want",[
    ((100,400,450,0),50),((100,450,450,0),0),((100,451,450,0),0),
    ((100,0,450,1),0),((100,0,None,0),100),((0,0,450,0),0)])
def test_bounded_deposit(args,want):
    assert bounded_deposit(*args)==want


@pytest.mark.parametrize("changes",[
    dict(reserve_savings=dict(version=True,target_cents=450,withdrawal=True)),
    dict(reserve_savings=dict(version=1,target_cents=0,withdrawal=True)),
    dict(reserve_savings=dict(version=1,target_cents=None,withdrawal=True)),
    dict(savings_emergency_food_enabled=False),
    dict(credit_enabled=True),
    dict(capital_demand_feedback="fulfilled_v1"),
    dict(household_savings_rate=0),
])
def test_restricted_contract(changes):
    with pytest.raises(ValueError,match="reserve savings"):
        replace(cfg(),**changes).validate()


@pytest.mark.parametrize("withdrawal",[False,True])
def test_trace_stock_and_restart(tmp_path,withdrawal):
    c=cfg(withdrawal)
    a=Simulation(c)
    # Funded opening stock; move existing cash, do not endow extra money.
    a.state.household_savings[:]=450
    a.state.household_cash[:]-=450
    # Leave households without spendable cash; place remainder with firm.
    a.state.firm_cash[0]+=int(a.state.household_cash.sum())
    a.state.household_cash[:]=0
    # Stock food so eligible cash shortfalls can actually be fulfilled.
    a.state.inventory[0]=100
    a.state.cumulative_output[0]=100
    a.state.firm_inventory_basis_cents[0]=10000
    seen=0
    for _ in range(5):
        old=a.state.household_savings.copy()
        monetary=capture_opening(a.state);physical=capture_physical_opening(a.state)
        q=a.step()
        audit_period(monetary,a.state,q)
        audit_physical_period(physical,a.state,q,c)
        deposits=np.zeros(len(old),dtype=np.int64);draws=deposits.copy()
        for tx in q.transactions:
            if tx["reason"]=="savings_deposit": deposits[tx["source_id"]]+=tx["cents"]
            if tx["reason"]=="savings_withdrawal": draws[tx["source_id"]]+=tx["cents"]
        assert np.array_equal(old+deposits-draws,a.state.household_savings)
        assert np.all(draws<=old) and np.all(a.state.household_savings<=450)
        assert not np.any((draws>0)&(deposits>0))
        assert np.all(a.state.prior_dividends_cents<=a.state.household_cash)
        seen+=int(draws.sum())
    assert (seen>0)==withdrawal
    path=tmp_path/"reserve.npz"
    checkpoint_save(path,c,a.state,a.rng.bit_generator.state)
    cfg2,state,rng=checkpoint_load(path)
    assert cfg2.to_dict()==c.to_dict()
    b=Simulation(cfg2,state=state,rng_state=rng)
    for _ in range(3):
        q,p=a.step(),b.step()
        assert q.metrics==p.metrics and q.transactions==p.transactions
        assert a.rng.bit_generator.state==b.rng.bit_generator.state
