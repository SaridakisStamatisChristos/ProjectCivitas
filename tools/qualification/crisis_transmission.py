"""M6.4–M6.5 matched synthetic crises, actual financing, and survival.

No forced sign or recovery. Horizons and seeds are model periods, not
calibrated calendar years or empirical probabilities.
"""
import argparse
from dataclasses import replace
from pathlib import Path
from statistics import median
from civitas.engine import Simulation
from civitas.experiments import atomic_json
from civitas.persistence import config_digest
from civitas.model import Scenario

ROOT=Path(__file__).resolve().parents[2]
SEEDS=(7,13,29)
STEPS=24
SHOCK=3


def cases(seed,steps=STEPS):
    c=Scenario.from_file(ROOT/'scenarios/integrated_two_bank_cross_credit_v1.json')
    n=len(c.sectors)*c.firms_per_sector
    c=replace(c,seed=seed,steps=steps,credit_interest_bps=0,credit_repayment_fraction=.15,
              central_bank_enabled=True,central_bank_rate_bps=0,
              firm_reentry_enabled=True,firm_reentry_contribution_cents=600,
              deposit_resolution=dict(protected_cap_minor=100000,protection_budget_minor=0),
              contagion_resolution_rounds=4,crisis_protocol=dict(schema_version=1,supply_caps=[]),
              business_cycle_policy=dict(schema_version=1,expectation_gain_bps=[5000 if f%2==0 else 10000 for f in range(n)],
                 inventory_buffer_bps=[10000]*n,max_new_workers=[20]*n,investment_lag_periods=2,forecast_cap_units=100),
              capital_investment_budget_share=.1,investment_policy=dict(min_sales_bps=0,max_credit_rate_bps=10000,require_operating_surplus=False),
              loan_valuation_marks=[])
    yield 'control',c
    crisis=replace(c,deposit_run=dict(step=SHOCK,bank_index=0,share_bps=10000),
              open_market_policy=dict(max_face_minor=90000,min_price_bps=8000,max_price_bps=12000,
                          requests=[dict(step=SHOCK-1,kind='omo_issue',bank_index=0,face=90000,maturity=steps+1)]),
              credit_rate_shock_step=SHOCK,credit_rate_shock_bps=200,
              nominal_shocks=[dict(step=SHOCK,kind='demand',sector=2,value=2000),dict(step=8,kind='demand',sector=2,value=6000)],
              loan_valuation_marks=[dict(step=SHOCK,loan_id=0,haircut_bps=5000)],
              crisis_protocol=dict(schema_version=1,supply_caps=[dict(step=4,sector=0,max_units_per_firm=0),dict(step=8,sector=0,max_units_per_firm=100)]))
    yield 'crisis-no-support',crisis
    yield 'crisis-funded',replace(crisis,deposit_funding=dict(max_outstanding_minor=150000,term_periods=5,rate_bps=100))
    yield 'persistent-collapse',replace(crisis,crisis_protocol=dict(schema_version=1,
                supply_caps=[dict(step=4,sector=k,max_units_per_firm=0) for k in range(len(c.sectors))]))


