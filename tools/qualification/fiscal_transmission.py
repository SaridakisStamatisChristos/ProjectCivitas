"""M7.5 matched synthetic fiscal shocks under identical monetary regime.

No forced signs, empirical multiplier or mandatory solvency/recovery.
Reference output is fixed model prices; CPI is an observed transaction index.
"""
import argparse
from dataclasses import replace
from pathlib import Path
from statistics import median
from civitas.engine import Simulation
from civitas.experiments import atomic_json
from civitas.persistence import config_digest
from civitas.model import Scenario

ROOT=Path(__file__).resolve().parents[2];SEEDS=(7,13,29);STEPS=12;SHOCK=3


def auction(step,face,maturity,coupon,max_coupon=1000):
    return dict(kind='omo_auction',step=step,currency='CIV',face=face,maturity=maturity,max_coupon_bps=max_coupon,bids=[dict(bank_index=0,face=face,coupon_bps=coupon)])


def tax(step=0,rate=1500,upper=2500,benefit=4,budget=40):
    return dict(step=step,brackets=[dict(lower_cents=0,rate_bps=rate),dict(lower_cents=30,rate_bps=upper)],social_contribution_bps=300,benefit_per_worker_cents=benefit,benefit_budget_cents=budget)


def cases(seed,steps=STEPS):
    c=Scenario.from_file(ROOT/'scenarios/integrated_two_bank_cross_credit_v1.json');n=len(c.sectors)*c.firms_per_sector
    def budget(mode):
        orders=[];payroll=[]
        for i in range(steps):
            if i>=SHOCK and mode=='austerity':continue
            big=i>=SHOCK and mode in ('expenditure','debt-stress')
            orders.append(dict(step=i,sector=0,units=20 if big else 2,budget_cents=800 if big else 80,purpose='consumption'))
            orders.append(dict(step=i,sector=1,units=10 if big else 1,budget_cents=1000 if big else 100,purpose='investment'))
            payroll.append(dict(step=i,max_workers=30 if big else 3,wage_cents=15,budget_cents=450 if big else 45))
        return dict(schema_version=1,orders=orders,payroll=payroll)
    common_market=dict(max_face_minor=40000,min_price_bps=8000,max_price_bps=12000,requests=[auction(0,1500,8,500)])
    sweeps=[dict(step=1,kind='treasury_sweep_out',cents=1000)]
    c=replace(c,seed=seed,steps=steps,central_bank_enabled=True,central_bank_rate_bps=0,
        central_bank_operations=sweeps,open_market_policy=common_market,
        public_budget=budget('control'),tax_policy=dict(schema_version=1,schedule=[tax()]),redistribution_share=0,
        fiscal_monetary_regime=dict(schema_version=1,mode='independent_market_finance',primary_financing='market_only',facilities_permitted=False),
        quote_policy=dict(markup_bps=[1500]*n,stickiness_bps=[1000]*n,inventory_target_units=[5]*n,shortage_gain_bps=2500,inventory_gain_bps=1000,cost_pass_bps=3000,competition_bps=1000,max_change_bps=2000,cap_cents=5000),
        wage_policy=dict(floor_cents=1,cap_cents=1000,reservation_cents=10,reservation_skill_bps=1000,vacancy_gain_bps=2000,unemployment_gain_bps=1000,indexation_bps=5000,max_change_bps=2000,downward_rigidity_bps=5000),
        price_indices=dict(consumer_basket_units=[0,0,1],producer_basket_units=[1,1,1]),
        expectation_policy=dict(mode='adaptive',initial_bps=0,gain_bps=5000,cap_bps=3000,substitution_pairs=[],cost_expectation_bps=1000),
        business_cycle_policy=dict(schema_version=1,expectation_gain_bps=[5000 if f%2==0 else 10000 for f in range(n)],inventory_buffer_bps=[10000]*n,max_new_workers=[20]*n,investment_lag_periods=2,forecast_cap_units=100),
        capital_investment_budget_share=.1,investment_policy=dict(min_sales_bps=0,max_credit_rate_bps=10000,require_operating_surplus=False))
    yield 'control',c
    yield 'tax-change',replace(c,tax_policy=dict(schema_version=1,schedule=[tax(),tax(SHOCK,rate=3000,upper=5000)]))
    yield 'expenditure',replace(c,public_budget=budget('expenditure'))
    yield 'austerity',replace(c,public_budget=budget('austerity'),tax_policy=dict(schema_version=1,schedule=[tax(),tax(SHOCK,benefit=0,budget=0)]))
    yield 'unemployment-support',replace(c,tax_policy=dict(schema_version=1,schedule=[tax(),tax(SHOCK,benefit=20,budget=2000)]))
    yield 'debt-stress',replace(c,public_budget=budget('debt-stress'),open_market_policy=dict(common_market,requests=common_market['requests']+[auction(SHOCK,5000,6,1000),auction(6,5000,steps+2,2500)]),central_bank_operations=sweeps+[dict(step=4,kind='treasury_sweep_out',cents=5000)])


