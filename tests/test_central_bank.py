from dataclasses import replace
from pathlib import Path
import pytest
from civitas.central_bank import CentralBank
from civitas.deposit_settlement import SingleBankSettlement, CreditPolicy
from civitas.monetary_ledger import MonetaryLedger
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.persistence import checkpoint_save, checkpoint_load


def book():
    settlement=SingleBankSettlement.opening_book(
        entities={'cb':'central_bank','b':'bank','h':'household','t':'treasury'},
        bank='b',issuer='cb',currency='CIV',precision=2,
        deposits=[('d','h',1000),('g','t',200)],policy=CreditPolicy(0,0,10000))
    cb=CentralBank(settlement.ledger,'CIV')
    cb.open_treasury('t-cb','t')
    return cb


def test_exact_issuer_currency_and_treasury_bridge():
    cb=book();l=cb.ledger
    assert cb.statement()==dict(assets_minor=0,liabilities_minor=1200,equity_minor=-1200,
        currency='CIV',issuer='cb',reserve_liabilities_minor=1200,currency_liabilities_minor=0,
        treasury_deposits_minor=0,base_minor=1200)
    cb.exchange_notes('d','wallet',300,issue=True,step=1,reference='withdraw')
    assert l.position('d')['principal_minor']==700
    assert l.position('wallet')['principal_minor']==300
    assert l.money()['CIV']=={'base_minor':1200,'broad_minor':1000}
    assert cb.statement()['reserve_liabilities_minor']==900
    cb.exchange_notes('d','wallet',125,issue=False,step=2,reference='redeposit')
    assert cb.statement()['currency_liabilities_minor']==175
    cb.treasury_sweep('g','t-cb',150,to_issuer=True,step=2,reference='sweep')
    assert cb.statement()['treasury_deposits_minor']==150
    assert l.money()['CIV']=={'base_minor':1050,'broad_minor':1000}
    assert l.events[-1].money_delta==(('CIV',-150,0),)
    cb.treasury_sweep('g','t-cb',50,to_issuer=False,step=3,reference='reverse')
    assert l.money()['CIV']=={'base_minor':1100,'broad_minor':1000}
    assert cb.statement()['liabilities_minor']==1200
    assert l.sector_book('b','CIV')=={'assets_minor':925,'liabilities_minor':925,'equity_minor':0}
    assert MonetaryLedger.from_dict(l.to_dict()).to_dict()==l.to_dict()


def test_atomic_rejection():
    cb=book();l=cb.ledger
    cb.exchange_notes('d','wallet',300,issue=True,step=1,reference='withdraw')
    before=l.to_dict()
    operations=[lambda:cb.exchange_notes('d','wallet',701,issue=True,step=1,reference='overdraw'),
                lambda:cb.exchange_notes('d','wallet',301,issue=False,step=1,reference='overredeem'),
                lambda:cb.exchange_notes('d','other',1,issue=True,step=1,reference='duplicate'),
                lambda:cb.exchange_notes('g','wallet',1,issue=True,step=1,reference='treasury'),
                lambda:cb.treasury_sweep('d','t-cb',1,to_issuer=True,step=1,reference='wrongowner'),
                lambda:cb.treasury_sweep('g','t-cb',1,to_issuer=False,step=1,reference='unfunded'),
                lambda:cb.open_treasury('other','t')]
    for op in operations:
        with pytest.raises(ValueError):op()
        assert l.to_dict()==before


