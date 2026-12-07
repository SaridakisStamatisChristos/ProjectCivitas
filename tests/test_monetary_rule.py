from copy import deepcopy
from dataclasses import replace
from fractions import Fraction
from math import floor
import pytest
from civitas.engine import Simulation
from civitas.persistence import checkpoint_save,checkpoint_load
from test_market_rates import config

FIXED=dict(mode='fixed',floor_bps=0,cap_bps=500)
SCHEDULE=dict(mode='scheduled',floor_bps=0,cap_bps=500,schedule=[dict(step=2,rate_bps=500),dict(step=4,rate_bps=0)])
FEEDBACK=dict(mode='feedback',floor_bps=0,cap_bps=500,inflation_target_bps=100,output_target_minor=1000,inflation_gain_bps=1000,output_gain_bps=1000)

@pytest.mark.parametrize('name',['integrated_endogenous_deposits_v1','integrated_two_bank_cross_credit_v1'])
def test_schedule_prior_information_and_fixed_claims(name,tmp_path):
    c=config(name,credit_interest_bps=0,central_bank_rule=SCHEDULE)
    fixed=replace(c,central_bank_rule=FIXED)
    s=Simulation(c);control=Simulation(fixed)
    for i in range(2):
        p,q=s.step(),control.step()
        assert p.monetary_transactions==q.monetary_transactions
        assert p.metrics['market_lending_quotes']==q.metrics['market_lending_quotes']
    old={x['id']:x['rate_bps'] for x in s.state.deposit_bridge.ledger.positions() if x['id'].startswith('loan:')}
    path=tmp_path/'rule.npz';checkpoint_save(path,c,s.state,s.rng.bit_generator.state)
    cfg,state,rng=checkpoint_load(path);resumed=Simulation(cfg,state=state,rng_state=rng)
    for i,rate in [(2,500),(3,500),(4,0)]:
        p,q=s.step(),resumed.step();assert p.metrics==q.metrics and p.monetary_transactions==q.monetary_transactions
        assert p.metrics['monetary_policy_decision']['rate_bps']==rate
        assert all(r['rate_bps']==rate for r in p.metrics['central_bank_operations'] if r['kind']=='reserve_remuneration')
        assert p.metrics['money_discrepancy_cents']==0
    assert all(s.state.deposit_bridge.ledger.position(k)['rate_bps']==v for k,v in old.items())
    with pytest.raises((AssertionError,ValueError)):
        Simulation(replace(c,central_bank_rule=FIXED),state=s.state)


def test_feedback_lag_expectations_and_replay(tmp_path):
    from civitas import sdk
    c=config(central_bank_rule=FEEDBACK);s=Simulation(c)
    initial=sum(int(x) for x in s.state.prices);basket=initial;last=None
    for step in range(4):
        p=s.step();d=p.metrics['monetary_policy_decision']
        assert d['information_step']==(step-1 if step else None)
        if last:
            pi=floor(10000*Fraction(last['basket']-basket,basket));gap=floor(10000*Fraction(last['output']-1000,1000))
            assert d['expected_inflation_bps']==pi and d['output_gap_bps']==gap
            assert d['rate_bps']==min(500,max(0,100+(1000*(pi-100)+1000*gap)//10000))
            basket=last['basket']
        else:assert d['rate_bps']==100 and d['expected_inflation_bps'] is None
        last=deepcopy(s.state.deposit_bridge.policy_history[-1]);assert last['output']==p.metrics['macro_reference_net_output_cents']
        assert p.metrics['money_discrepancy_cents']==0
        # Returned observation and serialized book must not mutate live decisions.
        p.metrics['monetary_policy_decision']['rate_bps']=9999
        raw=s.state.deposit_bridge.to_dict();raw['policy_history'][-1]['basket']=1
        assert s.state.deposit_bridge.policy_history[-1]==last
    sdk.run(c,tmp_path/'feedback',steps=4);assert sdk.audit_run(tmp_path/'feedback')['exact_replay']
    s.state.deposit_bridge.policy_history[-1]['decision']['rate_bps']=9999
    with pytest.raises(ValueError,match='decision'):s.state.validate_dimensions(c)


def test_rule_bounds_and_disabled_serialization():
    c=config(central_bank_rule=FEEDBACK)
    for bad in [dict(FEEDBACK,output_target_minor=0),dict(FEEDBACK,cap_bps=3001),dict(FEEDBACK,floor_bps=101),dict(FEEDBACK,inflation_gain_bps=True),dict(SCHEDULE,schedule=[dict(step=2,rate_bps=500),dict(step=2,rate_bps=0)])]:
        with pytest.raises(ValueError):replace(c,central_bank_rule=bad).validate()
    assert 'central_bank_rule' not in replace(c,central_bank_rule=None).to_dict()
    assert 'policy_history' not in Simulation(replace(c,central_bank_rule=None)).state.deposit_bridge.to_dict()
