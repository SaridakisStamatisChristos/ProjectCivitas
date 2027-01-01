from collections import Counter
from copy import deepcopy
from dataclasses import replace
from fractions import Fraction
import pytest
from civitas.business_cycle import plan
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.persistence import checkpoint_save, checkpoint_load
from civitas.world_genesis import state_fingerprint


def config(seed=7,base=None):
    c=base if base is not None else Scenario.from_file('scenarios/integrated_two_bank_cross_credit_v1.json')
    n=len(c.sectors)*c.firms_per_sector
    return replace(c,seed=seed,capital_investment_budget_share=.1,
      investment_policy={'min_sales_bps':0,'max_credit_rate_bps':10000,'require_operating_surplus':False},
      business_cycle_policy={'schema_version':1,'expectation_gain_bps':[5000 if f%2==0 else 10000 for f in range(n)],
      'inventory_buffer_bps':[10000]*n,'max_new_workers':[20]*n,'investment_lag_periods':2,'forecast_cap_units':100})


def test_integer_inventory_and_lagged_contract():
    p=config().business_cycle_policy
    row=plan(p,[],0,0,100000,15,30,100)
    assert row['forecast']==100000 and row['inventory_target']==20 and row['desired_output']==5
    assert row['planned_output']==5 and row['investment_output']==0 and row['worker_ceiling']==20
    old={**row,'sales':2,'unmet':0,'hired':3}
    new=plan(p,[{'0':old}],0,0,999999,12,30,100)
    assert new['forecast']==60000 and new['inventory_target']==12 and new['planned_output']==0
    assert new['worker_ceiling']==23 and new['investment_output']==0
    later=plan(p,[{'0':old},{'0':{**new,'sales':0,'unmet':0,'hired':0}}],0,0,123,0,1,100)
    assert later['forecast']==30000 and later['investment_output']==5 and later['planned_output']==1
    new_legal=plan(p,[{'0':old},{'0':{**old,'sales':99}}],0,42,25000,0,0,100)
    assert new_legal['forecast']==25000 and new_legal['investment_output']==0
    assert new_legal['worker_ceiling']==20


@pytest.mark.parametrize('seed',[7,13,29])
def test_actual_cycle_causality_and_restart(seed,tmp_path):
    c=config(seed);s=Simulation(c);history=[];output=[];hires=[];additions=[]
    for t in range(10):
        cap=list(map(int,s.state.firm_capital));stock=list(map(int,s.state.inventory))
        p=s.step();m=p.metrics;rows=m['business_cycle_plans']
        assert m['money_discrepancy_cents']==m['goods_discrepancy_units']==m['loan_discrepancy_cents']==0
        assert not any(m['environment_discrepancies'].values())
        produced=Counter();sales=Counter();dep=Counter();capital_bought=Counter()
        for e in p.physical_transactions:
            if e['kind']=='manufacture':produced[e['firm']]+=e['units']
            elif e['kind']=='consumer_sale':sales[e['firm']]+=e['units']
            elif e['kind'] in ('input_dispatch','intermediate_use'):sales[e['supplier']]+=e['units']
            elif e['kind']=='convert_capital':
                capital_bought[e['buyer']]+=e['units']
                if e['buyer']!=e['supplier']:sales[e['supplier']]+=e['units']
            elif e['kind']=='depreciate':dep[e['firm']]+=e['units']
        unmet=Counter(e['firm'] for e in m['business_cycle_funded_unmet'])
        for key,r in rows.items():
            f=int(key)
            assert r['inventory']==stock[f] and r['capacity']==(cap[f]-dep[f])*c.capital_output_per_unit
            assert r['production']==produced[f] and r['sales']==sales[f] and r['unmet']==unmet[f]
            assert r['hired']==int((s.state.last_employment==f).sum())
            assert r['utilization']==([produced[f],r['capacity']] if r['capacity'] else None)
            assert r['production']<=r['planned_output']<=r['capacity']
            if t:
                prev=history[-1][key];gain=Fraction(c.business_cycle_policy['expectation_gain_bps'][f],10000)
                forecast=min(1000000,int((1-gain)*prev['forecast']+gain*10000*(prev['sales']+prev['unmet'])))
                assert r['forecast']==forecast
            lag=history[t-2][key]['desired_output'] if t>=2 else 0
            assert r['investment_output']==lag==m['investment_plans'][key]['expected_output']
            assert capital_bought[f]==m['investment_plans'][key]['acquired_units']
        history.append(rows);output.append(m['production_units']);hires.append(m['employed']);additions.append(m['capital_added_units'])
        if t==4:
            path=tmp_path/'cycle.npz';checkpoint_save(path,c,s.state,s.rng.bit_generator.state)
            cfg,state,rng=checkpoint_load(path);other=Simulation(cfg,state=state,rng_state=rng)
        elif t>4:
            q=other.step();assert p.metrics==q.metrics and p.monetary_transactions==q.monetary_transactions
            assert p.physical_transactions==q.physical_transactions
            assert state_fingerprint(s.state)==state_fingerprint(other.state)
    assert any(b<a for a,b in zip(output,output[1:])) and any(b>a for a,b in zip(output,output[1:]))
    assert any(b<a for a,b in zip(hires,hires[1:]))
    assert additions[:2]==[0,0] and sum(additions[2:])>0
    assert any(r['desired_output']==0 and r['inventory']>=r['inventory_target']>0 for h in history[1:] for r in h.values())


def test_no_demand_no_artificial_cycles_and_invalid_history():
    c=config();c=replace(c,sectors=tuple(replace(x,demand_probability=0) for x in c.sectors))
    s=Simulation(c)
    for _ in range(4):
        p=s.step();assert p.metrics['production_units']==p.metrics['employed']==p.metrics['capital_added_units']==0
    bad=deepcopy(s.state);bad.business_cycle_history[-1]['0']['forecast']+=1
    with pytest.raises(ValueError):bad.validate_dimensions(c)
    for k,v in [('schema_version',True),('investment_lag_periods',0),('expectation_gain_bps',[1]),('forecast_cap_units',2**63)]:
        with pytest.raises(ValueError):replace(c,business_cycle_policy={**c.business_cycle_policy,k:v}).validate()
    assert 'business_cycle_policy' not in replace(c,business_cycle_policy=None).to_dict()


def test_reserve_starved_debt_service_and_payroll_reproducer():
    from tools.qualification.monetary_transmission import cases
    base=replace(next(c for name,c in cases(7) if name=='liquidity-crisis'),deposit_funding=None)
    s=Simulation(config(base=base));pending=0
    for _ in range(12):
        p=s.step();m=p.metrics;pending+=m['bank_pending_payment_cents']
        assert m['money_discrepancy_cents']==m['goods_discrepancy_units']==m['loan_discrepancy_cents']==0
        assert not any(m['environment_discrepancies'].values()) and m.get('bank_interbank_funding_cents',0)==0
    assert pending>0