def test_engine_opt_in_opening_and_restart(tmp_path):
    path=Path(__file__).resolve().parents[1]/'scenarios/integrated_two_bank_cross_credit_v1.json'
    old=Scenario.from_file(path)
    assert 'central_bank_enabled' not in old.to_dict()
    c=replace(old,central_bank_enabled=True)
    s=Simulation(c)
    b=s.state.deposit_bridge
    assert b.central_bank().statement()['base_minor']==s.state.initial_total_money
    assert b.ledger.position('treasury:issuer')['principal_minor']==0
    p=s.step()
    assert p.metrics['macro_accounts']['closing']['central_bank']['reserve_liabilities_minor']==s.state.bank.reserves
    path=tmp_path/'resume.npz';checkpoint_save(path,c,s.state,s.rng.bit_generator.state)
    cfg,state,rng=checkpoint_load(path)
    resumed=Simulation(cfg,state=state,rng_state=rng)
    p,q=s.step(),resumed.step()
    assert p.metrics==q.metrics and p.monetary_transactions==q.monetary_transactions
    with pytest.raises(ValueError):replace(c,monetary_regime='fixed_base').validate()


def test_dated_live_currency_and_treasury_operations(tmp_path):
    path=Path(__file__).resolve().parents[1]/'scenarios/integrated_two_bank_cross_credit_v1.json'
    old=Scenario.from_file(path)
    ops=[dict(step=0,kind='currency_issue',household=0,cents=1),
         dict(step=0,kind='treasury_sweep_in',cents=1),
         dict(step=0,kind='currency_redemption',household=0,cents=2),
         dict(step=1,kind='currency_redemption',household=0,cents=1),
         dict(step=1,kind='treasury_sweep_out',cents=1)]
    c=replace(old,central_bank_enabled=True,central_bank_operations=ops)
    s=Simulation(c);base=s.state.initial_total_money
    p=s.step();b=s.state.deposit_bridge
    assert [r['status'] for r in p.metrics['central_bank_operations']]==['settled','settled','rejected']
    assert b.household_notes(len(s.state.household_cash))[0]==1
    assert b.treasury_balance()==1 and s.state.total_money()==base-1
    assert s.state.bank.reserves==base-2
    assert p.metrics['macro_accounts']['closing']['base_money_cents']==base-1
    assert p.metrics['macro_chronology']['phases'][-1]['phase']=='central_bank_settlement'
    path=tmp_path/'resume.npz';checkpoint_save(path,c,s.state,s.rng.bit_generator.state)
    cfg,state,rng=checkpoint_load(path);resumed=Simulation(cfg,state=state,rng_state=rng)
    p,q=s.step(),resumed.step()
    assert p.metrics==q.metrics and p.monetary_transactions==q.monetary_transactions
    assert [r['status'] for r in p.metrics['central_bank_operations']]==['settled','settled']
    assert b.household_notes(len(s.state.household_cash))[0]==0
    assert b.treasury_balance()==0 and s.state.total_money()==base
    assert s.state.bank.reserves==base


@pytest.mark.parametrize('name',['integrated_endogenous_deposits_v1','integrated_two_bank_cross_credit_v1','integrated_two_bank_deposit_run_v1'])
def test_funded_conversion_replay_across_bank_modes(name):
    old=Scenario.from_file(Path(__file__).resolve().parents[1]/'scenarios'/f'{name}.json')
    ops=[dict(step=0,kind='currency_issue',household=1,cents=100),
         dict(step=0,kind='currency_issue',household=1,cents=2**63-1),
         dict(step=0,kind='treasury_sweep_in',cents=1),
         dict(step=1,kind='currency_redemption',household=1,cents=50),
         dict(step=2,kind='treasury_sweep_out',cents=1)]
    c=replace(old,central_bank_enabled=True,central_bank_operations=ops)
    sim=Simulation(c);base=sim.state.initial_total_money
    p=sim.step();b=sim.state.deposit_bridge
    assert [r['status'] for r in p.metrics['central_bank_operations']]==['settled','rejected','settled']
    assert b.household_notes(len(sim.state.household_cash))[1]==100
    assert p.metrics['money_discrepancy_cents']==0 and sim.state.total_money()==base-1
    p=sim.step();assert p.metrics['money_discrepancy_cents']==0
    assert b.household_notes(len(sim.state.household_cash))[1]==50
    p=sim.step();assert sim.state.total_money()==base and b.treasury_balance()==0
    assert p.metrics['bank_reserves_cents']==base-50
    assert p.metrics['macro_accounts']['closing']['central_bank']['currency_liabilities_minor']==50
    with pytest.raises((AssertionError,ValueError)):
        Simulation(replace(c,central_bank_operations=[]),state=sim.state)


