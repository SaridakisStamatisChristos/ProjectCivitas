"""M6.2 live legal firm exit and funded entry, including slot/bank mismatch."""
from dataclasses import replace
from copy import deepcopy
import numpy as np
import pytest
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.finance import CreditFlows, originate
from civitas.banking import BankConfig
from civitas.persistence import checkpoint_save, checkpoint_load
from civitas.world_genesis import state_fingerprint
from civitas.monetary_ledger import MonetaryLedger


def config(multi=True, **kw):
    path='scenarios/integrated_two_bank_cross_credit_v1.json' if multi else 'scenarios/integrated_endogenous_deposits_v1.json'
    c=Scenario.from_file(path)
    opts=dict(firm_reentry_enabled=True,firm_reentry_contribution_cents=600,
        labor_participation=0,capital_investment_budget_share=0,
        credit_interest_bps=0,credit_repayment_fraction=0,firm_salvage_enabled=False,
        household_savings_rate=0)
    opts.update(kw)
    return replace(c,**opts)


def distressed(c,slot=1):
    s=Simulation(c);s.step();st=s.state
    originate(st,slot,3000,np.zeros_like(st.household_savings),CreditFlows.empty(st),
              rate_bps=0,term_periods=4,bank_config=BankConfig.from_dict(c.banking))
    st.transfer('firm',slot,'household',slot,int(st.firm_cash[slot]),'wages')
    return s


@pytest.mark.parametrize('multi',[False,True])
def test_funded_reentry_preserves_claims_and_restarts(multi,tmp_path):
    c=config(multi);s=distressed(c);st=s.state;bridge=st.deposit_bridge
    original_id=bridge.firm_ids[1];old_base=bridge.money()['base_minor']
    p=s.step();assert p.metrics['firm_liquidations']>=1
    assert not st.firm_active[1] and st.firm_registry.active_ids[1] is None
    old=bridge.ledger.position('loan:0');assert old['status']=='closed' and old['principal_minor']==0
    assert old['debtor']==f'f:{original_id}'
    p=s.step();assert p.metrics['firm_reentries']>=1
    legal=st.firm_registry.active_id(1);assert legal>=len(st.firm_cash) and legal!=original_id
    assert bridge.ledger.position(f'firm:{legal}')['creditor']==f'f:{legal}'
    assert bridge.ledger.position(f'firm:{original_id}')['principal_minor']==0
    if multi:assert bridge.ledger.position(f'firm:{legal}')['debtor']=='bank:1'
    assert bridge.ledger.position('loan:0')==old
    assert sum(e['cents'] for e in p.transactions if e['reason']=='firm_capital_contribution' and e['destination_id']==1)==600
    assert [e['reference'] for e in p.monetary_transactions if e['kind']=='firm_entity_registration']==[f'f:{r["record"]["firm_id"]}' for r in p.firm_identity_transactions if r['kind']=='identity_open']
    assert bridge.money()['base_minor']==old_base
    originate(st,1,100,np.zeros_like(st.household_savings),CreditFlows.empty(st),rate_bps=0,term_periods=4,bank_config=BankConfig.from_dict(c.banking))
    assert bridge.ledger.position(f'loan:{st.next_loan_id-1}')['debtor']==f'f:{legal}'
    assert bridge.ledger.position('loan:0')==old
    path=tmp_path/'entry.npz';checkpoint_save(path,c,st,s.rng.bit_generator.state)
    cfg,state,rng=checkpoint_load(path);other=Simulation(cfg,state=state,rng_state=rng)
    for _ in range(5):
        a,b=s.step(),other.step();assert a.metrics==b.metrics and a.monetary_transactions==b.monetary_transactions
        assert a.metrics['money_discrepancy_cents']==a.metrics['loan_discrepancy_cents']==a.metrics['goods_discrepancy_units']==0
        assert state_fingerprint(st)==state_fingerprint(other.state)
    assert MonetaryLedger.from_dict(bridge.ledger.to_dict()).to_dict()==bridge.ledger.to_dict()
    bad=deepcopy(st);bad.deposit_bridge.firm_ids=tuple(range(len(st.firm_cash)))
    with pytest.raises(ValueError):bad.validate()


def test_unfunded_entry_does_not_create_identity_or_deposit():
    c=config(firm_reentry_contribution_cents=10**9);s=distressed(c)
    s.step();before=len(s.state.firm_registry.records);p=s.step()
    assert not s.state.firm_active[1] and len(s.state.firm_registry.records)==before
    assert p.metrics['firm_reentries']==0
    assert not any(e['kind']=='firm_entity_registration' for e in p.monetary_transactions)


def reserve_starved(*,insolvent=False):
    c=config();c=replace(c,banking={**c.banking,'reserve_bps':0,'capital_bps':0},
        sectors=tuple(replace(x,demand_probability=0) for x in c.sectors))
    s=Simulation(c);s.step();st=s.state;b=st.deposit_bridge
    originate(st,0,3000,np.zeros_like(st.household_savings),CreditFlows.empty(st),
              rate_bps=0,term_periods=4 if insolvent else 1,bank_config=BankConfig.from_dict(c.banking))
    if insolvent:
        st.transfer('firm',0,'household',0,int(st.firm_cash[0])-1000,'wages')
    # Opposite remote origination transfers existing reserves; no forced rescue.
    originate(st,1,b.headroom(st,1),np.zeros_like(st.household_savings),CreditFlows.empty(st),
              rate_bps=0,term_periods=10,bank_config=BankConfig.from_dict(c.banking))
    assert b.network.reserve_balances()['bank:0']==0
    return c,s


def test_reserve_starved_maturity_retains_claim_and_recovers(tmp_path):
    c,s=reserve_starved();st=s.state;b=st.deposit_bridge
    s.step();p=s.step()
    assert p.metrics['maturity_settlement_blocked_cents']==3000
    assert p.metrics['maturity_arrears_cents']==3000
    assert p.metrics['contractual_maturity_default_cents']==0
    assert b.ledger.position('loan:0')['principal_minor']==3000
    path=tmp_path/'arrears.npz';checkpoint_save(path,c,st,s.rng.bit_generator.state)
    cfg,state,rng=checkpoint_load(path);other=Simulation(cfg,state=state,rng_state=rng)
    assert s.step().metrics==other.step().metrics
    # A funded cross-bank wage payment restores reserves, without changing base money.
    base=b.money()['base_minor']
    st.transfer('firm',1,'household',0,3000,'wages')
    p=s.step();assert p.metrics['maturity_arrears_cents']==0
    assert p.metrics['contractual_maturity_default_cents']==0
    assert b.ledger.position('loan:0')['status']=='closed'
    assert b.money()['base_minor']==base


def test_reserve_starved_insolvent_estate_blocks_junior_distribution():
    c,s=reserve_starved(insolvent=True);st=s.state;b=st.deposit_bridge
    p=s.step()
    assert p.metrics['firm_liquidation_blocked'][0]['reason']=='creditor_reserves'
    assert st.firm_active[0] and b.ledger.position('loan:0')['principal_minor']==3000
    assert p.metrics['firm_liquidation_distributions_cents']==0
    assert p.metrics['liquidation_default_cents']==0
    # Restore reserves to the debtor's bank, not the debtor's own balance.
    st.transfer('firm',1,'household',0,1000,'wages')
    p=s.step();assert not st.firm_active[0]
    assert p.metrics['liquidation_default_cents']==2000
    assert p.metrics['firm_liquidation_distributions_cents']==0
    assert b.ledger.position('loan:0')['status']=='closed'
