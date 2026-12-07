from dataclasses import replace
import numpy as np
import pytest

from civitas.engine import Simulation
from civitas.model import Scenario, Sector
from civitas.ledger_audit import capture_opening, audit_period
from civitas.physical_audit import capture_physical_opening, audit_physical_period
from civitas.persistence import checkpoint_save, checkpoint_load


def fixture(feedback=None):
    return Scenario(name="feedback",population=80,household_size=4,seed=11,
        firms_per_sector=1,sectors=(Sector("food",1.,150,75,1.,2),
        Sector("goods",1.,200,100,1.,3)), initial_resource=10000,resource_capacity=10000,
        regeneration_rate=0.,initial_household_cash_cents=10000,initial_firm_cash_cents=100000,
        capital_enabled=True,cost_basis_accounting_enabled=True,initial_capital_units_per_firm=10,
        capital_output_per_unit=1,capital_depreciation_rate=0.,capital_investment_budget_share=.4,
        capital_target_buffer=.4,treasury_distribution=dict(version=3,reserve_periods_bps=30000,surplus_payout_bps=10000),
        budget_demand=dict(version=2,income_bps=10000,wealth_bps=10000),
        household_savings_rate=0.,credit_enabled=False,price_adjustment=0.,
        transaction_trace=True,capital_maintenance=dict(version=1,
            investment_before_extras=True,preserve_contributed_capital=False),
        capital_demand_feedback=feedback)


def prepared(c):
    sim=Simulation(c)
    sim.state.inventory[1]=100
    sim.state.cumulative_output[1]=100
    sim.state.firm_inventory_basis_cents[1]=10000
    return sim


def verify_trace(sim,q):
    # Independent quantity oracle: physical trace, not engine counters.
    household=[0,0]; external=[0,0]; internal=[0,0]
    for event in q.physical_transactions:
        if event["kind"]=="consumer_sale":
            household[event["firm"]]+=event["units"]
        elif event["kind"]=="convert_capital":
            target=external if event["supplier"]!=event["buyer"] else internal
            target[event["supplier"]]+=event["units"]
    assert q.metrics["capital_external_forecast_units"]==external
    assert q.metrics["capital_internal_forecast_units"]==internal
    assert q.metrics["capital_feedback_household_sales_units"]==household
    assert sim.state.last_sales.tolist()==[a+b+c for a,b,c in zip(household,external,internal)]
    return sum(external),sum(internal)


def test_trace_first_period_and_replay(tmp_path):
    a=prepared(fixture("fulfilled_v1"))
    b=prepared(fixture())
    monetary=capture_opening(a.state);physical=capture_physical_opening(a.state)
    q=a.step();old=b.step()
    audit_period(monetary,a.state,q)
    audit_physical_period(physical,a.state,q,a.scenario)
    ex,inside=verify_trace(a,q)
    assert ex+inside>0
    assert {k:v for k,v in q.metrics.items() if k in old.metrics}==old.metrics
    assert q.transactions==old.transactions and q.physical_transactions==old.physical_transactions
    assert a.rng.bit_generator.state==b.rng.bit_generator.state
    assert "capital_demand_feedback" not in b.scenario.to_dict()
    p=tmp_path/"feedback.npz"
    checkpoint_save(p,a.scenario,a.state,a.rng.bit_generator.state)
    cfg,s,rng=checkpoint_load(p)
    assert cfg.capital_demand_feedback=="fulfilled_v1"
    assert np.array_equal(s.last_sales,a.state.last_sales)
    restored=Simulation(cfg,state=s,rng_state=rng)
    for _ in range(5):
        monetary=capture_opening(a.state);physical=capture_physical_opening(a.state)
        q=a.step();other=restored.step()
        audit_period(monetary,a.state,q)
        audit_physical_period(physical,a.state,q,a.scenario)
        verify_trace(a,q)
        assert q.metrics==other.metrics and q.transactions==other.transactions
        assert a.rng.bit_generator.state==restored.rng.bit_generator.state


@pytest.mark.parametrize("changes",[
    dict(capital_demand_feedback=True),
    dict(capital_demand_feedback="unknown"),
    dict(capital_maintenance=None),
    dict(price_adjustment=.02),
    dict(hiring_expectation_rule="stationary"),
])
def test_reject_outside_contract(changes):
    with pytest.raises(ValueError,match="capital demand feedback"):
        replace(fixture("fulfilled_v1"),**changes).validate()
