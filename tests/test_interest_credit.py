from dataclasses import replace
from copy import deepcopy
import pytest
from civitas.model import Scenario
from civitas.engine import Simulation
from civitas.finance import originate,CreditFlows
from civitas.persistence import checkpoint_save,checkpoint_load
from civitas.firm_claims_audit import audit_claims_period,capture_contracts,ClaimsAuditError
from civitas.balance_sheet import capture_book_snapshot

def world(**kwargs):
    c=Scenario(name="interest",population=12,household_size=1,initial_household_cash_cents=1000,
        initial_firm_cash_cents=1000,labor_participation=0,capital_enabled=True,
        initial_capital_units_per_firm=0,capital_investment_budget_share=0,
        cost_basis_accounting_enabled=True,credit_enabled=True,credit_interest_bps=1000,
        creditor_priority_rule="seniority_pro_rata_v1",firm_identity_mode="legal_entity_v1",
        firm_lifecycle_enabled=True,credit_term_periods=3,credit_repayment_fraction=0,
        credit_firm_cash_reserve_cents=0,dividend_share=0,transaction_trace=True)
    return Simulation(replace(c,**kwargs))

def fund(s,amount):
    h=s.state
    h.transfer("household",0,"savings",0,amount,"savings_deposit")
    caps=h.household_savings.copy()
    originate(h,0,amount,caps,CreditFlows.empty(h),rate_bps=s.scenario.credit_interest_bps,term_periods=s.scenario.credit_term_periods)

def test_interest_carry_maturity_and_restart(tmp_path):
    s=world(credit_interest_bps=1500);fund(s,7)
    assert s.step().metrics["interest_accrued_cents"]==0
    p=s.step();assert p.metrics["interest_accrued_cents"]==1
    assert s.state.loans[0].interest_remainder==500
    assert p.metrics["delinquent_principal_cents"]==2
    path=tmp_path/"interest.npz";checkpoint_save(path,s.scenario,s.state,s.rng.bit_generator.state)
    cfg,state,rng=checkpoint_load(path);other=Simulation(cfg,state=state,rng_state=rng)
    assert s.step().metrics==other.step().metrics
    p=s.step();q=other.step()
    assert p.metrics==q.metrics
    assert p.metrics["interest_paid_cents"]==3
    assert p.metrics["loan_repayment_cents"]==7
    assert p.metrics["interest_remainder_discarded_10000th_cents"]==1500
    assert not s.state.loans

def test_interest_priority_early_repayment():
    s=world(credit_repayment_fraction=1);fund(s,101)
    p=s.step()
    assert p.metrics["loan_repayment_cents"]==101
    assert p.metrics["interest_paid_cents"]==0
    assert s.state.next_loan_id==1

def test_liquidation_interest_and_principal_separate():
    s=world(initial_firm_cash_cents=0,credit_term_periods=10);fund(s,100)
    s.step()
    s.state.transfer("firm",0,"household",1,95,"opening_stress")
    p=s.step()
    assert p.metrics["interest_accrued_cents"]==10
    assert p.metrics["interest_paid_cents"]==5
    assert p.metrics["interest_defaulted_cents"]==5
    assert p.metrics["liquidation_default_cents"]==100
    assert p.metrics["firm_interest_liabilities_cents"]==0

def test_tampered_contract_event_rejected():
    s=world();fund(s,100);s.step()
    b=capture_book_snapshot(s.state,s.scenario);contracts=capture_contracts(s.state)
    p=s.step();bad=deepcopy(p)
    bad.financial_transactions[0]["cents"]+=1
    with pytest.raises(ClaimsAuditError):audit_claims_period(b,contracts,s.state,bad,s.scenario)

@pytest.mark.parametrize("rate",[-1,10001,True,0.1])
def test_invalid_rates(rate):
    with pytest.raises(ValueError):world(credit_interest_bps=rate)
