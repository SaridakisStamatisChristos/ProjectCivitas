"""M6.4 unified dated shock provenance; no implicit rescue or virtual supply.

Native demand, new-credit rate, deposit run and loan mark schedules remain
canonical. Physical caps restrict actual manufacture (not destroy inventory).
Policy costs below are gross paid flows, not estimated social welfare losses.
"""
from civitas.monetary_ledger import bounded
from civitas.numeric import I64_MAX


def validate(c):
    p=c.crisis_protocol
    if c.integrated_macro_version!=1 or type(p) is not dict or set(p)!={'schema_version','supply_caps'}:
        raise ValueError('crisis protocol requires integrated economy and dated caps')
    bounded(p['schema_version'],'crisis schema',1,1)
    if type(p['supply_caps']) is not list:raise ValueError('invalid supply cap list')
    seen=set()
    for r in p['supply_caps']:
        if type(r) is not dict or set(r)!={'step','sector','max_units_per_firm'}:raise ValueError('invalid supply cap')
        bounded(r['step'],'supply shock step');bounded(r['sector'],'sector',0,len(c.sectors)-1)
        bounded(r['max_units_per_firm'],'output cap')
        key=r['step'],r['sector']
        if key in seen:raise ValueError('duplicate supply cap')
        seen.add(key)


def caps_at(c,step):
    caps=[I64_MAX]*len(c.sectors)
    for r in sorted(c.crisis_protocol['supply_caps'],key=lambda x:x['step']):
        if r['step']<=step:caps[r['sector']]=r['max_units_per_firm']
    return caps


def observations(c,step,period):
    events=[]
    for name,rows in [('nominal',c.nominal_shocks or []),('supply_cap',c.crisis_protocol['supply_caps']),
                      ('asset_mark',c.loan_valuation_marks or []),('bank_run',[c.deposit_run] if c.deposit_run else [])]:
        events.extend(dict(source=name,**r) for r in rows if r['step']==step)
    if c.credit_rate_shock_step==step:events.append(dict(source='new_credit_rate',step=step,rate_bps=c.credit_rate_shock_bps))
    if c.automation_shock_step==step:events.append(dict(source='automation',step=step,increase=c.automation_shock_increase))
    ops=period.metrics.get('central_bank_operations',[])
    settled=[r for r in ops if r['status']=='settled']
    protection=[r for r in period.bank_transactions if r['kind']=='funded_deposit_protection']
    losses=[r for r in period.bank_transactions if r['kind']=='bank_resolution']
    return dict(step=step,shocks=events,supply_caps=caps_at(c,step),
                interventions=dict(protection_paid=sum(r['paid'] for r in protection),
                    protection_recipients={ident:sum(r['payouts'].get(ident,0) for r in protection)
                                           for ident in sorted({i for r in protection for i in r['payouts']})},
                    facility_advanced=sum(r['cents'] for r in settled if r['kind']=='cb_facility_advance'),
                    facility_repaid=sum(r.get('paid_interest',0)+r.get('paid_principal',0) for r in settled if r['kind'].startswith('cb_facility_')),
                    issuer_loss=sum(r.get('issuer_loss',0) for r in settled)+sum(sum(r.get('issuer_debt',{}).values()) for r in losses),
                    funded_interbank=sum(r['cents'] for r in period.bank_transactions if r['kind']=='funding_open'),
                    deposit_haircuts=sum(sum(r['unprotected'].values())+sum(r['protected'].values()) for r in losses)))


def audit(c,step,period):
    # Independently derive current cap from original schedule, then verify every
    # actual production event and reported intervention flow.
    caps=[]
    for sector in range(len(c.sectors)):
        rows=[r for r in c.crisis_protocol['supply_caps'] if r['sector']==sector and r['step']<=step]
        caps.append(max(rows,key=lambda r:r['step'])['max_units_per_firm'] if rows else I64_MAX)
    produced={}
    for e in period.physical_transactions:
        if e['kind']=='manufacture':produced[e['firm']]=produced.get(e['firm'],0)+e['units']
    if any(n>caps[f//c.firms_per_sector] for f,n in produced.items()):raise AssertionError('manufacture exceeds dated shock cap')
    row=period.metrics['crisis_protocol'];m=period.metrics;i=row['interventions']
    if (row['supply_caps']!=caps or i['protection_paid']!=m.get('bank_protection_paid_cents',0)
        or i['deposit_haircuts']!=m.get('bank_deposit_haircuts_cents',0)
        or i['funded_interbank']!=m.get('bank_interbank_funding_cents',0)
        or i['issuer_loss']!=m.get('central_bank_facility_loss_cents',0)):
        raise AssertionError('crisis observations differ from realized flows')
