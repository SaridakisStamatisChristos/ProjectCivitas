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


def test_index_quantity_and_substitution_invariance():
    c=config();c=replace(c,price_indices=dict(consumer_basket_units=[0,1,1],producer_basket_units=[1,1,1]))
    prices=[30,30,80,80,160,160]
    def measure(a,b,prices,history):
        events=[dict(kind='consumer_sale',firm=f,units=n,price_cents=n*prices[f]) for f,n in [(2,a),(4,b)] if n]
        events += [dict(kind='manufacture',firm=f,units=n) for f,n in [(0,2),(2,a),(4,b)] if n]
        p=SimpleNamespace(physical_transactions=events,metrics=dict(employed=2,wages_cents=80,disposable_income_total_cents=100))
        return indices(c,p,prices,history)
    a=measure(1,9,prices,[]);b=measure(9,1,prices,[dict(indices=a)])
    for key in ('cpi','ppi','gross_output_deflator'):
        assert a[key+'_ratio']==b[key+'_ratio']==[1,1]
        assert b[key+'_inflation_bps']==0
    d=measure(9,1,[60,60,160,160,320,320],[dict(indices=b)])
    assert d['cpi_ratio']==[2,1] and d['cpi_inflation_bps']==10000
    assert d['real_wage_per_worker_cents']==20
    e=measure(9,0,prices,[dict(indices=d)])
    assert e['cpi_missing_sectors']==[2] and e['cpi_inflation_bps'] is None


def test_live_substitution_and_historical_index_tamper(tmp_path):
    from copy import deepcopy
    c=config();c=replace(c,price_indices=dict(c.price_indices,consumer_basket_units=[0,1,1]),expectation_policy=dict(c.expectation_policy,substitution_pairs=[dict(source=2,destination=1,discount_bps=1000)]))
    s=Simulation(c);s.step();p=s.step()
    assert p.metrics['nominal_expectations']['substitutions']
    assert p.metrics['consumption_by_sector']['part']>0
    assert p.metrics['price_indices']['cpi_ratio'] is None
    assert 2 in p.metrics['price_indices']['cpi_missing_sectors']
    path=tmp_path/'substitute.npz';checkpoint_save(path,c,s.state,s.rng.bit_generator.state)
    cfg,state,rng=checkpoint_load(path);other=Simulation(cfg,state=state,rng_state=rng)
    p,q=s.step(),other.step();assert p.metrics==q.metrics and p.monetary_transactions==q.monetary_transactions
    corrupt=deepcopy(s.state);corrupt.nominal_history[1]['indices']['cpi_ratio']=[1,1]
    with pytest.raises(ValueError,match='historical index'):corrupt.validate_dimensions(c)


def test_nominal_contract_real_valuation_is_not_payment():
    from civitas.nominal_index_audit import real_contracts
    p=SimpleNamespace(metrics=dict(firm_loan_liabilities_cents=1200,firm_interest_liabilities_cents=60,price_indices=dict(cpi_ratio=[1,1])))
    a=real_contracts(config(),p,[]);p.metrics['price_indices']['cpi_ratio']=[3,2];b=real_contracts(config(),p,[])
    assert a['nominal_loan_claims_cents']==b['nominal_loan_claims_cents']==1260
    assert a['reference_purchasing_power_cents']==1260 and b['reference_purchasing_power_cents']==840
    assert p.metrics['firm_loan_liabilities_cents']==1200


def test_live_fixed_debt_and_real_purchasing_power():
    c=replace(config(),credit_repayment_fraction=0,credit_term_periods=12,credit_interest_bps=100)
    s=Simulation(c);observations=[];contracts={}
    for _ in range(6):
        p=s.step();m=p.metrics
        for row in s.state.deposit_bridge.ledger.positions():
            if row['id'].startswith('loan:'):
                assert contracts.setdefault(row['id'],row['rate_bps'])==row['rate_bps']==100
        if m['price_indices']['cpi_ratio']:
            r=m['real_debt_observation'];assert r['nominal_loan_claims_cents']>0
            assert r['reference_purchasing_power_cents']==int(Fraction(r['nominal_loan_claims_cents'])/Fraction(*r['cpi_ratio']))
            observations.append(r)
    assert observations[-1]['nominal_loan_claims_cents']>observations[0]['nominal_loan_claims_cents']
    assert observations[-1]['reference_purchasing_power_cents']<observations[0]['reference_purchasing_power_cents']
