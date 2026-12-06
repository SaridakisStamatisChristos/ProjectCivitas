from dataclasses import replace
from copy import deepcopy
import pytest
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.persistence import checkpoint_save,checkpoint_load
from civitas.balance_sheet import capture_book_snapshot
from civitas.fiscal_audit import audit_fiscal,FiscalAuditError
from test_banking import bank_world

def config(budget=0,issue=100,rate=1000,term=2):
    return dict(issues=[dict(step=0,cents=issue,term=term,rate_bps=rate)],
        savings_share_bps=10000,transfer_budget_cents=budget,recipient_fraction_bps=2500)
def sim(**kw):
    c=Scenario(name="treasury",population=4,household_size=1,initial_household_cash_cents=1000,
        labor_participation=0,dividend_share=0,transaction_trace=True,fiscal=config(**kw))
    s=Simulation(c)
    s.state.transfer("household",0,"savings",0,100,"opening_savings")
    return s

def test_bond_issue_coupon_maturity_and_default():
    s=sim();p=s.step()
    assert p.metrics["fiscal_bond_issuance_cents"]==100
    assert p.metrics["government_bond_principal_cents"]==100
    assert p.metrics["base_money_cents"]==s.state.initial_total_money
    p=s.step();assert p.metrics["fiscal_coupon_payment_cents"]==10
    p=s.step()
    assert p.metrics["fiscal_coupon_payment_cents"]==10
    assert p.metrics["fiscal_principal_payment_cents"]==80
    assert p.metrics["fiscal_principal_default_cents"]==20
    assert not s.state.fiscal.bonds
    assert p.metrics["money_discrepancy_cents"]==0

def test_budget_bound_and_unfunded_issue():
    s=sim(budget=200,issue=150)
    p=s.step()
    assert p.metrics["fiscal_bond_issuance_cents"]==100
    assert p.metrics["fiscal_unfunded_issuance_cents"]==50
    assert p.metrics["fiscal_transfer_cents"]==100
    assert p.metrics["fiscal_budget_shortfall_cents"]==100
    assert s.state.gov_cash==0
    p=s.step();assert p.metrics["government_coupon_payable_cents"]==10

def test_fiscal_checkpoint_with_bank(tmp_path):
    base=bank_world(deposit_share_bps=1000)
    c=replace(base.scenario,fiscal=config(budget=10))
    s=Simulation(c)
    s.state.transfer("household",0,"savings",0,100,"opening_savings")
    s.step();p=tmp_path/"fiscal.npz";checkpoint_save(p,c,s.state,s.rng.bit_generator.state)
    cfg,st,rng=checkpoint_load(p)
    other=Simulation(cfg,state=st,rng_state=rng)
    assert s.step().metrics==other.step().metrics
    assert capture_book_snapshot(s.state,c).totals()==capture_book_snapshot(other.state,cfg).totals()

def test_fiscal_replay_rejects_tampered_accrual():
    s=sim();s.step();b=capture_book_snapshot(s.state,s.scenario)
    p=s.step();bad=deepcopy(p);bad.fiscal_transactions[0]["cents"]+=1
    with pytest.raises(FiscalAuditError):audit_fiscal(b,s.state,bad,s.scenario)
