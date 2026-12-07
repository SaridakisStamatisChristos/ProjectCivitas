"""M3.3 opening-information pricing; existing contracts remain fixed."""
from dataclasses import replace
from pathlib import Path
import pytest
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.balance_sheet import capture_book_snapshot
from civitas.market_rates import quote_rows,audit_rows
from civitas.persistence import checkpoint_save,checkpoint_load

ROOT=Path(__file__).resolve().parents[1]
POLICY=dict(reserve_target_bps=10000,liquidity_premium_bps=1200,loss_premium_bps=800,markup_bps=200,cap_bps=3000)


def config(name='integrated_two_bank_cross_credit_v1',**kwargs):
    c=Scenario.from_file(ROOT/'scenarios'/f'{name}.json')
    return replace(c,central_bank_enabled=True,central_bank_rate_bps=100,market_rate_policy=POLICY,**kwargs)


@pytest.mark.parametrize('name',['integrated_endogenous_deposits_v1','integrated_two_bank_cross_credit_v1'])
def test_live_origination_shock_and_restart(name,tmp_path):
    c=config(name,credit_interest_bps=100,credit_rate_shock_step=2,credit_rate_shock_bps=500)
    sim=Simulation(c);sim.step();p=sim.step();s=sim.state
    first={x['contract_id']:x['rate_bps'] for x in p.financial_transactions if x['kind']=='originate'}
    assert first and set(first.values())=={100+200//c.deposit_bank_count}
    path=tmp_path/'rate.npz';checkpoint_save(path,c,s,sim.rng.bit_generator.state)
    cfg,state,rng=checkpoint_load(path);other=Simulation(cfg,state=state,rng_state=rng)
    p,q=sim.step(),other.step();assert p.metrics==q.metrics and p.monetary_transactions==q.monetary_transactions
    new={x['contract_id']:x['rate_bps'] for x in p.financial_transactions if x['kind']=='originate'}
    assert new and all(x>=500+200//c.deposit_bank_count for x in new.values())
    for i,rate in first.items():assert s.deposit_bridge.ledger.position(f'loan:{i}')['rate_bps']==rate
    assert p.metrics['money_discrepancy_cents']==0


def test_reserve_shortage_and_loss_premiums():
    import numpy as np
    from civitas.finance import originate,CreditFlows
    from civitas.banking import BankConfig
    c=config('integrated_endogenous_deposits_v1',credit_interest_bps=100,loan_loss_provision_bps=2500)
    c=replace(c,banking={**c.banking,'reserve_bps':0,'capital_bps':0})
    sim=Simulation(c);s=sim.state
    before=quote_rows(s,c)['bank'];assert before['reserve_shortfall']==0
    originate(s,0,50000,np.zeros_like(s.household_savings),CreditFlows.empty(s),rate_bps=100,term_periods=4,bank_config=BankConfig.from_dict(c.banking))
    after=quote_rows(s,c)['bank'];assert after['reserve_shortfall']>0 and after['liquidity_spread_bps']>0
    assert after['rate_bps']>before['rate_bps']
    assert quote_rows(s,c)==audit_rows(capture_book_snapshot(s,c),c)
    # Existing legal rate remains unchanged despite the reserve shortage.
    assert s.deposit_bridge.ledger.position('loan:0')['rate_bps']==100
    p=sim.step();assert p.metrics['market_lending_quotes']['bank']==after
    quotes=quote_rows(s,c);assert quotes==audit_rows(capture_book_snapshot(s,c),c)
    assert quotes['bank']['allowance']>0 and quotes['bank']['risk_spread_bps']>0


def test_rate_boundaries_and_legacy_serialization():
    c=config(credit_interest_bps=100)
    for override in ({'cap_bps':99},{'reserve_target_bps':True},{'markup_bps':10001},{'loss_premium_bps':-1},{'liquidity_premium_bps':1.5}):
        with pytest.raises(ValueError):replace(c,market_rate_policy={**POLICY,**override}).validate()
    with pytest.raises(ValueError):replace(c,central_bank_enabled=False).validate()
    capped=replace(c,market_rate_policy={**POLICY,'cap_bps':100})
    assert all(r['rate_bps']==100 for r in quote_rows(Simulation(capped).state,capped).values())
    assert 'market_rate_policy' not in replace(c,market_rate_policy=None).to_dict()
