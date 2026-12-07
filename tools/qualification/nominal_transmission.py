"""M4.5: matched dated demand, wage, supply and monetary shocks."""
import argparse
from dataclasses import replace
from pathlib import Path
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.persistence import config_digest
from civitas.experiments import atomic_json
from tools.qualification.monetary_transmission import cases as monetary_cases

STEPS=7
SHOCK=2
SEEDS=(7,13,29)


def cases(seed):
    c=next(c for label,c in monetary_cases(seed) if label=='neutral')
    n=len(c.sectors)*c.firms_per_sector
    c=replace(c,steps=STEPS,quote_policy=dict(markup_bps=[1500]*n,stickiness_bps=[1000]*n,inventory_target_units=[5]*n,shortage_gain_bps=2500,inventory_gain_bps=1000,cost_pass_bps=3000,competition_bps=1000,max_change_bps=2000,cap_cents=5000),wage_policy=dict(floor_cents=1,cap_cents=1000,reservation_cents=10,reservation_skill_bps=1000,vacancy_gain_bps=2000,unemployment_gain_bps=1000,indexation_bps=5000,max_change_bps=2000,downward_rigidity_bps=5000),price_indices=dict(consumer_basket_units=[0,0,1],producer_basket_units=[1,1,1]),expectation_policy=dict(mode='adaptive',initial_bps=0,gain_bps=5000,cap_bps=3000,substitution_pairs=[],cost_expectation_bps=1000))
    yield 'control',c
    yield 'demand',replace(c,nominal_shocks=[dict(step=SHOCK,kind='demand',sector=2,value=9000)])
    yield 'wage',replace(c,nominal_shocks=[dict(step=SHOCK,kind='wage',sector=2,value=40)])
    yield 'supply',replace(c,automation_shock_step=SHOCK,automation_shock_increase=.4)
    yield 'monetary',replace(c,central_bank_rule=dict(mode='scheduled',floor_bps=0,cap_bps=500,schedule=[dict(step=SHOCK,rate_bps=500)]))


def run(c):
    s=Simulation(c);rows=[]
    for i in range(STEPS):
        p=s.step();m=p.metrics
        assert m['money_discrepancy_cents']==0 and all(v==0 for v in m['environment_discrepancies'].values())
        rows.append(dict(step=i,quotes=list(map(int,s.state.prices)),offers=m['wage_market']['offers'],vacancies=m['wage_market']['vacancies'],forecast=m['nominal_expectations']['forecast_bps'],indices=m['price_indices'],output=m['macro_reference_net_output_cents'],employment=m['employment_rate'],wages=m['wages_cents'],base=m['base_money_cents'],rate=m['monetary_policy_decision']['rate_bps'],credit=m['bank_loan_origination_cents'],investment=m['capital_added_units']))
    return dict(config_sha256=config_digest(c),scenario=c.to_dict(),trajectory=rows)


def qualify(seeds):
    observations={}
    for seed in seeds:
        group={name:run(c) for name,c in cases(seed)}
        for name,record in group.items():assert record['trajectory'][:SHOCK]==group['control']['trajectory'][:SHOCK],(seed,name)
        assert group['wage']['trajectory'][SHOCK]['offers'][-2:]==[40,40]
        assert group['monetary']['trajectory'][SHOCK]['rate']==500
        observations[str(seed)]=group
    return dict(status='PASS',seeds=list(seeds),shock_step=SHOCK,periods=STEPS,observations=observations,limitations='Synthetic model with unit-value CPI/PPI proxies; missing basket goods yield undefined indices. Supply intervention raises automation productivity. No target sign or calibration claim.')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);p.add_argument('--seeds',type=int,nargs='+',default=list(SEEDS));a=p.parse_args();atomic_json(a.output,qualify(a.seeds))
