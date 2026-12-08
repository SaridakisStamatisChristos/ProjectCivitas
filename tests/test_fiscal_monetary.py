from dataclasses import replace
import pytest
from civitas.engine import Simulation
from civitas.persistence import checkpoint_load,checkpoint_save
from test_sovereign_bonds import auction,scenario


def regime(mode='independent_market_finance',**kw):return dict(schema_version=1,mode=mode,primary_financing='market_only',facilities_permitted=False)|kw


def test_matched_secondary_support_and_public_sector_elimination(tmp_path):
    c=scenario([auction(face=1000,bids=[dict(bank_index=0,face=1000,coupon_bps=1000)]),dict(kind='omo_buy',step=1,bank_index=0,face=1000,source=0,source_bid=0,price_bps=10000)],central_bank_operations=[dict(step=1,kind='treasury_sweep_out',cents=500)])
    a,b=Simulation(replace(c,fiscal_monetary_regime=regime())),Simulation(replace(c,fiscal_monetary_regime=regime('secondary_market_support')))
    x,y=a.step(),b.step();assert x.monetary_transactions==y.monetary_transactions
    x,y=a.step(),b.step();ar,br=[p.metrics['fiscal_monetary_regime'] for p in (x,y)]
    assert ar['blocked_secondary_requests']==1 and ar['secondary_issuer_purchases']==0
    assert br['blocked_secondary_requests']==0 and br['secondary_issuer_purchases']==1000
    assert ar['closing']['gross_treasury_debt']==br['closing']['gross_treasury_debt']==1000
    assert ar['closing']['treasury_debt_outside_public_sector']==1000 and br['closing']['treasury_debt_outside_public_sector']==0
    assert ar['closing']['liabilities']==br['closing']['liabilities'] and ar['closing']['equity']==br['closing']['equity']
    assert br['closing']['issuer_internal_treasury_account']==500 and br['closing']['issuer_internal_treasury_claim']==1000
    for s in (a,b):
        path=tmp_path/'regime.npz';checkpoint_save(path,s.scenario,s.state,s.rng.bit_generator.state);cfg,state,rng=checkpoint_load(path);other=Simulation(cfg,state=state,rng_state=rng)
        for _ in range(3):
            x,y=s.step(),other.step();assert x.metrics==y.metrics and x.monetary_transactions==y.monetary_transactions
    assert a.state.deposit_bridge.market_book()['ombill:0:0']['face']==600
    assert b.state.deposit_bridge.market_book()['ombill:1']['face']==600


def test_regime_validation_and_zero_denominators():
    c=scenario([auction(bids=[])])
    for r in (regime(primary_financing='unfunded'),regime('forced_rescue'),regime(facilities_permitted=1)):
        with pytest.raises(ValueError):replace(c,fiscal_monetary_regime=r).validate()
    c=replace(c,fiscal_monetary_regime=regime(),sectors=tuple(replace(x,demand_probability=0) for x in c.sectors))
    m=Simulation(c).step().metrics;assert m['fiscal_monetary_regime']['indicators']['debt_to_period_reference_output'] is None
    assert m['fiscal_monetary_regime']['indicators']['interest_to_period_primary_receipts'] is None


def test_legacy_zero_coupon_overdue_is_not_hidden():
    c=scenario([dict(kind='omo_issue',step=0,bank_index=0,face=1000,maturity=2)],central_bank_operations=[dict(step=1,kind='treasury_sweep_out',cents=1000)],fiscal_monetary_regime=regime())
    s=Simulation(c)
    for _ in range(3):m=s.step().metrics
    assert m['fiscal_monetary_regime']['indicators']['overdue_principal']==1000
