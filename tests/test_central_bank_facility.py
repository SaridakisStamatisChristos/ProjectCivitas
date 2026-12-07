import pytest
from civitas.central_bank import CentralBank
from civitas.central_bank_facility import FacilityPolicy, SecuredFacility
from civitas.monetary_ledger import MonetaryLedger, Instrument, Posting, claim, equity, allowance

C='CIV'

def fixture():
    l=MonetaryLedger({'issuer':'central_bank','b':'bank','other':'bank','f':'firm','h':'household'}, {C:2},{C:'issuer'})
    def pairs(ident,n):return [(claim(ident,'asset'),n),(claim(ident,'liability'),-n)]
    def tx(kind,p,opened=(),step=0):
        return l.transact(sequence=l.next_sequence,step=step,kind=kind,reference='fixture',postings=tuple(Posting(k,n) for k,n in p),opened=opened)
    tx('opening',pairs('r',100)+pairs('r2',100)+[(equity('b',C),-100),(equity('other',C),-100),(equity('issuer',C),200)],
       (Instrument('r','reserve',C,'b','issuer',0),Instrument('r2','reserve',C,'other','issuer',0)))
    tx('origination',pairs('collateral',1000)+pairs('dep',1000),
       (Instrument('collateral','loan',C,'b','f',0,10),Instrument('dep','deposit',C,'f','b',0)))
    return l,CentralBank(l,C),tx,pairs


def test_finite_secured_advance_repayment_and_duplicate_pledge():
    l,cb,tx,pairs=fixture();f=SecuredFacility(cb,FacilityPolicy(100,2,2000,600))
    assert f.offer('b','collateral',step=1)==600
    before=l.to_dict()
    for op in [lambda:f.advance('cbfacility:0','b','collateral',601,step=1),lambda:f.advance('cbfacility:0','other','collateral',1,step=1)]:
        with pytest.raises(ValueError):op()
        assert before==l.to_dict()
    e=f.advance('cbfacility:0','b','collateral',500,step=1)
    assert e.money_delta==((C,500,0),)
    assert f.offer('b','collateral',step=1)==0
    assert cb.statement()['assets_minor']==500
    assert l.sector_book('b',C)==dict(assets_minor=1600,liabilities_minor=1500,equity_minor=100)
    a=f.service('cbfacility:0',step=2)
    assert (a['accrued'],a['paid_interest'],a['paid_principal'])==(5,5,0)
    before=l.to_dict()
    with pytest.raises(ValueError):f.service('cbfacility:0',step=2)
    assert before==l.to_dict()
    a=f.service('cbfacility:0',step=3)
    assert (a['paid_interest'],a['paid_principal'],a['principal'])==(5,500,0)
    assert l.position('cbfacility:0')['status']=='closed'
    assert l.money()[C]=={'base_minor':190,'broad_minor':1000}
    assert cb.statement()['equity_minor']==-190
    assert f.offer('b','collateral',step=3)==600
    assert MonetaryLedger.from_dict(l.to_dict()).to_dict()==l.to_dict()


