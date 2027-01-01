"""M6.1: lagged firm planning on real sales, stocks, and funded orders.

Forecasts use integer 1/10000 units, not cash or promised output. Investment
lags are decision lags: only the existing funded physical acquisition path can
add productive capital, at period end. No time-period oscillator or rescue.
"""
from collections import Counter
from fractions import Fraction
from math import ceil
from civitas.monetary_ledger import bounded
from civitas.macro_closure import inherited_sales,outlook,desired_output, entry_price, investment_basis, opening_plan, unmet_by_firm
from civitas.numeric import I64_MAX

SCALE = 10000


def validate(c):
    p = c.business_cycle_policy
    if p is None:
        return
    if (c.integrated_macro_version != 1 or c.investment_policy is None
            or c.firm_identity_mode != 'legal_entity_v1'
            or c.monetary_regime != 'endogenous_deposit_v1'):
        raise ValueError('business cycle requires integrated legal firms and funded physical investment')
    if type(p) is not dict or set(p) != {'schema_version', 'expectation_gain_bps',
            'inventory_buffer_bps', 'max_new_workers', 'investment_lag_periods', 'forecast_cap_units'}:
        raise ValueError('invalid business cycle policy fields')
    bounded(p['schema_version'], 'cycle schema', 1, 1)
    bounded(p['investment_lag_periods'], 'investment decision lag', 1, 64)
    bounded(p['forecast_cap_units'], 'forecast units cap', 1, I64_MAX // (3 * SCALE))
    nf = len(c.sectors) * c.firms_per_sector
    for k, hi in [('expectation_gain_bps', SCALE), ('inventory_buffer_bps', 2*SCALE),
                  ('max_new_workers', c.population)]:
        if type(p[k]) is not list or len(p[k]) != nf:
            raise ValueError('invalid firm vector: ' + k)
        for v in p[k]:
            bounded(v, k, 0, hi)


def previous(history, slot, legal_id, lag=1):
    if len(history) < lag:
        return None
    row = history[-lag].get(str(slot))
    return row if row is not None and row['legal_id'] == legal_id else None


def plan(p, history, slot, legal_id, baseline, inventory, capital_capacity, recipe_limit, c=None, live=None):
    prior = previous(history, slot, legal_id)
    cap = p['forecast_cap_units'] * SCALE
    if prior is None:
        forecast = min(cap, baseline)
    else:
        observed = SCALE * (prior['sales'] + prior['unmet'])
        gain = p['expectation_gain_bps'][slot]
        forecast = min(cap, (prior['forecast'] * (SCALE-gain) + observed*gain)//SCALE
                       + inherited_sales(c, history, live or {}, slot))
    target = ceil(Fraction(forecast*(SCALE+p['inventory_buffer_bps'][slot]), SCALE*SCALE))
    desired = max(0, min(recipe_limit, desired_output(c,forecast,target,inventory,SCALE,outlook(c,len(history),slot))))
    lagged = previous(history, slot, legal_id, p['investment_lag_periods'])
    return dict(legal_id=legal_id, baseline=baseline, forecast=forecast, inventory=inventory,
                inventory_target=target, desired_output=desired, recipe_limit=recipe_limit,
                capacity=capital_capacity, planned_output=min(desired,capital_capacity),
                worker_ceiling=(prior['hired'] if prior is not None else 0)+p['max_new_workers'][slot],
                investment_output=investment_basis(c,lagged,SCALE) if lagged is not None else opening_plan(c,forecast,recipe_limit,SCALE))


def baseline_units(expected, cap_units):
    return min(cap_units*SCALE, ceil(Fraction(str(expected))*SCALE))


def observations(period, rows, funded_demand, state):
    production, sales, unmet = Counter(), Counter(), Counter()
    for e in period.physical_transactions:
        k=e['kind']
        if k=='manufacture': production[e['firm']]+=e['units']
        elif k in ('consumer_sale','public_purchase','export_sale'): sales[e['firm']]+=e['units']
        elif k in ('intermediate_use','input_dispatch'): sales[e['supplier']]+=e['units']
        elif k=='convert_capital' and e['supplier']!=e['buyer']: sales[e['supplier']]+=e['units']
    unmet.update(unmet_by_firm(period.metrics.get('unfilled_orders'),funded_demand))
    hires=Counter(map(int,state.last_employment))
    for key,row in rows.items():
        f=int(key)
        row.update(production=production[f],sales=sales[f],unmet=unmet[f],hired=hires[f],
                   closing_inventory=int(state.inventory[f]),
                   utilization=[production[f],row['capacity']] if row['capacity'] else None)
    return rows


def audit_row(c, history, f, row, live):
    """Independent integer recurrence, not a call to the planning function."""
    p=c.business_cycle_policy
    prior=previous(history,f,row['legal_id'])
    gain=p['expectation_gain_bps'][f]
    x=row['baseline'] if prior is None else (prior['forecast'] +
        ((SCALE*(prior['sales']+prior['unmet'])-prior['forecast'])*gain)//SCALE + inherited_sales(c,history,live,f))
    x=min(p['forecast_cap_units']*SCALE,x)
    target=(x*(SCALE+p['inventory_buffer_bps'][f])+SCALE*SCALE-1)//(SCALE*SCALE)
    desired=min(row['recipe_limit'],max(0,desired_output(c,x,target,row['inventory'],SCALE,outlook(c,len(history),f))))
    lag=previous(history,f,row['legal_id'],p['investment_lag_periods'])
    wanted=(x,target,desired,min(row['capacity'],desired),
            (prior['hired'] if prior is not None else 0)+p['max_new_workers'][f],
            opening_plan(c,x,row['recipe_limit'],SCALE) if lag is None else investment_basis(c,lag,SCALE))
    got=tuple(row[k] for k in ('forecast','inventory_target','desired_output','planned_output',
                              'worker_ceiling','investment_output'))
    if wanted!=got or row['production']>row['planned_output'] or row['hired']>row['worker_ceiling']:
        raise ValueError('cycle planning causality or feasibility mismatch')
    util=[row['production'],row['capacity']] if row['capacity'] else None
    if row['utilization']!=util:
        raise ValueError('cycle utilization mismatch')


FIELDS={'legal_id','baseline','forecast','inventory','inventory_target','desired_output',
        'recipe_limit','capacity','planned_output','worker_ceiling','investment_output',
        'production','sales','unmet','hired','closing_inventory','utilization'}


def validate_history(state,c):
    h=state.business_cycle_history
    if c.business_cycle_policy is None:
        if h is not None: raise ValueError('unexpected business cycle history')
        return
    if type(h) is not list or len(h)!=state.step or state.firm_registry is None:
        raise ValueError('invalid business cycle history length or identity mode')
    nf=len(state.firm_cash)
    for t,rows in enumerate(h):
        if type(rows) is not dict:
            raise ValueError('invalid cycle history row collection')
        expected={str(f) for f in range(nf) if state.firm_registry.id_at_period(f,t+1) is not None}
        if set(rows)!=expected:
            raise ValueError('cycle legal firm coverage mismatch')
        for key,row in rows.items():
            f=int(key)
            if type(row) is not dict or set(row)!=FIELDS:
                raise ValueError('invalid cycle history fields')
            for k in FIELDS-{'utilization'}:
                bounded(row[k],k,0,I64_MAX)
            if row['legal_id']!=state.firm_registry.id_at_period(f,t+1):
                raise ValueError('cycle stale legal identity')
            if row['hired']>c.population or row['baseline']>c.business_cycle_policy['forecast_cap_units']*SCALE:
                raise ValueError('invalid cycle labor or forecast')
            if row['utilization'] is not None and (type(row['utilization']) is not list or
                    len(row['utilization'])!=2 or any(type(v) is not int for v in row['utilization'])):
                raise ValueError('invalid cycle utilization representation')
            audit_row(c,h[:t],f,row,{int(k):r['legal_id'] for k,r in rows.items()})
    if h:
        for key,row in h[-1].items():
            if row['closing_inventory']!=int(state.inventory[int(key)]):
                raise ValueError('cycle closing inventory mismatch')


def audit_period(c, state, period, opening, history, rows, funded_demand):
    """Tie decisions to physical openings and actual dated transactions."""
    dep=Counter()
    for e in period.physical_transactions:
        if e['kind']=='depreciate': dep[e['firm']]+=e['units']
    entry_slots={e['record']['slot'] for e in period.firm_identity_transactions if e['kind']=='identity_open'}
    seen=set()
    # Legacy demand is at most one unit per (household, sector); the R2 budget
    # rule (macro_behaviour_policy.consumption) plans several units, so a key may
    # repeat there and the bound applies to the record count instead.
    multi=bool((c.macro_behaviour_policy or {}).get('consumption'))
    records=0
    for e in funded_demand:
        key=e['household'],e['sector']
        records+=1
        if multi:key=key+(records,)
        if (key in seen or e['firm']//c.firms_per_sector!=e['sector'] or
                e['quote']!=(entry_price(c,opening.prices,e['firm']) if e['firm'] in entry_slots else opening.prices[e['firm']]) or e['budget']<e['quote']):
            raise AssertionError('cycle funded demand record mismatch')
        seen.add(key)
    if len(seen)>period.metrics['unmet_stock_demand_units']:
        raise AssertionError('cycle funded demand exceeds actual shortages')
    for f,row in rows.items():
        slot=int(f)
        if (row['legal_id']!=period.firm_period_ids[slot] or
                row['inventory']!=opening.inventory[slot] or
                row['capacity']!=(opening.capital[slot]-dep[slot])*c.capital_output_per_unit):
            raise AssertionError('cycle planning stock or identity differs from physical opening')
        audit_row(c,history,slot,row,{int(k):r['legal_id'] for k,r in rows.items()})
        investment=period.metrics['investment_plans'].get(f)
        if investment is not None and investment['expected_output']!=row['investment_output']:
            raise AssertionError('capital acquisition decision used non-mature forecast')
