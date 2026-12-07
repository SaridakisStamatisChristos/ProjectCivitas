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