def test_authorization_and_no_implicit_legacy_conversion():
    old=Scenario.from_file(Path(__file__).resolve().parents[1]/'scenarios'/'integrated_endogenous_deposits_v1.json')
    state=Simulation(old).state
    with pytest.raises(ValueError):Simulation(replace(old,central_bank_enabled=True),state=state)
    valid=dict(step=0,kind='currency_issue',household=0,cents=1)
    for op in [{**valid,'cents':True},{**valid,'cents':0},{**valid,'household':-1},{**valid,'step':-1},{**valid,'kind':'create_money'},{**valid,'extra':0}]:
        with pytest.raises(ValueError):replace(old,central_bank_enabled=True,central_bank_operations=[op]).validate()
    with pytest.raises(ValueError):replace(old,central_bank_operations=[valid]).validate()


def test_currency_isolation_and_sdk_artifacts(tmp_path):
    from civitas.monetary_ledger import Instrument, Posting, claim, equity
    from civitas import sdk, observatory
    ledger=MonetaryLedger({'cb':'central_bank','b':'bank','h':'household','t':'treasury'},
                          {'CIV':2,'ALT':0},{'CIV':'cb','ALT':'cb'})
    for cur,n in [('CIV',100),('ALT',200)]:
        d,r='d:'+cur,'r:'+cur
        ledger.transact(sequence=ledger.next_sequence,step=0,kind='opening',reference='fixture',
            opened=(Instrument(d,'deposit',cur,'h','b',0),Instrument(r,'reserve',cur,'b','cb',0)),
            postings=tuple(Posting(a,v) for a,v in [(claim(d,'asset'),n),(claim(d,'liability'),-n),(claim(r,'asset'),n),(claim(r,'liability'),-n),(equity('h',cur),-n),(equity('cb',cur),n)]))
    cb=CentralBank(ledger,'CIV');cb.exchange_notes('d:CIV','wallet:CIV',30,issue=True,step=1,reference='fixture')
    assert cb.statement()['currency_liabilities_minor']==30 and CentralBank(ledger,'ALT').statement()['currency_liabilities_minor']==0
    before=ledger.to_dict()
    with pytest.raises(ValueError):cb.exchange_notes('d:ALT','wallet:ALT',1,issue=True,step=1,reference='fixture')
    assert before==ledger.to_dict()
    old=Scenario.from_file(Path(__file__).resolve().parents[1]/'scenarios'/'integrated_two_bank_cross_credit_v1.json')
    c=replace(old,central_bank_enabled=True,central_bank_operations=[dict(step=0,kind='currency_issue',household=0,cents=100),dict(step=0,kind='treasury_sweep_in',cents=1),dict(step=1,kind='currency_redemption',household=0,cents=101)])
    dest=tmp_path/'run';sdk.run(c,dest,steps=2)
    assert sdk.audit_run(dest)['exact_replay']
    timeline=[x for x in observatory.inspect(dest)['timeline'] if x['stream']=='central_bank_operations']
    assert [x['event']['operation']['status'] for x in timeline]==['settled','settled','rejected']


