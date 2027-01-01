"""M3.5 matched monetary experiments; no preferred sign or calibration claim."""
import argparse
from dataclasses import replace
from pathlib import Path
from statistics import median
from civitas.engine import Simulation
from civitas.model import Scenario
from civitas.persistence import config_digest
from civitas.experiments import atomic_json
from civitas.open_market_period import net_issuance as market_issuance
from civitas.central_bank_facility_period import net_issuance as facility_issuance

ROOT=Path(__file__).resolve().parents[2]
SEEDS=(7,13,29)
STEPS=6
SHOCK=2
POLICY=dict(reserve_target_bps=10000,liquidity_premium_bps=1200,loss_premium_bps=800,markup_bps=200,cap_bps=3000)
FIXED=dict(mode='fixed',floor_bps=0,cap_bps=500)
LABELS=('no-policy','neutral','tightening','easing','reserve-drain','liquidity-crisis')
FLOWS=('bank_loan_origination_cents','bank_interest_paid_cents','macro_reference_net_output_cents','capital_added_units','bank_run_demand_cents','bank_run_cohort_settled_cents')


def cases(seed):
    c=Scenario.from_file(ROOT/'scenarios/integrated_two_bank_cross_credit_v1.json')
    c=replace(c,seed=seed,steps=STEPS,credit_interest_bps=0,price_adjustment=.05,central_bank_enabled=True,
              central_bank_rate_bps=100,market_rate_policy=POLICY,central_bank_rule=FIXED,
              deposit_funding=dict(max_outstanding_minor=150000,term_periods=5,rate_bps=0))
    yield 'no-policy',replace(c,central_bank_rate_bps=0,central_bank_rule=None,market_rate_policy=None)
    yield 'neutral',c
    for label,rate in [('tightening',500),('easing',0)]:
        yield label,replace(c,central_bank_rule=dict(mode='scheduled',floor_bps=0,cap_bps=500,schedule=[dict(step=SHOCK,rate_bps=rate)]))
    yield 'reserve-drain',replace(c,open_market_policy=dict(max_face_minor=40000,min_price_bps=8000,max_price_bps=12000,
                          requests=[dict(step=SHOCK,kind='omo_issue',bank_index=0,face=40000,maturity=STEPS+1)]))
    yield 'liquidity-crisis',replace(c,deposit_run=dict(step=SHOCK+1,bank_index=0,share_bps=10000),
                         open_market_policy=dict(max_face_minor=90000,min_price_bps=8000,max_price_bps=12000,
                          requests=[dict(step=SHOCK,kind='omo_issue',bank_index=0,face=90000,maturity=STEPS+1)]))


def run_case(c):
    sim=Simulation(c);base=sim.state.initial_total_money;basket=sum(int(x) for x in sim.state.prices);trajectory=[]
    for _ in range(STEPS):
        p=sim.step();m=p.metrics;ops=m['central_bank_operations'];b=sim.state.deposit_bridge
        base+=market_issuance(ops)+facility_issuance(ops)+sum(r['cents'] for r in ops if r['kind']=='reserve_remuneration')
        assert sim.state.total_money()+b.treasury_balance()==base and m['money_discrepancy_cents']==0
        assert all(v==0 for v in m['environment_discrepancies'].values())
        closing=sum(int(x) for x in sim.state.prices)
        rates=[r['rate_bps'] for r in p.financial_transactions if r['kind']=='originate']
        trajectory.append(dict(step=m['step'],policy_rate_bps=m.get('monetary_policy_decision',{}).get('rate_bps',c.central_bank_rate_bps),
              opening_quotes=m.get('market_lending_quotes'),new_loan_rates_bps=rates,base=m['base_money_cents'],broad=m['broad_money_cents'],
              basket=closing,posted_basket_inflation_bps=(closing-basket)*10000//basket,employment=m['employment_rate'],
              pending_payments=m.get('bank_pending_payment_cents',0),ore=m['environment_stocks']['ore'],
              issuer_operations=ops,**{k:m.get(k,0) for k in FLOWS}))
        basket=closing
    return dict(seed=c.seed,config_sha256=config_digest(c),scenario=c.to_dict(),trajectory=trajectory,
                totals={k:sum(r[k] for r in trajectory) for k in FLOWS},final_base=trajectory[-1]['base'],final_broad=trajectory[-1]['broad'],
                total_inflation_bps=(basket-sum(s.price_cents*c.firms_per_sector for s in c.sectors))*10000//sum(s.price_cents*c.firms_per_sector for s in c.sectors))


def qualify(seeds=SEEDS):
    records={};deltas={}
    for seed in seeds:
        group={name:run_case(c) for name,c in cases(seed)}
        neutral=group['neutral'];prior=neutral['trajectory'][:SHOCK]
        for name in ('tightening','easing','reserve-drain','liquidity-crisis'):
            assert group[name]['trajectory'][:SHOCK]==prior,(name,seed,'pre-shock state differs')
        assert group['tightening']['trajectory'][SHOCK]['policy_rate_bps']==500
        assert group['easing']['trajectory'][SHOCK]['policy_rate_bps']==0
        assert any(r['kind']=='omo_issue' and r['status']=='settled' for r in group['reserve-drain']['trajectory'][SHOCK]['issuer_operations'])
        assert group['liquidity-crisis']['totals']['bank_run_demand_cents']>0
        assert any(r['pending_payments']>0 for r in group['liquidity-crisis']['trajectory'])
        records[str(seed)]=group
        deltas[str(seed)]={k:{m:group[k]['totals'][m]-neutral['totals'][m] for m in FLOWS} for k in LABELS if k!='neutral'}
    # Holdouts are declared by seed before evaluation. No retuning or sign gate.
    return dict(status='PASS',periods=STEPS,shock_opening_step=SHOCK,seeds=list(seeds),development_seed=7,held_out_seeds=[s for s in seeds if s!=7],
                records=records,matched_deltas=deltas,
                median_deltas={k:{m:median([v[k][m] for v in deltas.values()]) for m in FLOWS} for k in LABELS if k!='neutral'},
                limitations='Synthetic six-period software experiment. Posted all-slot basket is not CPI. No-policy comparator disables remuneration and market pricing, not banking. No direct interest-elastic credit demand; rate effects via actual debt service and liquidity. No expected economic sign or welfare target.')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);p.add_argument('--seeds',type=int,nargs='+',default=list(SEEDS));a=p.parse_args()
    r=qualify(a.seeds);atomic_json(a.output,r);print(r['median_deltas'])

if __name__=='__main__':main()
