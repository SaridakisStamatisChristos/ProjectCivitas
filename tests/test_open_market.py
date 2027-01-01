import pytest
from civitas.open_market import OpenMarket,MarketPolicy
from civitas.monetary_ledger import MonetaryLedger
from test_central_bank import book


def test_funded_issue_discount_buy_premium_sale_and_redemption():
    cb=book();l=cb.ledger;m=OpenMarket(cb,'t-cb',MarketPolicy(900,8000,12000))
    e=m.issue('ombill:0','b',800,step=1,maturity=5)
    assert e.money_delta==(('CIV',-800,0),)
    assert l.position('t-cb')['principal_minor']==800
    assert l.sector_book('t','CIV')=={'assets_minor':1000,'liabilities_minor':800,'equity_minor':200}
    assert l.sector_book('b','CIV')=={'assets_minor':1200,'liabilities_minor':1200,'equity_minor':0}
    e=m.trade('ombill:0','ombill:1','b',600,9000,buy=True,step=2)
    assert e.money_delta==(('CIV',540,0),)
    assert l.position('ombill:0')['principal_minor']==200
    assert l.position('ombill:1')['principal_minor']==600
    assert cb.statement()['assets_minor']==600
    assert l.sector_book('b','CIV')['equity_minor']==-60
    assert cb.statement()['equity_minor']==-1140
    e=m.trade('ombill:1','ombill:2','b',200,11000,buy=False,step=3)
    assert e.money_delta==(('CIV',-220,0),)
    assert l.position('ombill:1')['principal_minor']==400
    assert l.sector_book('b','CIV')['equity_minor']==-80
    assert cb.statement()['equity_minor']==-1120
    assert sum(x['principal_minor'] for x in m.active())==800
    assert l.money()['CIV']=={'base_minor':720,'broad_minor':1000}
    for i in ('ombill:0','ombill:1','ombill:2'):m.redeem(i,step=5)
    assert not m.active() and l.position('t-cb')['principal_minor']==0
    assert l.money()['CIV']=={'base_minor':1120,'broad_minor':1000}
    assert cb.statement()['assets_minor']==0
    assert l.sector_book('b','CIV')['equity_minor']==-80
    assert MonetaryLedger.from_dict(l.to_dict()).to_dict()==l.to_dict()


def test_market_constraints_and_unfunded_maturity():
    cb=book();l=cb.ledger;m=OpenMarket(cb,'t-cb',MarketPolicy(900,8000,12000))
    m.issue('ombill:0','b',800,step=1,maturity=5)
    before=l.to_dict()
    for op in [lambda:m.issue('ombill:1','b',101,step=1,maturity=5),
               lambda:m.trade('ombill:0','ombill:1','b',801,10000,buy=True,step=2),
               lambda:m.trade('ombill:0','ombill:1','b',1,7999,buy=True,step=2),
               lambda:m.trade('ombill:0','ombill:1','b',1,10000,buy=False,step=2),
               lambda:m.trade('ombill:0','ombill:1','b',1,10000,buy=True,step=5),
               lambda:m.redeem('ombill:0',step=4),
               lambda:m.trade('ombill:0','ombill:1','b',1,8000,buy=True,step=2)]:
        with pytest.raises(ValueError):op()
        assert l.to_dict()==before
    cb.treasury_sweep('g','t-cb',750,to_issuer=False,step=2,reference='funded_sweep')
    m.redeem('ombill:0',step=5)
    assert l.position('ombill:0')['principal_minor']==750
    assert l.position('t-cb')['principal_minor']==0
    before=l.to_dict();assert m.redeem('ombill:0',step=6) is None;assert l.to_dict()==before
    assert l.money()['CIV']=={'base_minor':1200,'broad_minor':1000}
    for args in [(0,8000,12000),(100,10001,12000),(100,8000,9999),(100,True,10000)]:
        with pytest.raises(ValueError):MarketPolicy(*args)


def test_pledged_security_cannot_be_sold():
    from civitas.central_bank_facility import SecuredFacility,FacilityPolicy
    from civitas.monetary_ledger import Posting,equity
    cb=book();l=cb.ledger;m=OpenMarket(cb,'t-cb',MarketPolicy(900,8000,12000))
    # Genuine paid capital from depositor rather than an invented asset.
    from civitas.monetary_ledger import claim
    l.transact(sequence=l.next_sequence,step=0,kind='paid_capital',reference='fixture',postings=(Posting(claim('d','asset'),-100),Posting(equity('h','CIV'),100),Posting(claim('d','liability'),100),Posting(equity('b','CIV'),-100)))
    m.issue('ombill:0','b',800,step=1,maturity=5)
    f=SecuredFacility(cb,FacilityPolicy(0,1,2000,600));f.advance('cbfacility:0','b','ombill:0',500,step=1)
    before=l.to_dict()
    with pytest.raises(ValueError,match='pledged bill'):m.trade('ombill:0','ombill:1','b',100,10000,buy=True,step=2)
    assert l.to_dict()==before