def test_collateral_assignment_and_explicit_issuer_loss():
    l,cb,tx,pairs=fixture();f=SecuredFacility(cb,FacilityPolicy(0,2,2000,800))
    f.advance('cbfacility:0','b','collateral',800,step=1)
    # Genuine reserve outflow: the borrower transfers deposits to another bank.
    tx('clearing',pairs('r',-900)+pairs('r2',900)+pairs('dep',-900)+pairs('newdep',900),
       (Instrument('newdep','deposit',C,'f','other',2),),step=2)
    # Firm claim loses value; loss hits the bank's own equity.
    tx('provision',[(allowance('collateral'),-700),(equity('b',C),700)],step=2)
    assert l.sector_book('b',C)['equity_minor']==-600
    before=l.to_dict()
    with pytest.raises(ValueError):f.service('cbfacility:0',step=2,enforce_collateral=True)
    assert before==l.to_dict()
    # At maturity 300 unprovided principal is legally assigned, 500 loss.
    a=f.service('cbfacility:0',step=3,enforce_collateral=True,authorize_loss=True)
    assert a['recovered_collateral']==300 and a['issuer_loss']==500
    assert a['principal']==a['interest']==0 and not a['delinquent']
    assert l.position('collateral')['principal_minor']==700
    assert l.position('collateral')['allowance_minor']==700
    seized=[r for r in l.positions() if r['id'].startswith('cbseized:')]
    assert len(seized)==1 and seized[0]['creditor']=='issuer' and seized[0]['debtor']=='f' and seized[0]['principal_minor']==300
    assert cb.statement()['assets_minor']==300 and cb.statement()['equity_minor']==-700
    assert l.money()[C]=={'base_minor':1000,'broad_minor':1000}
    assert MonetaryLedger.from_dict(l.to_dict()).to_dict()==l.to_dict()


def test_unfunded_maturity_retains_arrears_without_loss_authority():
    l,cb,tx,pairs=fixture();f=SecuredFacility(cb,FacilityPolicy(100,1,2000,800))
    f.advance('cbfacility:0','b','collateral',800,step=1)
    tx('clearing',pairs('r',-900)+pairs('r2',900)+pairs('dep',-900)+pairs('newdep',900),
       (Instrument('newdep','deposit',C,'f','other',2),),step=2)
    a=f.service('cbfacility:0',step=2)
    assert a['delinquent'] and a['principal']==800 and a['interest']==8 and a['issuer_loss']==0
    assert f.offer('b','collateral',step=2)==0
    assert l.money()[C]['base_minor']==1000
    for args in [(True,1,0,1),(1,0,0,1),(1,1,10001,1),(1,1,0,0)]:
        with pytest.raises(ValueError):FacilityPolicy(*args)


@pytest.mark.parametrize('name',['integrated_endogenous_deposits_v1','integrated_two_bank_cross_credit_v1'])
def test_live_facility_advance_and_maturity(name,tmp_path):
    from dataclasses import replace
    from pathlib import Path
    from civitas.engine import Simulation
    from civitas.model import Scenario
    from civitas.persistence import checkpoint_save,checkpoint_load
    from civitas import sdk
    old=Scenario.from_file(Path(__file__).resolve().parents[1]/'scenarios'/f'{name}.json')
    policy=dict(rate_bps=100,term_periods=2,haircut_bps=2000,max_outstanding_minor=300,
                allow_insolvency_loss=False,requests=[dict(step=1,loan_id=0,cents=200),
                                                    dict(step=1,loan_id=0,cents=1),
                                                    dict(step=1,loan_id=1,cents=101),
                                                    dict(step=1,loan_id=999,cents=1)])
    c=replace(old,central_bank_enabled=True,central_bank_rate_bps=0,central_bank_facility=policy)
    sim=Simulation(c);base=sim.state.initial_total_money
    sim.step();p=sim.step();b=sim.state.deposit_bridge
    rows=[r for r in p.metrics['central_bank_operations'] if r['kind']=='cb_facility_advance']
    assert [r['status'] for r in rows]==['settled','rejected','rejected','rejected']
    assert b.facility_debt()==200 and sim.state.total_money()==base+200
    assert p.metrics['macro_accounts']['closing']['central_bank']['assets_minor']==200
    path=tmp_path/'resume.npz';checkpoint_save(path,c,sim.state,sim.rng.bit_generator.state)
    cfg,state,rng=checkpoint_load(path);resumed=Simulation(cfg,state=state,rng_state=rng)
    p,q=sim.step(),resumed.step();assert p.metrics==q.metrics and p.monetary_transactions==q.monetary_transactions
    assert b.facility_debt()==200 and sim.state.total_money()==base+198
    p,q=sim.step(),resumed.step();assert p.metrics==q.metrics and p.monetary_transactions==q.monetary_transactions
    assert b.facility_debt()==0 and sim.state.total_money()==base-4
    assert p.metrics['money_discrepancy_cents']==0
    assert b.central_bank().statement()['equity_minor']==-base+4
    dest=tmp_path/'run';sdk.run(c,dest,steps=4);assert sdk.audit_run(dest)['exact_replay']


