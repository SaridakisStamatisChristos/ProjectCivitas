"""Independent exact index and real-contract reconstruction.

Historical records retain sector aggregates, not complete transaction journals.
The period oracle independently reconstructs those aggregates from cash sales
and manufacture events; the checkpoint oracle verifies arithmetic and lag.
"""
from fractions import Fraction


def require(ok,message):
    if not ok: raise ValueError(message)


def reconstruct(c,row,prior):
    n=len(c.sectors);refs=[s.price_cents for s in c.sectors]
    for key in ('consumer_units','consumer_cash','producer_units','producer_quote_value'):
        v=row.get(key)
        require(type(v) is list and len(v)==n and all(type(x) is int and x>=0 for x in v),'invalid historical index aggregate')
    for quantities,values in ((row['consumer_units'],row['consumer_cash']),(row['producer_units'],row['producer_quote_value'])):
        require(all((q==0)==(v==0) for q,v in zip(quantities,values,strict=True)),'inconsistent price index quantity/value')
    result={}
    for label,weights,quantities,values in (
        ('cpi',c.price_indices['consumer_basket_units'],row['consumer_units'],row['consumer_cash']),
        ('ppi',c.price_indices['producer_basket_units'],row['producer_units'],row['producer_quote_value']),
        ('gross_output_deflator',row['producer_units'],row['producer_units'],row['producer_quote_value'])):
        missing=[k for k,w in enumerate(weights) if w and not quantities[k]]
        den=sum(w*p for w,p in zip(weights,refs,strict=True))
        ratio=None if missing or not den else sum((Fraction(w*values[k],quantities[k]) for k,w in enumerate(weights) if w),Fraction(0))/den
        old=prior.get(label+'_ratio') if prior else None
        result[label+'_ratio']=None if ratio is None else [ratio.numerator,ratio.denominator]
        result[label+'_index_bps']=None if ratio is None else (ratio*10000).__floor__()
        result[label+'_inflation_bps']=None if ratio is None or old is None else ((ratio/Fraction(*old)-1)*10000).__floor__()
        if label!='gross_output_deflator':result[label+'_missing_sectors']=missing
    return result


def validate_record(c,row,prior):
    require(type(row) is dict,'missing historical index record')
    expected=reconstruct(c,row,prior)
    require(all(row.get(k)==v for k,v in expected.items()),'historical index ratio or inflation differs')
    return expected


def real_contracts(c,period,history):
    """Report purchasing-power value, not contractual repricing or settlement."""
    m=period.metrics;idx=m['price_indices'];r=idx['cpi_ratio']
    principal=m['firm_loan_liabilities_cents'];interest=m.get('firm_interest_liabilities_cents',0)
    nominal=principal+interest
    real=None if r is None else (Fraction(nominal)/Fraction(*r)).__floor__()
    return dict(nominal_loan_claims_cents=nominal,reference_purchasing_power_cents=real,
                cpi_ratio=r,valuation_only=True)


def audit(c,period,prices,history):
    row=period.metrics['price_indices'];n=len(c.sectors);nf=c.firms_per_sector
    cash=[0]*n;cons=[0]*n;units=[0]*n;value=[0]*n
    for event in period.transactions:
        if event['reason']=='sale':cash[event['destination_id']//nf]+=event['cents']
    for event in period.physical_transactions:
        if event['kind']=='consumer_sale':cons[event['firm']//nf]+=event['units']
        elif event['kind']=='manufacture':
            f=event['firm'];units[f//nf]+=event['units'];value[f//nf]+=int(prices[f])*event['units']
    require([cash,cons,units,value]==[row[k] for k in ('consumer_cash','consumer_units','producer_units','producer_quote_value')],'index sector flow reconstruction differs')
    validate_record(c,row,history[-1]['indices'] if history else None)
    r=row['cpi_ratio'];m=period.metrics
    real_wage=None if r is None or not m['employed'] else (Fraction(m['wages_cents'],m['employed'])/Fraction(*r)).__floor__()
    income=None if r is None else (Fraction(m['disposable_income_total_cents'])/Fraction(*r)).__floor__()
    require((real_wage,income)==(row['real_wage_per_worker_cents'],row['real_disposable_income_cents']),'real income differs')
