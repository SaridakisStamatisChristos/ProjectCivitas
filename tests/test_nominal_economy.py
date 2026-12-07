from dataclasses import replace
from fractions import Fraction
from types import SimpleNamespace
import pytest
from civitas.model import Scenario
from civitas.engine import Simulation
from civitas.persistence import checkpoint_save,checkpoint_load
from civitas.nominal_economy import quote,indices,opening_wages,opening_forecast,substitute


def config():
    c=Scenario.from_file('scenarios/integrated_two_bank_cross_credit_v1.json')
    return replace(c,quote_policy=dict(markup_bps=[1500]*6,stickiness_bps=[1000]*6,inventory_target_units=[5]*6,shortage_gain_bps=2500,inventory_gain_bps=1000,cost_pass_bps=3000,competition_bps=1000,max_change_bps=2000,cap_cents=5000),wage_policy=dict(floor_cents=1,cap_cents=1000,reservation_cents=10,reservation_skill_bps=1000,vacancy_gain_bps=2000,unemployment_gain_bps=1000,indexation_bps=5000,max_change_bps=2000,downward_rigidity_bps=5000),price_indices=dict(consumer_basket_units=[0,0,1],producer_basket_units=[1,1,1]),expectation_policy=dict(mode='adaptive',initial_bps=0,gain_bps=5000,cap_bps=3000,substitution_pairs=[],cost_expectation_bps=1000))


def test_quote_pressure_competition_and_bounds():
    p=config().quote_policy
    def q(**kw):
        a=dict(current=100,stock=0,sold=10,unmet=0,cost=0,produced=0,peer=None,p=p,f=0,floor_cents=1);a.update(kw);return quote(**a)
    assert q(unmet=100)>100>q(stock=100)
    assert q(peer=30)<q(peer=None)
    assert q(cost=10000,produced=1)==120
    assert q(cost=0,produced=1)==80
    assert q(current=1,stock=100)==1
    assert q(current=5000,unmet=100)==5000
    assert q(p=dict(p,stickiness_bps=[10000]*6),unmet=100)==100


def test_indices_exact_and_missing():
    c=config();events=[dict(kind='consumer_sale',firm=4,units=2,price_cents=400),dict(kind='manufacture',firm=0,units=2),dict(kind='manufacture',firm=2,units=1),dict(kind='manufacture',firm=4,units=2)]
    p=SimpleNamespace(physical_transactions=events,metrics=dict(employed=2,wages_cents=80,disposable_income_total_cents=100))
    prices=[60,60,80,80,200,200];r=indices(c,p,prices,[])
    assert r['cpi_ratio']==[5,4] and r['ppi_ratio']==[34,27]
    assert r['gross_output_deflator_ratio']==[30,23]
    assert r['real_wage_per_worker_cents']==32 and r['real_disposable_income_cents']==80
    p.physical_transactions=[];r=indices(c,p,prices,[dict(indices=r)])
    assert r['cpi_ratio'] is None and r['cpi_inflation_bps'] is None and r['gross_output_deflator_ratio'] is None


def test_wage_reservation_and_shock_lag():
    c=config();p=replace(c,wage_policy=dict(c.wage_policy,reservation_cents=100))
    s=Simulation(p);t=s.step();assert t.metrics['employed']==0 and t.metrics['wages_cents']==0
    assert sum(t.metrics['wage_market']['vacancies'])>0
    assert max(opening_wages(p,s.state.nominal_history))>=20
    c=replace(c,nominal_shocks=[dict(step=2,kind='wage',sector=2,value=40)])
    s=Simulation(c);control=Simulation(config())
    for i in range(2):assert s.step().metrics==control.step().metrics
    assert s.step().metrics['wage_market']['offers'][-2:]==[40,40]


def test_lagged_forecast_and_substitution():
    c=config();assert opening_forecast(c,[])==0
    assert opening_forecast(c,[dict(forecast=100,indices=dict(cpi_inflation_bps=900))])==500
    import numpy as np
    c=replace(c,price_indices=dict(c.price_indices,consumer_basket_units=[0,1,1]),expectation_policy=dict(c.expectation_policy,substitution_pairs=[dict(source=2,destination=1,discount_bps=1000)]))
    s=Simulation(c).state;s.inventory[2]=1;s.inventory[4]=1
    draws=[(np.array([False]*len(s.household_cash)),None,None) for _ in range(3)];draws[2][0][0]=True
    assert substitute(c,s,draws)==[dict(household=0,source=2,destination=1,source_quote=160,destination_quote=80)]
    assert draws[1][0][0] and not draws[2][0][0]


def test_full_replay_and_demand_schedule(tmp_path):
    c=replace(config(),nominal_shocks=[dict(step=2,kind='demand',sector=2,value=9000)])
    s=Simulation(c);control=Simulation(config())
    for _ in range(2):assert s.step().metrics==control.step().metrics
    path=tmp_path/'nominal.npz';checkpoint_save(path,c,s.state,s.rng.bit_generator.state)
    cfg,state,rng=checkpoint_load(path);other=Simulation(cfg,state=state,rng_state=rng)
    for _ in range(4):
        p,q=s.step(),other.step();assert p.metrics==q.metrics and p.transactions==q.transactions and p.monetary_transactions==q.monetary_transactions
        assert p.metrics['money_discrepancy_cents']==0
        assert all(v==0 for v in p.metrics['environment_discrepancies'].values())
    assert len(s.state.nominal_history)==6
    assert s.state.nominal_history[-1]['indices']['cpi_ratio'] is not None


def test_config_rejections():
    c=config()
    for bad in [replace(c,price_indices=dict(c.price_indices,consumer_basket_units=[0,0,0])),replace(c,nominal_shocks=[dict(step=0,kind='demand',sector=0,value=100)]),replace(c,wage_policy=dict(c.wage_policy,max_change_bps=True)),replace(c,quote_policy=dict(c.quote_policy,cap_cents=1))]:
        with pytest.raises(ValueError):bad.validate()