def run(c):
    s=Simulation(c);trajectory=[];peak=0;initial_ids=set(s.state.firm_registry.active_ids)
    for i in range(c.steps):
        p=s.step();m=p.metrics
        assert all(m[k]==0 for k in ('money_discrepancy_cents','goods_discrepancy_units','loan_discrepancy_cents','resource_discrepancy_units'))
        assert all(v==0 for v in m['environment_discrepancies'].values())
        output=m['macro_reference_net_output_cents'];peak=max(peak,output)
        reg=s.state.firm_registry;active=[x for x in reg.active_ids if x is not None]
        graph=m['financial_network'];flows=m['crisis_protocol']['interventions']
        trajectory.append(dict(step=i,output=output,production=m['production_units'],consumption=m['consumption_units'],
            employment=m['employed'],labor_force=m['labor_force'],unemployment=m['labor_force']-m['employed'],
            drawdown_minor=peak-output,peak_minor=peak,active_legal_ids=active,genesis_survivors=len(initial_ids.intersection(active)),
            legal_births=sum(e['kind']=='identity_open' for e in p.firm_identity_transactions),
            legal_deaths=sum(e['kind']=='identity_close' for e in p.firm_identity_transactions),
            defaults=m['loan_defaults_cents'],job_losses=m.get('bankruptcy_job_losses',0),
            deposit_losses=m['bank_deposit_haircuts_cents'],pending=m['bank_pending_payment_cents'],
            insolvent=graph['unresolved_insolvent'],gross_liquidity_gaps={b:r['gross_liquidity_gap'] for b,r in graph['banks'].items()},
            resource=m['resource_stock'],base=m['base_money_cents'],broad=m['broad_money_cents'],
            income=m['disposable_income_total_cents'],household_liquid=[int(a)+int(b) for a,b in zip(s.state.household_cash,s.state.household_savings)],
            shocks=m['crisis_protocol']['shocks'],interventions=flows,
            bank_resolution_events=[r for r in p.bank_transactions if r['kind']=='bank_resolution'],
            financial_default_events=[r for r in p.financial_transactions if r['kind'].endswith('_default')]))
    lives=[dict(legal_id=r.firm_id,opened=r.opened_step,closed=r.closed_step,
                observed_duration=(r.closed_step if r.closed_step is not None else c.steps)-r.opened_step,
                right_censored=r.closed_step is None) for r in s.state.firm_registry.records]
    return dict(config_sha256=config_digest(c),scenario=c.to_dict(),trajectory=trajectory,lives=lives,
        summary=dict(total_output=sum(r['output'] for r in trajectory),max_drawdown=max(r['drawdown_minor'] for r in trajectory),
                     final_unemployment=trajectory[-1]['unemployment'],final_genesis_survivors=trajectory[-1]['genesis_survivors'],
                     final_pending=trajectory[-1]['pending'],total_defaults=sum(r['defaults'] for r in trajectory),
                     total_deposit_losses=sum(r['deposit_losses'] for r in trajectory),
                     total_funded_interbank=sum(r['interventions']['funded_interbank'] for r in trajectory),
                     total_protection_paid=sum(r['interventions']['protection_paid'] for r in trajectory),
                     total_issuer_losses=sum(r['interventions']['issuer_loss'] for r in trajectory)))


def compare(group):
    no,yes=group['crisis-no-support'],group['crisis-funded']
    assert no['trajectory'][:SHOCK]==yes['trajectory'][:SHOCK]
    for name in ('crisis-no-support','crisis-funded','persistent-collapse'):
        assert group[name]['trajectory'][:SHOCK-1]==group['control']['trajectory'][:SHOCK-1]
        assert any(r['shocks'] for r in group[name]['trajectory'])
    assert all(r['production']==0 and r['employment']==0 for r in group['persistent-collapse']['trajectory'][4:])
    assert no['summary']['total_funded_interbank']==0
    delta=[a-b for a,b in zip(yes['trajectory'][-1]['household_liquid'],no['trajectory'][-1]['household_liquid'],strict=True)]
    return dict(paired_summary_deltas={k:yes['summary'][k]-v for k,v in no['summary'].items()},
                household_liquid_delta_by_id=delta,households_higher=sum(n>0 for n in delta),
                households_lower=sum(n<0 for n in delta),households_equal=sum(n==0 for n in delta),
                household_min_delta=min(delta),household_max_delta=max(delta))


def qualify(seeds,steps=STEPS):
    if steps<10:raise ValueError('horizon must include recovery date')
    records={};deltas={}
    for seed in seeds:
        group={name:run(c) for name,c in cases(seed,steps)}
        records[str(seed)]=group;deltas[str(seed)]=compare(group)
    summaries={k:[d['paired_summary_deltas'][k] for d in deltas.values()] for k in next(iter(deltas.values()))['paired_summary_deltas']}
    return dict(status='PASS',seeds=list(seeds),periods=steps,records=records,matched_support_deltas=deltas,
                empirical_seed_ranges={k:dict(min=min(v),median=median(v),max=max(v)) for k,v in summaries.items()},
                limitations='Synthetic finite-horizon scenarios. No population inference; seed ranges are descriptive. Household liquid differences exclude noncash wealth and are not welfare rankings. Gross liquidity gap is not a legal insolvency criterion. Mark is a scenario allowance assumption. Interbank funding is a gross loan flow, not a transfer or fiscal cost. Persistent collapse is allowed; recovery is not a gate.')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);p.add_argument('--seeds',type=int,nargs='+',default=list(SEEDS));p.add_argument('--steps',type=int,default=STEPS);a=p.parse_args();atomic_json(a.output,qualify(a.seeds,a.steps))
