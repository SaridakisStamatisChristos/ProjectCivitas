from dataclasses import replace
import numpy as np
import pytest
from civitas.engine import Simulation
from civitas.model import Scenario,Sector
from civitas.dividend_policy import capital_treasury_dividend
from civitas.persistence import checkpoint_save,checkpoint_load
from civitas.ledger_audit import capture_opening,audit_period
from civitas.physical_audit import capture_physical_opening,audit_physical_period
from research.run_e8b_capital_investment import build

POLICY=dict(version=3,reserve_periods_bps=30000,surplus_payout_bps=10000)
CASH=dict(version=2,income_bps=10000,wealth_bps=10000)

@pytest.mark.parametrize("cash,debt,basis,expected",[(500,0,500,260),(500,100,500,160),
    (500,0,0,0),(500,100,200,0),(500,0,200,100)])
def test_capital_treasury_bounds(cash,debt,basis,expected):
    assert capital_treasury_dividend(cash_cents=cash,principal_cents=debt,
        contributed_cash_cents=100,contributed_capital_cents=500,inventory_basis_cents=0,
        capital_basis_cents=basis,operating_cost_cents=80,
        reserve_periods_bps=30000,surplus_payout_bps=10000)==expected

def cfg(**kw):
    c=Scenario(name="investment",population=80,household_size=4,seed=11,
        firms_per_sector=1,sectors=(Sector("food",1.,150,75,1.,2),
        Sector("goods",.8,200,100,1.,3)), initial_resource=10000,resource_capacity=10000,
        regeneration_rate=0.,initial_household_cash_cents=10000,initial_firm_cash_cents=1000,
        capital_enabled=True,cost_basis_accounting_enabled=True,initial_capital_units_per_firm=10,
        capital_output_per_unit=1,capital_depreciation_rate=.04,capital_investment_budget_share=.01,
        capital_target_buffer=.4,treasury_distribution=POLICY,budget_demand=CASH,
        household_savings_rate=.1,savings_emergency_food_enabled=False,credit_enabled=True,
        credit_lender_savings_share=.25,credit_max_principal_per_firm_cents=6000000,
        credit_term_periods=12,credit_repayment_fraction=.25,credit_firm_cash_reserve_cents=100,
        transaction_trace=True)
    return replace(c,**kw)

@pytest.mark.parametrize("change",[dict(capital_enabled=False),dict(cost_basis_accounting_enabled=False),
    dict(credit_interest_bps=100),dict(budget_demand=None),dict(savings_emergency_food_enabled=True)])
def test_reject_unsupported(change):
    with pytest.raises(ValueError,match="treasury distribution"):
        cfg(**change).validate()

def test_paired_capital_initial():
    arms=[build(42,k) for k in ("fixed_zero","fixed_locked","fixed_investment",
                                "adaptive_zero","adaptive_locked","adaptive_investment")]
    assert len({h for _,h in arms})==1
    assert all(s.state.initial_capital_total==15000 for s,_ in arms)
    assert all(s.state.initial_total_money==49500000 for s,_ in arms)

@pytest.mark.parametrize("credit",[False,True])
def test_checkpoint_and_physical_finance_oracles(tmp_path,credit):
    c=cfg(credit_enabled=credit)
    a=Simulation(c)
    # Documented opening fixture: shift all household cash into savings and
    # supply a real goods inventory, accounted as opening cumulative output.
    for h in range(len(a.state.household_cash)):
        a.state.transfer("household",h,"savings",h,10000,"savings_deposit")
    a.state.inventory[1]=100
    a.state.cumulative_output[1]=100
    a.state.firm_inventory_basis_cents[1]=10000
    opening=capture_opening(a.state);physical=capture_physical_opening(a.state)
    x=a.step()
    audit_period(opening,a.state,x)
    audit_physical_period(physical,a.state,x,c)
    if credit:
        assert x.metrics["loan_origination_cents"]>0
        assert x.metrics["capital_added_units"]>0
        assert x.metrics["loan_origination_cents"]<=x.metrics["capital_interfirm_purchases_cents"]
    else:
        assert x.metrics["loan_origination_cents"]==0
    checkpoint_save(tmp_path/"capital.npz",c,a.state,a.rng.bit_generator.state)
    loaded,s,rng=checkpoint_load(tmp_path/"capital.npz")
    b=Simulation(loaded,state=s,rng_state=rng)
    for _ in range(14):
        opening=capture_opening(a.state);physical=capture_physical_opening(a.state)
        x,y=a.step(),b.step()
        audit_period(opening,a.state,x)
        audit_physical_period(physical,a.state,x,c)
        assert x.metrics==y.metrics and x.transactions==y.transactions
    np.testing.assert_array_equal(a.state.firm_capital_basis_cents,b.state.firm_capital_basis_cents)


def test_incremental_sales_remove_historical_basis():
    c=cfg(credit_enabled=False,household_savings_rate=0,
        initial_capital_units_per_firm=500,capital_investment_budget_share=0,
        initial_firm_cash_cents=1000000,initial_household_cash_cents=1000000)
    sim=Simulation(c)
    opening=capture_physical_opening(sim.state)
    q=sim.step()
    audit_physical_period(opening,sim.state,q,c)
    sales=[event for event in q.physical_transactions if event["kind"]=="consumer_sale"]
    from collections import Counter
    counts=Counter((event["household"],event["firm"]) for event in sales)
    assert any(n>1 for n in counts.values()), "fixture must exercise incremental sale"
    assert sum(event["basis_cents"] for event in sales)>0
    assert q.metrics["firm_book_equity_discrepancy_cents"]==0
    assert all(int(b)==0 for b,n in zip(sim.state.firm_inventory_basis_cents,
        sim.state.inventory) if n==0)
