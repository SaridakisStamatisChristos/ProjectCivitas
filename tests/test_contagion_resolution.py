"""M6.3: reverse-direction claim contagion and bounded resolution."""
from dataclasses import replace
import numpy as np
import pytest
from civitas.engine import Simulation
from civitas.finance import CreditFlows, originate
from civitas.banking import BankConfig
from test_engine_interbank_funding import config, assert_book


def run_cascade(rounds):
    c=replace(config(True),deposit_bank_count=3,
              deposit_run={'step':0,'bank_index':1,'share_bps':5000},
              contagion_resolution_rounds=rounds,
              deposit_prudential={**config(True).deposit_prudential,'reserve_buffer_minor':60000})
    sim=Simulation(c);base=sim.state.initial_total_money
    first=sim.step();assert_book(first,base)
    assert first.metrics['bank_interbank_funding_cents']==8500
    st=sim.state
    unaffected={r['id']:r for r in st.deposit_bridge.ledger.positions()
                if r['kind']=='deposit' and r['debtor']=='bank:2'}
    originate(st,1,20000,np.zeros_like(st.household_savings),CreditFlows.empty(st),
              rate_bps=0,term_periods=4,bank_config=BankConfig.from_dict(c.banking))
    st.transfer('firm',1,'household',1,int(st.firm_cash[1]),'wages')
    p=sim.step();assert_book(p,base)
    assert unaffected=={r['id']:r for r in st.deposit_bridge.ledger.positions()
                         if r['kind']=='deposit' and r['debtor']=='bank:2'}
    assert p.metrics['commercial_bank_books']['bank:2']==first.metrics['commercial_bank_books']['bank:2']
    assert p.metrics['loan_defaults_cents']==20000
    assert p.metrics['bank_interbank_writeoffs_cents']==8500
    assert p.metrics['bank_protection_paid_cents']==0
    return p


def test_reverse_claim_cascade_and_unaffected_accounts():
    p=run_cascade(4)
    events=[e for e in p.bank_transactions if e['kind']=='bank_resolution']
    assert [(e['bank'],e['deficit']) for e in events]==[('bank:1',17000),('bank:0',4500)]
    assert p.metrics['bank_insolvent_count']==0
    assert p.metrics['bank_deposit_haircuts_cents']==13000
    assert p.metrics['bank_resolutions_count']==2


def test_explicit_round_bound_preserves_unresolved_insolvency():
    p=run_cascade(1)
    assert p.metrics['bank_resolutions_count']==1
    assert p.metrics['bank_insolvent_count']==1
    assert p.metrics['commercial_bank_books']['bank:0']['equity']==-4500
    assert p.metrics['bank_deposit_haircuts_cents']==8500


@pytest.mark.parametrize('rounds',[0,-1,True,1001])
def test_invalid_round_bound(rounds):
    with pytest.raises(ValueError):replace(config(True),contagion_resolution_rounds=rounds).validate()


def test_round_policy_requires_resolution():
    with pytest.raises(ValueError):replace(config(),contagion_resolution_rounds=3).validate()
    assert 'contagion_resolution_rounds' not in config().to_dict()


def test_dated_collateral_mark_causes_real_margin_settlement(tmp_path):
    from civitas.model import Scenario
    from civitas.persistence import checkpoint_save, checkpoint_load
    old=Scenario.from_file('scenarios/integrated_two_bank_cross_credit_v1.json')
    policy=dict(rate_bps=0,term_periods=2,haircut_bps=0,max_outstanding_minor=5000,
                allow_insolvency_loss=False,maintain_coverage=True,requests=[dict(step=1,loan_id=0,cents=400)])
    control=replace(old,credit_repayment_fraction=0.1,central_bank_enabled=True,central_bank_rate_bps=0,central_bank_facility=policy)
    c=replace(control,loan_valuation_marks=[dict(step=2,loan_id=0,haircut_bps=5000)])
    a,b=Simulation(c),Simulation(control)
    for i in range(2):
        x,y=a.step(),b.step()
        assert {k:v for k,v in x.metrics.items() if k!='financial_network'}==y.metrics
        assert x.monetary_transactions==y.monetary_transactions
    path=tmp_path/'mark.npz';checkpoint_save(path,c,a.state,a.rng.bit_generator.state)
    cfg,state,rng=checkpoint_load(path);replay=Simulation(cfg,state=state,rng_state=rng)
    x,y=a.step(),b.step();z=replay.step();assert x.metrics==z.metrics and x.monetary_transactions==z.monetary_transactions
    graph=x.metrics['financial_network'];loan=graph['claims']['loan:0']
    assert loan==dict(creditor='bank:1',debtor='f:2',kind='loan',principal=28,interest=0,allowance=14)
    assert graph['pledges']['cbfacility:0']==dict(collateral='loan:0',net=14,coverage=14,uncovered=0)
    assert x.metrics['central_bank_operations'][0]['paid_principal']==386
    assert y.metrics['central_bank_operations'][0]['paid_principal']==372
    assert x.metrics['base_money_cents']==y.metrics['base_money_cents']-14
    assert x.metrics['broad_money_cents']==y.metrics['broad_money_cents']
    assert graph['dated_marks']==[dict(step=2,loan_id=0,haircut_bps=5000,outstanding=True)]
    assert x.metrics['money_discrepancy_cents']==x.metrics['loan_discrepancy_cents']==0


@pytest.mark.parametrize('marks',[[dict(step=0,loan_id=0,haircut_bps=10001)],
                                  [dict(step=True,loan_id=0,haircut_bps=0)],
                                  [dict(step=0,loan_id=0,haircut_bps=0)]*2])
def test_valuation_marks_validation(marks):
    with pytest.raises(ValueError):replace(config(),loan_valuation_marks=marks).validate()


def test_correlated_firm_defaults_propagate_actual_claim_losses():
    c=replace(config(True),deposit_bank_count=3,
              deposit_run={'step':0,'bank_index':1,'share_bps':5000},contagion_resolution_rounds=4,
              deposit_prudential={**config(True).deposit_prudential,'reserve_buffer_minor':60000})
    s=Simulation(c);s.step();st=s.state
    for f in (1,4):
        originate(st,f,10000,np.zeros_like(st.household_savings),CreditFlows.empty(st),
                  rate_bps=0,term_periods=4,bank_config=BankConfig.from_dict(c.banking))
        st.transfer('firm',f,'household',1,int(st.firm_cash[f]),'wages')
    p=s.step();m=p.metrics
    assert m['firm_liquidations']==2 and m['loan_defaults_cents']==20000
    assert m['financial_network']['resolution_order']==['bank:1','bank:0']
    assert m['financial_network']['unresolved_insolvent']==[]
    assert m['financial_network']['banks']['bank:2']['equity']==3000
    assert m['money_discrepancy_cents']==m['loan_discrepancy_cents']==0
    assert [st.deposit_bridge.ledger.position('loan:'+str(i))['status'] for i in range(2)]==['closed','closed']
