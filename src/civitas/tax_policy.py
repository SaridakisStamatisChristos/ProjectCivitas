"""M7.2: dated marginal household labor-income schedules and social insurance.

Cash tax assessment uses exact minor units with one final floor. Negative
income has no labor-income tax; no rebates, accrued tax debt, or unfinanced
benefit payment are implied. Uncollected assessments and unpaid benefit
entitlements are reported as period shortfalls, not silently paid or carried.
"""
from collections import Counter
from civitas.monetary_ledger import bounded
from civitas.numeric import add_at,I64_MAX


def validate(c):
    p=c.tax_policy
    if p is None:return
    if c.public_budget is None or type(p) is not dict or set(p)!={'schema_version','schedule'}:raise ValueError('tax policy requires explicit public budget')
    bounded(p['schema_version'],'tax policy schema',1,1)
    if type(p['schedule']) is not list or not p['schedule']:raise ValueError('missing tax schedules')
    last=-1
    for r in p['schedule']:
        if type(r) is not dict or set(r)!={'step','brackets','social_contribution_bps','benefit_per_worker_cents','benefit_budget_cents'}:raise ValueError('invalid tax schedule')
        last=bounded(r['step'],'tax policy effective step',last+1)
        social=bounded(r['social_contribution_bps'],'social insurance contribution rate',0,10000)
        bounded(r['benefit_per_worker_cents'],'unemployment entitlement');bounded(r['benefit_budget_cents'],'benefit appropriation')
        brackets=r['brackets'];prev=-1
        if type(brackets) is not list or not brackets:raise ValueError('missing marginal brackets')
        for b in brackets:
            if type(b) is not dict or set(b)!={'lower_cents','rate_bps'}:raise ValueError('invalid marginal bracket')
            prev=bounded(b['lower_cents'],'marginal threshold',prev+1)
            bounded(b['rate_bps'],'marginal rate',0,10000-social)
        if brackets[0]['lower_cents']!=0:raise ValueError('marginal brackets must begin at zero')
    if p['schedule'][0]['step']!=0:raise ValueError('tax policy requires opening schedule')


def effective(c,step):return next(r for r in reversed(c.tax_policy['schedule']) if r['step']<=step)


def assessment(income,brackets):
    gross=max(0,income);total=0
    for i,b in enumerate(brackets):
        upper=brackets[i+1]['lower_cents'] if i+1<len(brackets) else gross
        total+=max(0,min(gross,upper)-b['lower_cents'])*b['rate_bps']
    return total//10000


def collect(s,c,wages,taxes):
    policy=effective(c,s.step);rows=[];taxes_paid=contributions_paid=0
    for h,v in enumerate(wages):
        gross=int(v);due=assessment(gross,policy['brackets']);contribution=max(0,gross)*policy['social_contribution_bps']//10000
        paid=[]
        for reason,n in [('wage_tax',due),('fiscal_social_contribution',contribution)]:
            n=min(n,s.deposit_bridge.payment_bound(s,'household',h,'government',0))
            if n:s.transfer('household',h,'government',0,n,reason);add_at(taxes,h,n)
            paid.append(n)
        taxes_paid+=paid[0];contributions_paid+=paid[1]
        rows.append(dict(household=h,gross_wages=gross,tax_due=due,tax_paid=paid[0],contribution_due=contribution,contribution_paid=paid[1],effective_step=policy['step']))
    return rows,taxes_paid,contributions_paid


def eligible(s):
    public=set(s.public_assets['workers']);counts=Counter(int(s.household_of_agent[i]) for i,f in enumerate(s.last_employment) if f<0 and s.participation[i] and i not in public)
    return counts


def benefits(s,c,transfers,income):
    p=effective(c,s.step);rows=[];spent=0;counts=eligible(s)
    for h in range(len(s.household_cash)):
        due=counts[h]*p['benefit_per_worker_cents']
        n=min(due,p['benefit_budget_cents']-spent,s.deposit_bridge.payment_bound(s,'government',0,'household',h),I64_MAX-int(transfers[h]),I64_MAX-int(income[h]))
        if n:s.transfer('government',0,'household',h,n,'fiscal_unemployment_benefit');add_at(transfers,h,n);add_at(income,h,n)
        spent+=n;rows.append(dict(household=h,unemployed_workers=counts[h],due=due,paid=n,effective_step=p['step']))
    return rows,spent


def audit(c,p,s):
    """Independent interval tax oracle, actual wage and benefit traces, eligibility."""
    m=p.metrics;step=m['macro_chronology']['opening_step'];r=max((x for x in c.tax_policy['schedule'] if x['step']<=step),key=lambda x:x['step'])
    wages=Counter();tax=Counter();social=Counter();paid=Counter()
    for e in p.transactions:
        n=e['cents'];k=e['reason']
        if k in ('wages','fiscal_public_wages'):wages[e['destination_id']]+=n
        elif k=='wage_tax':tax[e['source_id']]+=n
        elif k=='fiscal_social_contribution':social[e['source_id']]+=n
        elif k=='fiscal_unemployment_benefit':paid[e['destination_id']]+=n
    brackets=r['brackets'];rates=[b['rate_bps'] for b in brackets];thresholds=[b['lower_cents'] for b in brackets]
    decisions=[];benefit_rows=[];public=set(s.public_assets['workers'])
    # Same predicate as before, counted in one pass over agents instead of once per household.
    unemployed_by_household=Counter(int(s.household_of_agent[i]) for i in range(len(s.participation))
                                    if s.participation[i] and s.last_employment[i]<0 and i not in public)
    for h in range(len(s.household_cash)):
        gross=wages[h];due=sum(max(0,gross-start)*(rates[i]-(rates[i-1] if i else 0)) for i,start in enumerate(thresholds))//10000
        contribution=gross*r['social_contribution_bps']//10000
        unemployed=unemployed_by_household[h]
        entitlement=unemployed*r['benefit_per_worker_cents']
        if not (0<=tax[h]<=due and 0<=social[h]<=contribution and 0<=paid[h]<=entitlement):raise AssertionError('tax or benefit exceeds dated legal assessment')
        decisions.append(dict(household=h,gross_wages=gross,tax_due=due,tax_paid=tax[h],contribution_due=contribution,contribution_paid=social[h],effective_step=r['step']))
        benefit_rows.append(dict(household=h,unemployed_workers=unemployed,due=entitlement,paid=paid[h],effective_step=r['step']))
    if (decisions!=m['fiscal_tax_decisions'] or benefit_rows!=m['fiscal_benefit_decisions'] or sum(paid.values())>r['benefit_budget_cents'] or sum(x['unemployed_workers'] for x in benefit_rows)!=m['total_unemployed']):raise AssertionError('tax or benefit replay differs')
