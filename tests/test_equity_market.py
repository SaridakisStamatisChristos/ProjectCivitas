from dataclasses import replace
from copy import deepcopy
import pytest
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.persistence import checkpoint_save,checkpoint_load


def base():return Scenario.from_file('scenarios/integrated_two_bank_cross_credit_v1.json')

def cfg():
    c=base();s=Simulation(c);owners=set(map(int,s.state.firm_owner_households[0]));old=min(owners);a,b=[i for i in range(len(s.state.household_cash)) if i not in owners][:2]
    p=dict(initial_quote_cents=100,max_quote_cents=5000,orders=[dict(step=0,kind='mark',firm_id=0,price_cents=120),dict(step=0,kind='primary',firm_id=0,buyer=a,price_cents=120),dict(step=1,kind='secondary',firm_id=0,buyer=b,seller=old,price_cents=120),dict(step=1,kind='secondary',firm_id=0,buyer=old,seller=old,price_cents=120),dict(step=1,kind='primary',firm_id=999,buyer=old,price_cents=120),dict(step=2,kind='mark',firm_id=0,price_cents=5000),dict(step=2,kind='primary',firm_id=0,buyer=old,price_cents=5000)])
    return replace(c,equity_market_policy=p),owners,old,a,b


def test_funded_primary_secondary_and_replay(tmp_path):
    c,owners,old,a,b=cfg();s=Simulation(c);base_money=s.state.total_money()
    p=s.step();assert p.metrics['equity_primary_subscription_cents']==120
    assert set(s.state.firm_owner_households[0])==owners|{a}
    # one new unit dilutes every original owner's fraction, while record
    # genesis identity and capitalization remain immutable.
    assert tuple(s.state.firm_registry.records[0].owners)==tuple(sorted(owners))
    p=s.step();assert p.metrics['equity_secondary_trade_cents']==120
    assert set(s.state.firm_owner_households[0])==(owners|{a,b})-{old}
    assert [r['reason'] for r in p.metrics['equity_market_events']]==[None,'missing_title','unknown_firm']
    path=tmp_path/'equity.npz';checkpoint_save(path,c,s.state,s.rng.bit_generator.state)
    config,state,rng=checkpoint_load(path);other=Simulation(config,state=state,rng_state=rng)
    p,q=s.step(),other.step();assert p.metrics==q.metrics and p.monetary_transactions==q.monetary_transactions
    assert p.metrics['equity_primary_subscription_cents']==0
    assert p.metrics['equity_market_events'][-1]['reason']=='liquidity'
    assert s.state.total_money()==base_money and p.metrics['money_discrepancy_cents']==0
    s.state.firm_registry.equity_history[1]['status']='rejected';s.state.firm_registry.equity_history[1]['reason']='liquidity'
    with pytest.raises(ValueError):s.state.validate_dimensions(c)


def test_quote_mark_no_cash_or_book_creation():
    c=base();p=dict(initial_quote_cents=100,max_quote_cents=1000,orders=[dict(step=0,kind='mark',firm_id=0,price_cents=500)])
    s=Simulation(replace(c,equity_market_policy=p));q=Simulation(replace(c,equity_market_policy={**p,'orders':[]}))
    a,b=s.step(),q.step();assert a.transactions==b.transactions and a.monetary_transactions==b.monetary_transactions
    assert a.metrics['equity_market']['quoted_equity_total']-b.metrics['equity_market']['quoted_equity_total']==400*len(s.state.firm_owner_households[0])
    assert a.book_balance_report==b.book_balance_report


def test_subscribed_equity_default_loses_paid_basis():
    import numpy as np
    from test_engine_interbank_funding import config as stress
    from civitas.finance import originate,CreditFlows
    from civitas.banking import BankConfig
    c=stress(True);s=Simulation(c);owners=set(map(int,s.state.firm_owner_households[0]));a=next(i for i in range(len(s.state.household_cash)) if i not in owners)
    c=replace(c,equity_market_policy=dict(initial_quote_cents=100,max_quote_cents=1000,orders=[dict(step=0,kind='primary',firm_id=0,buyer=a,price_cents=100)]));s=Simulation(c)
    p=s.step();assert p.metrics['equity_primary_subscription_cents']==100
    st=s.state;originate(st,0,40000,np.zeros_like(st.household_savings),CreditFlows.empty(st),rate_bps=0,term_periods=4,bank_config=BankConfig.from_dict(c.banking))
    st.transfer('firm',0,'household',0,int(st.firm_cash[0]),'wages')
    p=s.step();assert p.metrics['firm_liquidations']==1 and p.metrics['loan_defaults_cents']==40000
    assert p.metrics['equity_market']['cumulative_realized_gain_by_household'][a]==-100
    assert '0' not in p.metrics['equity_market']['quotes'] and p.metrics['money_discrepancy_cents']==0


def test_dividend_is_cash_not_mark():
    c=replace(base(),dividend_share=.5,equity_market_policy=dict(initial_quote_cents=100,max_quote_cents=1000,orders=[dict(step=0,kind='mark',firm_id=0,price_cents=500)]))
    s=Simulation(c);actual=[0]*len(s.state.household_cash)
    for _ in range(5):
        p=s.step()
        for t in p.transactions:
            if t['reason']=='dividend':actual[t['destination_id']]+=t['cents']
        assert p.metrics['equity_market']['cumulative_dividend_income_by_household']==actual
    assert sum(actual)>0