def config(name='integrated_two_bank_cross_credit_v1',**kwargs):
    from dataclasses import replace
    from pathlib import Path
    from civitas.model import Scenario
    c=Scenario.from_file(Path(__file__).resolve().parents[1]/'scenarios'/f'{name}.json')
    return replace(c,central_bank_enabled=True,**kwargs)


def policy(requests,ceiling=5000):
    return dict(max_face_minor=ceiling,min_price_bps=8000,max_price_bps=12000,requests=requests)


def market_requests(bank=1):
    return [dict(step=0,kind='omo_issue',bank_index=0,face=1000,maturity=4),
            dict(step=1,kind='omo_buy',bank_index=0,face=700,source=0,price_bps=9000),
            dict(step=1,kind='omo_buy',bank_index=0,face=400,source=0,price_bps=10000),
            dict(step=2,kind='omo_sell',bank_index=bank,face=400,source=1,price_bps=11000)]


@pytest.mark.parametrize('name,bank',[('integrated_endogenous_deposits_v1',0),('integrated_two_bank_cross_credit_v1',1)])
def test_live_issue_purchase_sale_maturity_and_restart(name,bank,tmp_path):
    from dataclasses import replace
    from civitas.engine import Simulation
    from civitas.persistence import checkpoint_save,checkpoint_load
    from civitas import sdk
    c=config(name,open_market_policy=policy(market_requests(bank)))
    sim=Simulation(c);base=sim.state.initial_total_money;b=sim.state.deposit_bridge
    p=sim.step();assert p.metrics['base_money_cents']==base-1000 and b.treasury_balance()==1000
    assert p.metrics['macro_accounts']['closing']['treasury']['liabilities_cents']==1000
    p=sim.step();assert [r['status'] for r in p.metrics['central_bank_operations']]==['settled','rejected']
    assert p.metrics['base_money_cents']==base-370 and b.central_bank().statement()['assets_minor']==700
    path=tmp_path/'market.npz';checkpoint_save(path,c,sim.state,sim.rng.bit_generator.state)
    cfg,state,rng=checkpoint_load(path);other=Simulation(cfg,state=state,rng_state=rng)
    for _ in range(3):
        p,q=sim.step(),other.step();assert p.metrics==q.metrics and p.monetary_transactions==q.monetary_transactions
        assert p.metrics['money_discrepancy_cents']==0
    assert not b.market_book() and b.treasury_balance()==0
    assert sim.state.total_money()==base-110 and b.central_bank().statement()['equity_minor']==-base+110
    assert p.metrics['macro_accounts']['closing']['central_bank']['assets_minor']==0
    with pytest.raises((AssertionError,ValueError)):
        Simulation(replace(c,open_market_policy=policy([])),state=sim.state)
    dest=tmp_path/'run';sdk.run(c,dest,steps=5);assert sdk.audit_run(dest)['exact_replay']


def test_live_market_stress_and_unfunded_maturity():
    from civitas.engine import Simulation
    from test_market_rates import POLICY
    c=config('integrated_endogenous_deposits_v1',central_bank_rate_bps=0,credit_interest_bps=100,
             market_rate_policy=POLICY,open_market_policy=policy([dict(step=0,kind='omo_issue',bank_index=0,face=20000,maturity=2),
                  dict(step=1,kind='omo_issue',bank_index=0,face=1,maturity=3)],ceiling=20000),
             central_bank_operations=[dict(step=1,kind='treasury_sweep_out',cents=19000)])
    sim=Simulation(c);b=sim.state.deposit_bridge;base=sim.state.initial_total_money
    p=sim.step();assert p.metrics['market_lending_quotes']['bank']['reserve_shortfall']==0
    p=sim.step();assert p.metrics['market_lending_quotes']['bank']['reserve_shortfall']>0
    assert p.metrics['market_lending_quotes']['bank']['liquidity_spread_bps']>0
    assert any(r['kind']=='omo_issue' and r['status']=='rejected' for r in p.metrics['central_bank_operations'])
    p=sim.step();r=next(r for r in p.metrics['central_bank_operations'] if r['kind']=='omo_redeem')
    assert r['cash']==1000 and r['remaining']==19000
    p=sim.step();r=next(r for r in p.metrics['central_bank_operations'] if r['kind']=='omo_redeem')
    assert r['status']=='rejected' and r['remaining']==19000 and r['cash']==0
    assert sim.state.total_money()==base and b.treasury_balance()==0 and b.market_book()['ombill:0']['face']==19000
    assert p.metrics['money_discrepancy_cents']==0


