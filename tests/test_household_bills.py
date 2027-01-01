from dataclasses import replace
import pytest
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.persistence import checkpoint_save,checkpoint_load
from civitas.household_bills import ISSUE,TRADE,REDEEM


def config(bank_count=2,**kw):
    c=Scenario.from_file('scenarios/integrated_two_bank_cross_credit_v1.json')
    orders=[dict(step=0,kind=ISSUE,buyer=0,face=1000,maturity=3),dict(step=1,kind=TRADE,buyer=1,seller=0,source=0,face=500,price_bps=9000),dict(step=1,kind=TRADE,buyer=2,seller=0,source=0,face=600,price_bps=10000)]
    return replace(c,deposit_bank_count=bank_count,deposit_cross_bank_credit=bank_count>1,deposit_cross_bank_savings=bank_count>1,central_bank_enabled=True,open_market_policy=dict(max_face_minor=40000,min_price_bps=8000,max_price_bps=12000,requests=orders),**kw)


@pytest.mark.parametrize('count',[1,2])
def test_funded_household_bill_trade_and_redemption(count,tmp_path):
    c=config(count);s=Simulation(c);base=s.state.total_money();a=s.step()
    r=a.metrics['central_bank_operations'][0];assert r['status']=='settled' and r['cash']==1000
    assert a.metrics['base_money_cents']==base-1000
    assert a.metrics['household_bill_market']['face_by_household'][0]==1000
    b=s.step();rows=b.metrics['central_bank_operations'];assert [r['status'] for r in rows]==['settled','rejected']
    assert rows[0]['cash']==450
    obs=b.metrics['household_bill_market'];assert obs['face_by_household'][:2]==[500,500]
    assert obs['cumulative_realized_gain_by_household'][:2]==[-50,0]
    assert obs['unrealized_gain_by_household'][:2]==[-50,0]
    assert b.metrics['base_money_cents']==base-1000
    event=next(e for e in b.monetary_transactions if e['kind']==TRADE);assert not event['money_delta']
    path=tmp_path/'bill.npz';checkpoint_save(path,c,s.state,s.rng.bit_generator.state)
    cfg,state,rng=checkpoint_load(path);other=Simulation(cfg,state=state,rng_state=rng)
    for _ in range(2):
        p,q=s.step(),other.step();assert p.metrics==q.metrics and p.monetary_transactions==q.monetary_transactions
    assert sum(r['cash'] for r in p.metrics['central_bank_operations'] if r['kind']==REDEEM)==1000
    assert p.metrics['base_money_cents']==base and not s.state.deposit_bridge.market_book()
    assert p.metrics['household_bill_market']['cumulative_realized_gain_by_household'][:2]==[-50,50]
    assert p.metrics['money_discrepancy_cents']==0


def test_unfunded_maturity_retains_claim_and_tampered_policy_rejected():
    c=config(central_bank_operations=[dict(step=2,kind='treasury_sweep_out',cents=900)])
    s=Simulation(c)
    for _ in range(4):p=s.step()
    obs=p.metrics['household_bill_market'];assert sum(obs['overdue_face_by_household'])==900
    assert sum(obs['face_by_household'])==900 and p.metrics['money_discrepancy_cents']==0
    with pytest.raises((AssertionError,ValueError)):
        Simulation(replace(c,open_market_policy={**c.open_market_policy,'requests':[]}),state=s.state)


def test_currency_portfolio_and_bill_ownership_coexist(tmp_path):
    from test_portfolio_investment import POLICY
    c=config(household_savings_rate=0,savings_essential_sector='final',portfolio_policy={**POLICY,'currency_target_bps':1000,'currency_trade_cap_cents':100})
    s=Simulation(c);p=s.step();notes=s.state.deposit_bridge.household_notes(len(s.state.household_cash))
    assert sum(notes)==6000 and p.metrics['household_bill_market']['face_by_household'][0]==1000
    assert p.metrics['money_discrepancy_cents']==0
    path=tmp_path/'portfolio.npz';checkpoint_save(path,c,s.state,s.rng.bit_generator.state)
    cfg,state,rng=checkpoint_load(path);other=Simulation(cfg,state=state,rng_state=rng)
    a,b=s.step(),other.step();assert a.metrics==b.metrics and a.monetary_transactions==b.monetary_transactions
    with pytest.raises((AssertionError,ValueError)):
        Simulation(replace(c,portfolio_policy={**c.portfolio_policy,'currency_target_bps':0}),state=s.state)
    from civitas.portfolio import note_orders
    # Liquidity floor dominates the desired notes target. This does not
    # imply a new reserve source; redemption removes existing note liability.
    x=replace(c,household_liquidity_floor_cents=500)
    assert note_orders(x,2,[10],[300],{'bank':0})==[dict(step=2,kind='currency_redemption',household=0,cents=100)]