@pytest.mark.parametrize('name',['integrated_endogenous_deposits_v1','integrated_two_bank_cross_credit_v1','integrated_two_bank_deposit_run_v1'])
def test_fixed_policy_rate_actual_reserve_creation(name,tmp_path):
    old=Scenario.from_file(Path(__file__).resolve().parents[1]/'scenarios'/f'{name}.json')
    c=replace(old,central_bank_enabled=True,central_bank_rate_bps=100,
              central_bank_operations=[dict(step=0,kind='currency_issue',household=0,cents=100),
                                       dict(step=0,kind='treasury_sweep_in',cents=1)])
    sim=Simulation(c);base=sim.state.initial_total_money
    issued=0
    for _ in range(3):
        p=sim.step(); b=sim.state.deposit_bridge
        rows=[r for r in p.metrics['central_bank_operations'] if r['kind']=='reserve_remuneration']
        assert len(rows)==c.deposit_bank_count
        amount=sum(r['reserve_before']//100 for r in rows)
        assert amount>0 and amount==sum(r['cents'] for r in rows)
        issued+=amount
        assert p.metrics['money_discrepancy_cents']==0
        assert sim.state.total_money()==base-1+issued
        assert b.issuer_remuneration()==issued
        assert b.central_bank().statement()['equity_minor']==-base-issued
        assert sum(d[1] for event in p.monetary_transactions for d in event['money_delta'])==amount-(_==0)
    path=tmp_path/'resume.npz';checkpoint_save(path,c,sim.state,sim.rng.bit_generator.state)
    cfg,state,rng=checkpoint_load(path);resumed=Simulation(cfg,state=state,rng_state=rng)
    p,q=sim.step(),resumed.step()
    assert p.metrics==q.metrics and p.monetary_transactions==q.monetary_transactions
    with pytest.raises((ValueError,AssertionError)):
        Simulation(replace(c,central_bank_rate_bps=101),state=sim.state)


def test_reserve_rate_bounds_and_zero_policy():
    from civitas.central_bank_policy import pay_reserves
    cb=book();l=cb.ledger
    for rate in [-1,10001,True,1.5]:
        before=l.to_dict()
        with pytest.raises(ValueError):pay_reserves(cb,'b',rate,step=1)
        assert before==l.to_dict()
    assert pay_reserves(cb,'b',0,step=1) is None
    ev=pay_reserves(cb,'b',100,step=1)
    assert ev.money_delta==(('CIV',12,0),)
    assert l.sector_book('b','CIV')['equity_minor']==12
    assert cb.statement()['equity_minor']==-1212
    before=l.to_dict()
    with pytest.raises(ValueError):pay_reserves(cb,'b',100,step=1)
    assert before==l.to_dict()
    assert MonetaryLedger.from_dict(l.to_dict()).to_dict()==l.to_dict()
    old=Scenario.from_file(Path(__file__).resolve().parents[1]/'scenarios'/'integrated_endogenous_deposits_v1.json')
    with pytest.raises(ValueError):replace(old,central_bank_rate_bps=0).validate()
    sim=Simulation(replace(old,central_bank_enabled=True,central_bank_rate_bps=0))
    p=sim.step()
    assert p.metrics['central_bank_operations'][0]['status']=='zero'
    assert sim.state.total_money()==sim.state.initial_total_money


def test_remuneration_export_and_history_omission(tmp_path):
    from civitas import sdk
    from civitas.central_bank_policy import audit_policy_history
    from types import SimpleNamespace
    old=Scenario.from_file(Path(__file__).resolve().parents[1]/'scenarios'/'integrated_two_bank_cross_credit_v1.json')
    c=replace(old,central_bank_enabled=True,central_bank_rate_bps=100)
    dest=tmp_path/'run';sdk.run(c,dest,steps=2)
    assert sdk.audit_run(dest)['exact_replay']
    sim=Simulation(c);sim.step();b=sim.state.deposit_bridge
    events=b.event_slice(0)
    forged=SimpleNamespace(network=b.network,event_slice=lambda _:events[:-1])
    with pytest.raises(AssertionError,match='missing positive'):
        audit_policy_history(forged,c,sim.state.step)
    from civitas.central_bank_policy import interest
    assert interest(99,100)==0 and interest(100,100)==1
    assert interest(2**63-1,10000)==2**63-1