@pytest.mark.parametrize('authorize',[False,True])
def test_live_facility_default_without_hidden_rescue(authorize):
    from dataclasses import replace
    from pathlib import Path
    import numpy as np
    from civitas.engine import Simulation
    from civitas.model import Scenario
    from civitas.finance import originate,CreditFlows
    from civitas.banking import BankConfig
    c=Scenario.from_file(Path(__file__).resolve().parents[1]/'scenarios/integrated_two_bank_economy_v1.json')
    c=replace(c,banking={**c.banking,'initial_capital_cents':2,'owner_count':2,'capital_bps':0,'reserve_bps':0},
              labor_participation=0,capital_investment_budget_share=0,credit_interest_bps=0,
              credit_repayment_fraction=0,firm_salvage_enabled=False,household_savings_rate=0,
              central_bank_enabled=True,central_bank_rate_bps=0,
              central_bank_facility=dict(rate_bps=0,term_periods=1,haircut_bps=0,max_outstanding_minor=15000,
                  allow_insolvency_loss=authorize,requests=[dict(step=1,loan_id=0,cents=15000)]))
    sim=Simulation(c);sim.step();st=sim.state;b=st.deposit_bridge;base=st.initial_total_money
    # Explicit adverse opening fixture using existing funded origination and
    # legitimate ledger transfers; no artificial asset or money injection.
    originate(st,1,20000,np.zeros_like(st.household_savings),CreditFlows.empty(st),
              rate_bps=0,term_periods=4,bank_config=BankConfig.from_dict(c.banking))
    p=sim.step();assert p.metrics['central_bank_operations'][0]['status']=='settled'
    for f in (1,3,5):
        n=min(int(st.firm_cash[f]),b.network.reserve_balances()['bank:1'])
        if n:st.transfer('firm',f,'household',0,n,'wages')
    for h in range(1,len(st.household_cash),2):
        n=min(int(st.household_cash[h]),b.network.reserve_balances()['bank:1'])
        if n:st.transfer('household',h,'government',0,n,'wage_tax')
    assert b.network.reserve_balances()['bank:1']==0
    p=sim.step();row=p.metrics['central_bank_operations'][0]
    assert p.metrics['loan_defaults_cents']==20000
    assert row['issuer_loss']==(15000 if authorize else 0)
    assert row['delinquent']==(not authorize)
    assert b.facility_debt()==(0 if authorize else 15000)
    assert b.bank_books()['bank:1']['equity']==(-4999 if authorize else -19999)
    assert b.central_bank().statement()['equity_minor']==(-base-15000 if authorize else -base)
    assert st.total_money()==base+15000 and p.metrics['money_discrepancy_cents']==0


def test_haircut_maturity_and_policy_restrictions():
    from dataclasses import replace
    from pathlib import Path
    from civitas.model import Scenario
    l,cb,tx,pairs=fixture()
    assert SecuredFacility(cb,FacilityPolicy(0,1,10000,1000)).offer('b','collateral',step=1)==0
    with pytest.raises(ValueError):SecuredFacility(cb,FacilityPolicy(0,9,0,1000)).offer('b','collateral',step=1)
    c=Scenario.from_file(Path(__file__).resolve().parents[1]/'scenarios/integrated_endogenous_deposits_v1.json')
    raw=dict(rate_bps=50,term_periods=1,haircut_bps=1000,max_outstanding_minor=100,allow_insolvency_loss=False,requests=[])
    with pytest.raises(ValueError):replace(c,central_bank_enabled=True,central_bank_rate_bps=100,central_bank_facility=raw).validate()
    with pytest.raises(ValueError):replace(c,central_bank_facility=raw).validate()