def run(c):
    s=Simulation(c);trajectory=[]
    for i in range(c.steps):
        p=s.step();m=p.metrics
        assert all(m[k]==0 for k in ('money_discrepancy_cents','goods_discrepancy_units','loan_discrepancy_cents','resource_discrepancy_units'))
        assert not any(m['environment_discrepancies'].values()) and not any(m['commodity_discrepancies'].values())
        f=m['public_cash_statement'];reg=m['fiscal_monetary_regime'];debt=reg['indicators'];market=m['sovereign_market'];prices=m['price_indices']
        trajectory.append(dict(step=i,output=m['macro_reference_net_output_cents'],production=m['production_units'],consumption=m['consumption_units'],public_consumption=m['government_final_consumption_units'],public_capital=m['government_public_capital_stock_units'],public_employment=m['public_employed'],total_unemployed=m['total_unemployed'],cpi=prices['cpi_ratio'],inflation_bps=prices['cpi_inflation_bps'],income_gini=m['disposable_income_gini'],liquid_gini=m['household_monetary_assets_gini'],household_liquid=[int(a)+int(b) for a,b in zip(s.state.household_cash,s.state.household_savings)],income=m['disposable_income_total_cents'],tax=m['government_tax_revenue_cents'],contributions=m['fiscal_social_contributions_cents'],benefits=m['fiscal_unemployment_benefits_cents'],benefits_unpaid=m['fiscal_unemployment_benefits_unpaid_cents'],resource_stock=m['resource_stock'],extracted=m['resource_extracted'],primary_balance=f['primary_cash_balance'],overall_balance=debt['overall_cash_balance'],debt=debt['gross_debt'],overdue_principal=market['overdue_principal'],overdue_coupon=market['overdue_coupon'],interest_paid=f['interest_paid'],funding=f['principal_issued'],redemption=f['principal_redeemed'],treasury_equity=m['macro_accounts']['closing']['treasury']['equity_cents'],consolidated_public_equity=reg['closing']['equity'],treasury_cash=f['closing_commercial_cash']+f['closing_issuer_cash'],auction_results=market['auctions'],cash_discrepancy=f['cash_discrepancy'],regime=reg['regime']))
        assert f['cash_discrepancy']==0
    final=trajectory[-1]
    return dict(config_sha256=config_digest(c),scenario=c.to_dict(),trajectory=trajectory,summary=dict(total_output=sum(r['output'] for r in trajectory),total_primary_balance=sum(r['primary_balance'] for r in trajectory),total_overall_balance=sum(r['overall_balance'] for r in trajectory),total_resource_extracted=sum(r['extracted'] for r in trajectory),final_income_gini=final['income_gini'],final_liquid_gini=final['liquid_gini'],final_cpi=final['cpi'],final_unemployed=final['total_unemployed'],final_debt=final['debt'],final_overdue=final['overdue_principal']+final['overdue_coupon'],final_treasury_equity=final['treasury_equity'],final_public_capital=final['public_capital'],total_benefits=sum(r['benefits'] for r in trajectory),total_unpaid_benefits=sum(r['benefits_unpaid'] for r in trajectory),missing_cpi_periods=sum(r['cpi'] is None for r in trajectory)))


def compare(group):
    control=group['control'];result={}
    for name,row in group.items():
        if name=='control':continue
        assert row['trajectory'][:SHOCK]==control['trajectory'][:SHOCK]
        assert [x['regime'] for x in row['trajectory']]==[x['regime'] for x in control['trajectory']]
        delta=[a-b for a,b in zip(row['trajectory'][-1]['household_liquid'],control['trajectory'][-1]['household_liquid'],strict=True)]
        d={k:v-control['summary'][k] for k,v in row['summary'].items() if type(v) in (float,int) and type(control['summary'][k]) in (float,int)}
        result[name]=dict(paired_summary_deltas=d,households_higher=sum(n>0 for n in delta),households_lower=sum(n<0 for n in delta),households_equal=sum(n==0 for n in delta))
    stress=group['debt-stress']['trajectory'];assert any(r['overdue_principal']>0 for r in stress)
    assert any(a['unsold']>0 for r in stress[6:] for a in r['auction_results'])
    return result


def aggregate(records,steps):
    deltas={seed:compare(group) for seed,group in records.items()};ranges={}
    for arm in next(iter(deltas.values())):
        ranges[arm]={}
        for k in next(iter(deltas.values()))[arm]['paired_summary_deltas']:
            vals=[d[arm]['paired_summary_deltas'][k] for d in deltas.values() if k in d[arm]['paired_summary_deltas']]
            ranges[arm][k]=dict(min=min(vals),median=median(vals),max=max(vals))
    return dict(status='PASS',seeds=[int(k) for k in records],periods=steps,records=records,matched_deltas=deltas,descriptive_seed_ranges=ranges,limitations='Synthetic model-period quantities. Reference output not empirical GDP; CPI missing when no observed basket trade. No causal inference outside matched simulation. Cash-based shortfalls not accrued fiscal obligations. Term coupons are single maturity payments, not annualized yields. No forced multiplier or debt ratio threshold.')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);p.add_argument('--seeds',type=int,nargs='+',default=list(SEEDS));p.add_argument('--steps',type=int,default=STEPS);p.add_argument('--case');a=p.parse_args()
    if a.steps<9:raise ValueError('horizon must include both debt maturities')
    records={str(seed):{name:run(c) for name,c in cases(seed,a.steps) if a.case is None or name==a.case} for seed in a.seeds}
    atomic_json(a.output,records if a.case else aggregate(records,a.steps))
