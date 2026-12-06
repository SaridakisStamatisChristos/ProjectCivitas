from dataclasses import replace
import numpy as np
import pytest
from civitas.budget_demand import extra_budgets
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.persistence import checkpoint_save, checkpoint_load

TREASURY=dict(version=1,reserve_periods_bps=30000,surplus_payout_bps=10000)
def config(income=9000,wealth=1000):
    return dict(version=2,income_bps=income,wealth_bps=wealth)

def test_prior_dividend_not_double_counted_and_base_spending_subtracted():
    assert extra_budgets(opening_cash=[1000],prior_dividends=[400],current_income=[100],
        first_spending=[100],available_cash=[1000],eligible=[[True]],weights=[1],
        income_bps=9000,wealth_bps=1000)==[[410]]

def test_zero_extra_exact_legacy():
    c=Scenario(name="zero",population=100,treasury_distribution=TREASURY,transaction_trace=True)
    a,b=Simulation(c),Simulation(replace(c,budget_demand=config(0,0)))
    for _ in range(8):
        x,y=a.step(),b.step()
        assert {k:y.metrics[k] for k in x.metrics}==x.metrics
        assert x.transactions==y.transactions and x.physical_transactions==y.physical_transactions
        assert y.metrics["discretionary_extra_units"]==0
        assert a.rng.bit_generator.state==b.rng.bit_generator.state

def test_checkpoint_and_first_pass_unchanged(tmp_path):
    c=Scenario(name="extra",population=100,initial_household_cash_cents=100000,
        initial_firm_cash_cents=100000,treasury_distribution=TREASURY,
        budget_demand=config(10000,10000),transaction_trace=True)
    a=Simulation(c); control=Simulation(replace(c,budget_demand=None))
    x=control.step();y=a.step()
    sales=lambda p:[e for e in p.transactions if e["reason"]=="sale"]
    assert sales(y)[:len(sales(x))]==sales(x)
    assert a.rng.bit_generator.state==control.rng.bit_generator.state
    assert y.metrics["discretionary_extra_units"]>0 or y.metrics["discretionary_stock_unmet_units"]>0
    checkpoint_save(tmp_path/"run.npz",c,a.state,a.rng.bit_generator.state)
    cfg,s,rng=checkpoint_load(tmp_path/"run.npz")
    b=Simulation(cfg,state=s,rng_state=rng)
    for _ in range(3):
        x,y=a.step(),b.step()
        assert x.metrics==y.metrics and x.transactions==y.transactions
    np.testing.assert_array_equal(a.state.prior_dividends_cents,b.state.prior_dividends_cents)
    b.state.prior_dividends_cents[0]=-1
    with pytest.raises(ValueError,match="prior dividend"):
        checkpoint_save(tmp_path/"invalid.npz",cfg,b.state,b.rng.bit_generator.state)