def test_live_market_coexists_with_funding_resolution_and_facility():
    from dataclasses import replace
    from civitas.engine import Simulation
    from test_engine_interbank_funding import config as stress
    c=replace(stress(True),central_bank_enabled=True,central_bank_rate_bps=0,
        central_bank_facility=dict(rate_bps=0,term_periods=1,haircut_bps=0,max_outstanding_minor=15000,allow_insolvency_loss=True,requests=[]),
        open_market_policy=policy(market_requests(1)))
    sim=Simulation(c);p=sim.step();assert p.metrics['bank_interbank_funding_cents']>0
    for p in sim.run(4):assert p.metrics['money_discrepancy_cents']==0
    assert not sim.state.deposit_bridge.market_book()


def test_invalid_market_schedule():
    from dataclasses import replace
    c=config(open_market_policy=policy(market_requests()))
    c.validate()
    with pytest.raises(ValueError):replace(c,central_bank_enabled=False).validate()
    for i,changes in [(0,{'face':True}),(0,{'maturity':0}),(0,{'bank_index':2}),(1,{'source':1}),(1,{'price_bps':12001}),(1,{'face':1,'price_bps':8000})]:
        rows=market_requests();rows[i].update(changes)
        with pytest.raises(ValueError):replace(c,open_market_policy=policy(rows)).validate()


def test_active_market_and_issuer_loss_with_interbank_contagion(tmp_path):
    from dataclasses import replace
    from civitas.engine import Simulation
    from civitas.finance import originate,CreditFlows
    from civitas.banking import BankConfig
    from civitas.persistence import checkpoint_save,checkpoint_load
    from test_engine_interbank_funding import config as stress
    import numpy as np
    c=replace(stress(True),central_bank_enabled=True,central_bank_rate_bps=0,
        central_bank_facility=dict(rate_bps=0,term_periods=1,haircut_bps=0,max_outstanding_minor=15000,allow_insolvency_loss=True,requests=[dict(step=1,loan_id=0,cents=15000)]),
        open_market_policy=policy([dict(step=0,kind='omo_issue',bank_index=1,face=1000,maturity=4),
            dict(step=1,kind='omo_buy',bank_index=1,face=500,source=0,price_bps=10000),
            dict(step=2,kind='omo_sell',bank_index=0,face=200,source=1,price_bps=10000)]))
    sim=Simulation(c);p=sim.step();st=sim.state;b=st.deposit_bridge;base=st.initial_total_money
    assert p.metrics['bank_interbank_funding_cents']==22500
    originate(st,0,40000,np.zeros_like(st.household_savings),CreditFlows.empty(st),rate_bps=0,term_periods=4,bank_config=BankConfig.from_dict(c.banking))
    p=sim.step();assert b.facility_debt()==15000 and b.bill_assets('issuer')==500
    st.transfer('firm',0,'household',0,int(st.firm_cash[0]),'wages')
    path=tmp_path/'crisis.npz';checkpoint_save(path,c,st,sim.rng.bit_generator.state)
    cfg,state,rng=checkpoint_load(path);other=Simulation(cfg,state=state,rng_state=rng)
    p,q=sim.step(),other.step();assert p.metrics==q.metrics and p.monetary_transactions==q.monetary_transactions
    assert p.metrics['bank_resolutions_count']==2 and p.metrics['bank_interbank_writeoffs_cents']==22500
    assert p.metrics['central_bank_facility_loss_cents']==12500 and p.metrics['bank_deposit_haircuts_cents']==17500
    assert b.facility_debt()==0 and b.bill_assets('issuer')==300 and b.bill_assets('bank:0')==200
    assert st.total_money()==base+11800 and all(r['equity']==0 for r in b.bank_books().values())
    for _ in range(2):
        p,q=sim.step(),other.step();assert p.metrics==q.metrics and p.monetary_transactions==q.monetary_transactions
        assert p.metrics['money_discrepancy_cents']==0
    assert not b.market_book() and st.total_money()==base+12500
