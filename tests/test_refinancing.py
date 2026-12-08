"""M6.2 lender consent, funded replacement terms, and independent replay."""
from dataclasses import replace
from copy import deepcopy
import numpy as np
import pytest
from civitas.engine import Simulation
from civitas.finance import CreditFlows, originate
from civitas.banking import BankConfig
from civitas.persistence import checkpoint_load, checkpoint_save
from civitas.world_genesis import state_fingerprint
from test_integrated_reentry import config


def order(multi=True,**kw):
    return dict(step=2,legal_id=0,lender='bank:1' if multi else 'bank',
                max_principal_cents=3000,max_rate_bps=100,term_periods=5,**{}) | kw


def prepare(multi=True,orders=None,**kw):
    c=config(multi,refinancing_orders=[order(multi)] if orders is None else orders,
             credit_interest_bps=100,**kw)
    s=Simulation(c);s.step();st=s.state
    originate(st,0,3000,np.zeros_like(st.household_savings),CreditFlows.empty(st),
              rate_bps=100,term_periods=1,bank_config=BankConfig.from_dict(c.banking))
    st.transfer('firm',0,'household',0,int(st.firm_cash[0])-2900,'wages')
    s.step();assert st.firm_active[0]
    return c,s


@pytest.mark.parametrize('multi',[False,True])
def test_funded_refinance_retires_mature_claim_with_new_contract(multi,tmp_path):
    c,s=prepare(multi);st=s.state;b=st.deposit_bridge;base=b.money()['base_minor']
    old=b.ledger.position('loan:0');assert old['principal_minor']==3000 and old['maturity_step']==2
    p=s.step();r=p.metrics['refinancing_decisions'][0]
    assert r==dict(legal_id=0,firm=0,lender=order(multi)['lender'],due_cents=3030,shortfall_cents=130,rate_bps=100,
                   term_periods=5,principal_cents=130,retired_contracts=[0],new_contract=1,status='funded')
    assert p.metrics['contractual_maturity_default_cents']==0
    assert p.metrics['interest_paid_cents']==30
    assert p.metrics['loan_origination_cents']==130 and p.metrics['loan_repayment_cents']==3000
    assert b.ledger.position('loan:0')['status']=='closed'
    new=b.ledger.position('loan:1');assert new['principal_minor']==130 and new['maturity_step']==7
    assert new['rate_bps']==100 and new['debtor']==old['debtor'] and new['creditor']==old['creditor']
    assert b.money()['base_minor']==base
    assert [e['purpose'] for e in p.financial_transactions if e['kind']=='originate']==['refinancing']
    path=tmp_path/'refinance.npz';checkpoint_save(path,c,st,s.rng.bit_generator.state)
    cfg,state,rng=checkpoint_load(path);other=Simulation(cfg,state=state,rng_state=rng)
    for _ in range(6):
        a,z=s.step(),other.step();assert a.metrics==z.metrics and a.financial_transactions==z.financial_transactions
        assert state_fingerprint(st)==state_fingerprint(other.state)
        assert not a.metrics['refinancing_decisions']


@pytest.mark.parametrize('orders,cap,status',[
    ([order(max_principal_cents=129)],1000000,'authorization_limit'),
    ([order(max_rate_bps=99)],1000000,'authorization_limit'),
    ([order(lender='bank:0')],1000000,'lender_mismatch'),
    ([order()],3000,'credit_capacity'),
    ([order(legal_id=100)],1000000,'no_live_claim')])
def test_denied_refinance_preserves_default_and_never_issues_credit(orders,cap,status):
    _,s=prepare(orders=orders,credit_max_principal_per_firm_cents=cap);st=s.state
    p=s.step();assert p.metrics['refinancing_decisions'][0]['status']==status
    assert p.metrics['refinancing_decisions'][0]['principal_cents']==0
    assert p.metrics['loan_origination_cents']==0
    assert p.metrics['contractual_maturity_default_cents']==130
    assert st.deposit_bridge.ledger.position('loan:0')['status']=='closed'
    assert st.next_loan_id==1


def test_invalid_or_duplicate_orders_and_legacy_serialization():
    c=config();assert 'refinancing_orders' not in c.to_dict()
    for orders in [[order(),order()], [order(term_periods=0)], [order(legal_id=True)], [order(lender='wrong')], [order(extra=1)], [order(max_rate_bps=10001)]]:
        with pytest.raises(ValueError):replace(c,refinancing_orders=orders).validate()


def test_refinancing_cannot_manufacture_settlement_reserves():
    base=config();c,s=prepare(banking={**base.banking,'reserve_bps':0,'capital_bps':0})
    st=s.state;b=st.deposit_bridge
    originate(st,1,b.headroom(st,1),np.zeros_like(st.household_savings),CreditFlows.empty(st),
              rate_bps=0,term_periods=10,bank_config=BankConfig.from_dict(c.banking))
    assert b.network.reserve_balances()['bank:0']==0
    before=b.money()['base_minor'];p=s.step()
    assert p.metrics['refinancing_decisions'][0]['status']=='settlement_capacity'
    assert p.metrics['maturity_settlement_blocked_cents']==2900 and p.metrics['maturity_arrears_cents']==3030
    assert p.metrics['loan_origination_cents']==p.metrics['contractual_maturity_default_cents']==0
    assert b.ledger.position('loan:0')['principal_minor']==3000 and b.money()['base_minor']==before
