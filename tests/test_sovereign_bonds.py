"""M7.3 domestic auctions, maturity coupon, default and legal ownership."""
from dataclasses import replace
from copy import deepcopy
import pytest
from civitas.engine import Simulation
from civitas.persistence import checkpoint_save,checkpoint_load
from civitas.world_genesis import state_fingerprint
from test_public_budget import config


def auction(step=0,face=1000,maturity=3,bids=None,**kw):
    return dict(kind='omo_auction',step=step,currency='CIV',face=face,maturity=maturity,max_coupon_bps=1000,bids=bids if bids is not None else [dict(bank_index=0,face=600,coupon_bps=500),dict(bank_index=1,face=800,coupon_bps=200),dict(bank_index=0,face=100,coupon_bps=1200)])|kw


def scenario(requests,**kw):
    return replace(config(),central_bank_enabled=True,central_bank_rate_bps=0,open_market_policy=dict(max_face_minor=10000,min_price_bps=8000,max_price_bps=12000,requests=requests),**kw)


def settled(m):return [r for r in m['central_bank_operations'] if r['status']=='settled']


def test_auction_priority_and_secondary_coupon_ownership(tmp_path):
    c=scenario([auction(),dict(kind='omo_buy',step=1,bank_index=1,face=800,source=0,source_bid=1,price_bps=10000),dict(kind='omo_sell',step=2,bank_index=0,face=800,source=1,price_bps=10000)])
    s=Simulation(c);p=s.step();rows=p.metrics['central_bank_operations'];assert [(r['bid_index'],r['face'],r['status']) for r in rows if r['kind']=='omo_issue']==[(1,800,'settled'),(0,200,'settled'),(2,0,'rejected')]
    assert s.state.deposit_bridge.market_book()['ombill:0:1']['coupon_bps']==200
    p=s.step();assert s.state.deposit_bridge.market_book()['ombill:1']['holder']=='issuer'
    p=s.step();assert s.state.deposit_bridge.market_book()['ombill:2']['holder']=='bank:0'
    path=tmp_path/'bond.npz';checkpoint_save(path,c,s.state,s.rng.bit_generator.state);cfg,state,rng=checkpoint_load(path);other=Simulation(cfg,state=state,rng_state=rng)
    p=s.step();m=p.metrics;assert m['public_cash_statement']['coupon_accrued']==26
    assert m['public_cash_statement']['interest_paid']==26 and m['public_cash_statement']['principal_redeemed']==974
    assert m['public_cash_statement']['closing_debt']==26
    assert s.state.deposit_bridge.market_book()['ombill:2']['face']==26
    q=other.step();assert p.metrics==q.metrics and p.monetary_transactions==q.monetary_transactions and state_fingerprint(s.state)==state_fingerprint(other.state)
    m=s.step().metrics;assert m['public_cash_statement']['closing_debt']==26 and m['public_cash_statement']['interest_paid']==0


def test_explicit_restructuring_and_failed_rollover():
    req=[auction(face=1000,maturity=2,bids=[dict(bank_index=0,face=1000,coupon_bps=1000)]),auction(step=2,face=1000,maturity=5,bids=[dict(bank_index=0,face=1000,coupon_bps=2000)]),dict(kind='omo_restructure',step=3,bank_index=1,source=0,source_bid=0,principal_writeoff=300,coupon_writeoff=0),dict(kind='omo_restructure',step=3,bank_index=0,source=0,source_bid=0,principal_writeoff=300,coupon_writeoff=100)]
    c=scenario(req,central_bank_operations=[dict(step=1,kind='treasury_sweep_out',cents=1000)])
    s=Simulation(c)
    for _ in range(2):s.step()
    m=s.step().metrics;assert m['public_cash_statement']['closing_debt']==1100 and m['public_cash_statement']['net_financing']==0
    rows=m['central_bank_operations'];assert any(r['kind']=='omo_issue' and r['status']=='rejected' for r in rows)
    m=s.step().metrics;assert m['public_cash_statement']['closing_debt']==700 and m['public_cash_statement']['principal_writeoff']==300 and m['public_cash_statement']['coupon_writeoff']==100
    assert [r['status'] for r in m['central_bank_operations'] if r['kind']=='omo_restructure']==['rejected','settled']
    assert m['money_discrepancy_cents']==m['loan_discrepancy_cents']==0


def test_currency_auction_contract_and_partial_title_rejection():
    c=scenario([auction(),dict(kind='omo_buy',step=1,bank_index=1,face=400,source=0,source_bid=1,price_bps=10000)])
    s=Simulation(c);s.step();m=s.step().metrics;assert any(r['kind']=='omo_buy' and r['status']=='rejected' for r in m['central_bank_operations'])
    for r in [auction(currency='USD'),auction(bids=[dict(bank_index=3,face=100,coupon_bps=100)]),auction(maturity=0)]:
        with pytest.raises(ValueError):scenario([r]).validate()


def test_direct_bank_market_and_unfilled_auction_observations():
    c=scenario([auction(face=1500,bids=[dict(bank_index=0,face=100,coupon_bps=500)]),dict(kind='omo_bank_trade',step=1,seller_bank_index=0,buyer_bank_index=1,face=100,source=0,source_bid=0,price_bps=9000),auction(step=2,face=100,bids=[],maturity=5)])
    s=Simulation(c);m=s.step().metrics
    assert m['sovereign_market']['auctions']==[dict(index=0,currency='CIV',offered=1500,bid_demand=100,allocated=100,unsold=1400,unfilled_bid_demand=0)]
    m=s.step().metrics;assert m['sovereign_market']['holders']['ombill:1']['holder']=='bank:1'
    assert m['public_cash_statement']['net_financing']==0
    m=s.step().metrics;assert m['sovereign_market']['auctions'][0]['unsold']==100
    m=s.step().metrics;assert m['sovereign_market']['overdue_principal']==5 and m['public_cash_statement']['interest_paid']==5
