"""Actual State.transfer and LoanContract engine paths; not a full scenario run."""
import pytest
import numpy as np
from civitas.deposit_bridge import EngineDepositBridge
from civitas.finance import CreditFlows, originate, available_credit, service_loans
from civitas.persistence import checkpoint_save
from civitas.balance_sheet import capture_book_snapshot
from civitas.banking import BankConfig
from civitas.monetary_ledger import MonetaryLedger
from test_banking import bank_world


def world(**opts):
    sim=bank_world(deposit_share_bps=0,withdrawal_share_bps=0,**opts)
    s=sim.state
    bridge=EngineDepositBridge.attach(s,sim.scenario)
    return sim,s,bridge


def loan(sim,amount,rate=1000,term=3):
    s=sim.state
    cfg=BankConfig.from_dict(sim.scenario.banking)
    return originate(s,0,amount,np.zeros_like(s.household_savings),CreditFlows.empty(s),
                     rate_bps=rate,term_periods=term,bank_config=cfg)


def test_real_loan_contract_and_spend_repay():
    sim,s,b=world()
    base=s.initial_total_money
    broad=b.money()["broad_minor"]
    reserves=s.bank.reserves
    cash=int(s.firm_cash[0])
    assert b.bank_equity()==200 and reserves==base
    assert loan(sim,300)==300
    assert int(s.firm_cash[0])==cash+300
    assert b.money()=={"base_minor":base,"broad_minor":broad+300}
    s.transfer("firm",0,"household",0,80,"wages")
    s.transfer("household",0,"savings",0,10,"savings_deposit")
    assert b.money()["broad_minor"]==broad+300
    assert b.audit(s)["instruments"]>0
    s.step=1
    flow=CreditFlows.empty(s)
    service_loans(s,repayment_fraction=1,term=3,reserve_cents=0,flows=flow,priority_rule="seniority_pro_rata_v1")
    assert sum(flow.interest_accrued_firm)==30
    assert sum(flow.interest_paid_firm)==30
    assert sum(flow.firm_principal_repaid)==300
    assert not s.loans
    assert b.money()=={"base_minor":base,"broad_minor":broad-30}
    assert b.bank_equity()==230
    assert s.bank.reserves==reserves
    s.step=2;s.validate()
    assert MonetaryLedger.from_dict(b.ledger.to_dict()).to_dict()==b.ledger.to_dict()


def test_zero_rate_maturity_default_and_deposit_preservation():
    sim,s,b=world(reserve_bps=0,capital_bps=0)
    base=s.initial_total_money
    assert loan(sim,300,rate=0,term=1)==300
    s.transfer("firm",0,"household",0,int(s.firm_cash[0]),"wages")
    before=b.money()
    s.step=1
    flows=CreditFlows.empty(s)
    service_loans(s,repayment_fraction=0,term=1,reserve_cents=0,flows=flows,priority_rule="seniority_pro_rata_v1")
    assert sum(flows.firm_principal_defaulted)==300
    assert sum(flows.interest_accrued_firm)==0
    assert b.money()==before and before["base_minor"]==base
    assert b.bank_equity()==-100
    assert not s.loans
    s.step=2;s.validate()
    assert b.headroom(s,0)==0


def test_rejections_do_not_mutate_and_legacy_interfaces_fail_closed(tmp_path):
    sim,s,b=world()
    before=b.ledger.to_dict();cash=s.firm_cash.copy()
    with pytest.raises(ValueError):loan(sim,10**9)
    with pytest.raises(ValueError):s.transfer("firm",0,"household",0,int(cash[0])+1,"wages")
    with pytest.raises(ValueError):s.transfer("bank",0,"firm",0,1,"bank_loan_origination")
    assert b.ledger.to_dict()==before and np.array_equal(cash,s.firm_cash)
    with pytest.raises(ValueError,match="deposit bridge regime mismatch"):sim.step()
    with pytest.raises(ValueError,match="deposit bridge regime mismatch"):
        checkpoint_save(tmp_path/"unsupported.npz",sim.scenario,s,sim.rng.bit_generator.state)
    assert not (tmp_path/"unsupported.npz").exists()
    with pytest.raises(ValueError,match="legacy book"):capture_book_snapshot(s,sim.scenario)
    s.firm_cash[0]+=1
    with pytest.raises(ValueError,match="projection"):b.audit(s)
