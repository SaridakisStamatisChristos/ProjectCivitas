from dataclasses import replace
import numpy as np
import pytest
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.dividend_policy import debt_protected_treasury_dividend
from civitas.persistence import checkpoint_save, checkpoint_load
from civitas.ledger_audit import capture_opening,audit_period

POLICY=dict(version=2,reserve_periods_bps=30000,surplus_payout_bps=10000)
CASH=dict(version=2,income_bps=10000,wealth_bps=10000)

def config(**kw):
    c=Scenario(name="payroll",population=100,household_size=2,initial_firm_cash_cents=100,
        initial_household_cash_cents=100000,transaction_trace=True,
        treasury_distribution=POLICY,budget_demand=CASH,credit_enabled=True,
        household_savings_rate=.1,savings_emergency_food_enabled=False,
        credit_lender_savings_share=.25,credit_max_principal_per_firm_cents=6000000,
        credit_term_periods=12,credit_repayment_fraction=.25,credit_firm_cash_reserve_cents=100000)
    return replace(c,**kw)

@pytest.mark.parametrize("cash,debt,expected",[(500,0,260),(500,100,160),(500,300,0),(500,800,0)])
def test_debt_protected_payout(cash,debt,expected):
    assert debt_protected_treasury_dividend(cash_cents=cash,principal_cents=debt,
        contributed_cash_cents=100,operating_cost_cents=80,
        reserve_periods_bps=30000,surplus_payout_bps=10000)==expected

@pytest.mark.parametrize("change",[dict(credit_enabled=False),dict(capital_enabled=True),
    dict(credit_interest_bps=100),dict(savings_emergency_food_enabled=True),
    dict(household_savings_rate=0),dict(budget_demand=None),
    dict(resource_extraction_fee_cents_per_unit=1)])
def test_reject_unsupported_modes(change):
    with pytest.raises(ValueError,match="treasury distribution"):
        config(**change).validate()

def test_funded_payroll_journal_and_recovery(tmp_path):
    c=config()
    a=Simulation(c)
    # Explicit fixture transfer from opening household cash, no new money.
    for h in range(len(a.state.household_cash)):
        a.state.transfer("household",h,"savings",h,50000,"savings_deposit")
    opening=capture_opening(a.state)
    q=a.step()
    audit_period(opening,a.state,q)
    assert q.metrics["loan_origination_cents"]>0
    assert q.metrics["household_loan_assets_cents"]==q.metrics["firm_loan_liabilities_cents"]
    for f in range(len(a.state.firm_cash)):
        borrowed=sum(x["cents"] for x in q.transactions if x["reason"]=="loan_origination" and x["destination_id"]==f)
        wages=sum(x["cents"] for x in q.transactions if x["reason"]=="wages" and x["source_id"]==f)
        if borrowed:
            assert borrowed==wages-c.initial_firm_cash_cents
    checkpoint_save(tmp_path/"loan.npz",c,a.state,a.rng.bit_generator.state)
    cfg,s,rng=checkpoint_load(tmp_path/"loan.npz")
    b=Simulation(cfg,state=s,rng_state=rng)
    assert len(s.loans)>0
    for _ in range(14):
        opening=capture_opening(a.state)
        x,y=a.step(),b.step()
        audit_period(opening,a.state,x)
        assert x.metrics==y.metrics and x.transactions==y.transactions
    np.testing.assert_array_equal(a.state.household_loan_assets_cents,b.state.household_loan_assets_cents)

def test_no_funded_savings_no_credit():
    a=Simulation(config(credit_lender_savings_share=0))
    for _ in range(3):
        q=a.step()
        assert q.metrics["loan_origination_cents"]==0
