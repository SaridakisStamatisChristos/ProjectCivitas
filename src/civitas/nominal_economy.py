"""M4 nominal decisions and measurement, using actual engine stocks and flows.

All rates are bps per model period. Currency amounts are integer minor units.
Only opt-in integrated modes use these rules. Price indices are fixed-sector
unit-value proxies; no missing observations are imputed.
"""
from fractions import Fraction
from functools import lru_cache
from math import ceil, floor
from collections import Counter, defaultdict
from civitas.monetary_ledger import bounded


def enabled(c):
    return any(x is not None for x in (c.quote_policy,c.wage_policy,c.price_indices,c.expectation_policy,c.nominal_shocks))


def validate(c):
    if not enabled(c):return
    if c.integrated_macro_version!=1:raise ValueError('nominal economy requires integrated audited core')
    nf=len(c.sectors)*c.firms_per_sector;ns=len(c.sectors)
    def fields(p,keys):
        if type(p) is not dict or set(p)!=set(keys.split()):raise ValueError('invalid nominal policy fields')
    def vector(v,n,label,lo=0,hi=10000):
        if type(v) is not list or len(v)!=n:raise ValueError('invalid '+label+' vector')
        for x in v:bounded(x,label,lo,hi)
    if c.quote_policy is not None:
        p=c.quote_policy;fields(p,'markup_bps stickiness_bps inventory_target_units shortage_gain_bps inventory_gain_bps cost_pass_bps competition_bps max_change_bps cap_cents')
        vector(p['markup_bps'],nf,'markup',0,20000);vector(p['stickiness_bps'],nf,'stickiness');vector(p['inventory_target_units'],nf,'inventory target',0,2**63-1)
        for k in ('shortage_gain_bps','inventory_gain_bps','cost_pass_bps','competition_bps','max_change_bps'):bounded(p[k],k,0,10000)
        bounded(p['cap_cents'],'quote cap',max(c.price_floor_cents,max(s.price_cents for s in c.sectors)))
        if any(s.price_cents<c.price_floor_cents for s in c.sectors):raise ValueError('initial quote below floor')
        if c.price_update_rule!='inventory':raise ValueError('nominal quotes replace legacy affordability guard')
    if c.wage_policy is not None:
        p=c.wage_policy;fields(p,'floor_cents cap_cents reservation_cents reservation_skill_bps vacancy_gain_bps unemployment_gain_bps indexation_bps max_change_bps downward_rigidity_bps')
        lo=bounded(p['floor_cents'],'wage floor',0);hi=bounded(p['cap_cents'],'wage cap',lo)
        for s in c.sectors:bounded(s.wage_cents,'initial wage',lo,hi)
        bounded(p['reservation_cents'],'reservation wage');bounded(p['reservation_skill_bps'],'reservation skill premium',0,10000)
        for k in ('vacancy_gain_bps','unemployment_gain_bps','indexation_bps','max_change_bps','downward_rigidity_bps'):bounded(p[k],k,0,10000)
        if p['indexation_bps'] and c.price_indices is None:raise ValueError('indexed wage offers require price indices')
    if c.price_indices is not None:
        p=c.price_indices;fields(p,'consumer_basket_units producer_basket_units')
        for k in p:
            vector(p[k],ns,k,0,2**63-1)
            if not any(p[k]):raise ValueError('price index basket cannot be empty')
    if c.expectation_policy is not None:
        p=c.expectation_policy;fields(p,'mode initial_bps gain_bps cap_bps substitution_pairs cost_expectation_bps')
        if p['mode'] not in ('adaptive','fixed') or c.price_indices is None or c.quote_policy is None:raise ValueError('expectations require price indices and nominal quotes')
        cap=bounded(p['cap_bps'],'forecast cap',0,10000);bounded(p['initial_bps'],'initial expectation',-cap,cap)
        bounded(p['gain_bps'],'forecast gain',0,10000);bounded(p['cost_expectation_bps'],'cost expectation response',0,10000)
        if type(p['substitution_pairs']) is not list:raise ValueError('substitution pairs must be a list')
        if p['substitution_pairs'] and (c.restrict_household_sales or c.buyer_price_information!='full'):
            raise ValueError('substitution currently requires full-access observed goods quotes')
        used=set()
        for row in p['substitution_pairs']:
            fields(row,'source destination discount_bps')
            a=bounded(row['source'],'source sector',0,ns-1);b=bounded(row['destination'],'substitute sector',0,ns-1)
            if a==b or a in used or b in used:raise ValueError('substitution pairs must be disjoint')
            used.update((a,b));bounded(row['discount_bps'],'substitution discount',0,10000)
            if c.price_indices['consumer_basket_units'][a]==0 or c.price_indices['consumer_basket_units'][b]==0:raise ValueError('substitution requires consumer-basket goods')
            if c.production_network is not None:
                from civitas.commodities import CommodityCatalog
                catalog=CommodityCatalog.from_dict(c.commodity_catalog)
                if any(catalog.commodity(catalog.sector_outputs[k]).kind=='intermediate' for k in (a,b)):raise ValueError('substitution requires household-accessible commodities')


    if c.nominal_shocks is not None:
        if type(c.nominal_shocks) is not list:raise ValueError('invalid nominal shock schedule')
        seen=set()
        for row in c.nominal_shocks:
            fields(row,'step kind sector value');step=bounded(row['step'],'shock step',0);k=bounded(row['sector'],'shock sector',0,ns-1)
            if row['kind']=='demand':
                bounded(row['value'],'demand probability bps',0,10000)
                if c.production_network is not None:
                    from civitas.commodities import CommodityCatalog
                    catalog=CommodityCatalog.from_dict(c.commodity_catalog)
                    if row['value'] and catalog.commodity(catalog.sector_outputs[k]).kind=='intermediate':raise ValueError('intermediate-only consumer shock')
            elif row['kind']=='wage':
                if c.wage_policy is None:raise ValueError('wage shock requires wage policy')
                bounded(row['value'],'shocked wage',c.wage_policy['floor_cents'],c.wage_policy['cap_cents'])
            else:raise ValueError('unknown nominal shock')
            key=step,row['kind'],k
            if key in seen:raise ValueError('duplicate nominal shock')
            seen.add(key)


def demand_scenario(c,step):
    from dataclasses import replace
    rows=sorted((r for r in c.nominal_shocks or [] if r['kind']=='demand' and r['step']<=step),key=lambda r:r['step'])
    if not rows:return c
    sectors=list(c.sectors)
    for r in rows:sectors[r['sector']]=replace(sectors[r['sector']],demand_probability=r['value']/10000)
    return replace(c,sectors=sectors)


def quote(current,stock,sold,unmet,cost,produced,peer,p,f,floor_cents,forecast=0):
    """Integer signed quote transition with hard cap and downward/upward bound."""
    target=p['inventory_target_units'][f]
    shortage=Fraction(p['shortage_gain_bps']*unmet,max(1,sold+unmet))
    gap=stock-target if p.get('low_stock_raises_price') else max(0,stock-target)
    excess=Fraction(p['inventory_gain_bps']*gap,max(1,stock+target))
    pressure=Fraction(current,10000)*(shortage-excess)
    pass_bps=p['cost_pass_bps']
    if forecast>0:pass_bps=min(10000,pass_bps+forecast)
    cost_target=Fraction(cost*(10000+p['markup_bps'][f]),10000*produced) if produced else None
    cost_move=Fraction(pass_bps,10000)*(cost_target-current) if cost_target is not None else 0
    compete=Fraction(p['competition_bps']*max(0,current-peer),10000) if peer is not None else 0
    move=int((pressure+cost_move-compete)*Fraction(10000-p['stickiness_bps'][f],10000)+Fraction(current*p.get('drift_bps',0),10000))+(p['surcharge_cents'][f] if 'surcharge_cents' in p else 0)
    cap=current*p['max_change_bps']//10000
    return max(floor_cents,min(p['cap_cents'],current+max(-cap,min(cap,move))))


def quote_rows(c,state,old_prices,sold,unmet,production,manufacture_cost,forecast,plans=None):
    from civitas.macro_closure import quote_policy
    p=quote_policy(c,state.step,plans);rows={}
    for f in range(len(old_prices)):
        if not state.firm_active[f]:continue
        k=f//c.firms_per_sector;peers=[int(old_prices[i]) for i in range(k*c.firms_per_sector,(k+1)*c.firms_per_sector) if i!=f and state.firm_active[i]]
        peer=min(peers) if peers else None
        row=dict(current=int(old_prices[f]),stock=int(state.inventory[f]),sold=int(sold[f]),unmet=int(unmet[f]),cost=int(manufacture_cost[f]),produced=int(production[f]),peer=peer)
        row['next']=quote(**row,p=p,f=f,floor_cents=c.price_floor_cents,forecast=forecast)
        rows[str(f)]=row
    return rows


def opening_forecast(c,history):
    p=c.expectation_policy
    if p is None:return 0
    if not history or p['mode']=='fixed':return p['initial_bps']
    prior=history[-1];previous=prior['forecast'];actual=prior['indices']['cpi_inflation_bps']
    if actual is None:return previous
    return max(-p['cap_bps'],min(p['cap_bps'],previous+int(Fraction((actual-previous)*p['gain_bps'],10000))))


def opening_wages(c,history,step=None):
    from civitas.macro_closure import slack,wage_indexation
    p=c.wage_policy
    if p is None:return None
    initial=[s.wage_cents for s in c.sectors for _ in range(c.firms_per_sector)]
    step=len(history) if step is None else step
    if not history:wages=initial
    else:
        prior=history[-1];wages=[];unemployed=slack(c,prior)
        pi=prior['indices']['cpi_inflation_bps'] if prior['indices'] is not None else None
        for w,v,h in zip(prior['wages'],prior['vacancies'],prior['hires'],strict=True):
            pressure=Fraction(v*p['vacancy_gain_bps'],max(1,v+h))-Fraction(unemployed*p['unemployment_gain_bps'],max(1,prior['workforce']))+wage_indexation(c,pi)
            move=int(Fraction(w,10000)*pressure)
            if move<0:move=int(Fraction(move*(10000-p['downward_rigidity_bps']),10000))
            cap=w*p['max_change_bps']//10000
            wages.append(max(p['floor_cents'],min(p['cap_cents'],w+max(-cap,min(cap,move)))))
    for r in c.nominal_shocks or []:
        if r['kind']=='wage' and r['step']==step:
            for f in range(r['sector']*c.firms_per_sector,(r['sector']+1)*c.firms_per_sector):wages[f]=r['value']
    return wages


def reservation(p,skill):
    # Skills are existing finite floats; convert to a stable decimal rational.
    return _reservation(p['reservation_cents'],p['reservation_skill_bps'],float(skill))


@lru_cache(maxsize=65536)
def _reservation(cents,skill_bps,skill):
    # Pure function of immutable scalars; cached because it is evaluated per
    # worker per vacancy. Identical result to the uncached exact-rational form.
    return ceil(Fraction(cents)*(1+Fraction(skill_bps,10000)*max(0,Fraction(str(skill))-1)))


def substitute(c,state,draws):
    """Explicit alternative goods: redirect at most one desired unit per pair.

    This is desired demand only; ordinary inventory and cash clearing still
    decide actual purchases. No extra RNG, no extra total desired units.
    """
    p=c.expectation_policy;rows=[]
    if p is None:return rows
    for row in p['substitution_pairs']:
        a,b=row['source'],row['destination'];nf=c.firms_per_sector
        prices=[]
        for k in (a,b):
            active=[int(state.prices[f]) for f in range(k*nf,(k+1)*nf) if state.firm_active[f] and state.inventory[f]>0]
            prices.append(min(active) if active else None)
        x,y=prices
        if y is None or x is not None and y*10000>x*(10000-row['discount_bps']):continue
        for h in range(len(state.household_cash)):
            if draws[a][0][h] and not draws[b][0][h] and int(state.household_cash[h])>=y:
                draws[a][0][h]=False;draws[b][0][h]=True
                rows.append(dict(household=h,source=a,destination=b,source_quote=x,destination_quote=y))
    return rows


def indices(c,period,prices,history):
    p=c.price_indices
    if p is None:return None
    ns=len(c.sectors);nf=c.firms_per_sector;cash=[0]*ns;cons=[0]*ns;gross=[0]*ns;units=[0]*ns
    for e in period.physical_transactions:
        if e['kind']=='consumer_sale':k=e['firm']//nf;cash[k]+=e['price_cents'];cons[k]+=e['units']
        elif e['kind']=='manufacture':k=e['firm']//nf;units[k]+=e['units'];gross[k]+=e['units']*int(prices[e['firm']])
    refs=[s.price_cents for s in c.sectors]
    def basket(weights,values,qty):
        missing=[k for k,w in enumerate(weights) if w and not qty[k]]
        if missing:return None,missing
        return sum(Fraction(w*v,q) for w,v,q in zip(weights,values,qty) if w)/sum(w*r for w,r in zip(weights,refs)),missing
    ci,cm=basket(p['consumer_basket_units'],cash,cons);pi,pm=basket(p['producer_basket_units'],gross,units)
    denom=sum(q*r for q,r in zip(units,refs));de=Fraction(sum(gross),denom) if denom else None
    result=dict(consumer_units=cons,consumer_cash=cash,producer_units=units,producer_quote_value=gross,cpi_missing_sectors=cm,ppi_missing_sectors=pm)
    previous=history[-1]['indices'] if history else None
    for label,v in [('cpi',ci),('ppi',pi),('gross_output_deflator',de)]:
        result[label+'_ratio']=[v.numerator,v.denominator] if v is not None else None
        result[label+'_index_bps']=floor(v*10000) if v is not None else None
        old=previous[label+'_ratio'] if previous else None
        result[label+'_inflation_bps']=floor((v/Fraction(*old)-1)*10000) if v is not None and old and old[0] else None
    m=period.metrics;workers=m['employed'];result['real_wage_per_worker_cents']=floor(Fraction(m['wages_cents'],workers)/ci) if workers and ci else None
    result['real_disposable_income_cents']=floor(Fraction(m['disposable_income_total_cents'])/ci) if ci else None
    return result


def validate_history(state,c):
    from civitas.macro_closure import get as closure
    h=state.nominal_history
    if not enabled(c):
        if h is not None:raise ValueError('unexpected nominal history')
        return
    if type(h) is not list or len(h)!=state.step:raise ValueError('nominal history length mismatch')
    nf=len(state.prices)
    for t,r in enumerate(h):
        if type(r) is not dict or set(r)!={'step','wages','vacancies','hires','workforce','employed','forecast','indices','closing_prices'}|({'public_employed'} if closure(c,'wage_slack') else set()) or r['step']!=t:
            raise ValueError('invalid nominal observation history')
        if type(r['closing_prices']) is not list or len(r['closing_prices'])!=nf or any(type(x) is not int or x<=0 for x in r['closing_prices']):raise ValueError('invalid historical price stock')
        for k in ('workforce','employed'):bounded(r[k],k,0,c.population)
        if closure(c,'wage_slack') and bounded(r['public_employed'],'public_employed',0,c.population)+r['employed']>r['workforce']:raise ValueError('employment exceeds workforce')
        if r['employed']>r['workforce']:raise ValueError('employment exceeds workforce')
        if c.wage_policy is not None:
            for k in ('wages','vacancies','hires'):
                if type(r[k]) is not list or len(r[k])!=nf or any(type(v) is not int or v<0 for v in r[k]):raise ValueError('invalid historical labor record')
            if r['wages']!=opening_wages(c,h[max(0,t-1):t],t) or sum(r['hires'])!=r['employed']:raise ValueError('nominal wage history mismatch')
        elif any(r[k] is not None for k in ('wages','vacancies','hires')):raise ValueError('unexpected wage history')
        if r['forecast']!=opening_forecast(c,h[max(0,t-1):t]):raise ValueError('nominal expectation history mismatch')
        if (r['indices'] is not None)!=(c.price_indices is not None):raise ValueError('price index history mode mismatch')
        if c.price_indices is not None:
            from civitas.nominal_index_audit import validate_record
            validate_record(c,r['indices'],h[t-1]['indices'] if t else None)
    if h and h[-1]['closing_prices']!=[int(x) for x in state.prices]:raise ValueError('closing nominal quote history mismatch')


def audit_period(c,state,period,old_prices,history):
    """Independent executed-flow input checks and nominal accounting."""
    m=period.metrics;nf=c.firms_per_sector
    def require(ok,message):
        if not ok:raise AssertionError(message)
    if c.quote_policy is not None:
        q=m['firm_quote_decisions'];demand=m['funded_unmet_quotes'];unmet=Counter();seen=set();sold=Counter();produced={}
        multi=bool((c.macro_behaviour_policy or {}).get('consumption'))  # R2 multi-unit budgets
        for i,d in enumerate(demand):
            h,k,f=d['household'],d['sector'],d['firm']
            require(((h,k,i) if multi else (h,k)) not in seen and f//nf==k and d['quote']==old_prices[f] and d['budget']>=d['quote'],'invalid funded unmet quote')
            seen.add((h,k,i) if multi else (h,k))
        from civitas.macro_closure import price_pressure
        unmet.update(price_pressure(m.get('unfilled_orders'),demand))
        require(len(demand)<=m['unmet_stock_demand_units'],'unmet quote exceeds funded stock shortages')
        for e in period.physical_transactions:
            if e['kind'] in ('consumer_sale','public_purchase','export_sale'):sold[e['firm']]+=e['units']
            elif e['kind'] in ('intermediate_use','input_dispatch'):sold[e['supplier']]+=e['units']
            elif e['kind']=='manufacture':produced[e['firm']]=(e['units'],e['basis_cents'])
        require(set(q)=={str(f) for f in range(len(old_prices)) if state.firm_active[f]},'quote decision identity differs')
        from civitas.macro_closure import quote_policy
        p=quote_policy(c,state.step-1,m.get('business_cycle_plans'));forecast=opening_forecast(c,history)
        extra=max(0,forecast)*c.expectation_policy['cost_expectation_bps']//10000 if c.expectation_policy is not None else 0
        for key,row in q.items():
            f=int(key);n,cost=produced.get(f,(0,0));k=f//nf
            peers=[int(old_prices[i]) for i in range(k*nf,(k+1)*nf) if i!=f and state.firm_active[i]]
            require(row['current']==int(old_prices[f]) and row['stock']==int(state.inventory[f]) and row['sold']==sold[f] and row['unmet']==unmet[f] and row['produced']==n and (not n or row['cost']==cost) and row['peer']==(min(peers) if peers else None),'quote input differs from actual stocks/flows')
            # Reconstruct the economic target directly from the independent inputs.
            cur=row['current'];stock=row['stock'];t=p['inventory_target_units'][f]
            a=Fraction(p['shortage_gain_bps']*unmet[f]*cur,10000*max(1,sold[f]+unmet[f]))
            b=Fraction(p['inventory_gain_bps']*max(-t if 'low_stock_raises_price' in p else 0,stock-t)*cur,10000*max(1,stock+t))
            z=Fraction(min(10000,p['cost_pass_bps']+extra)*(cost*(10000+p['markup_bps'][f])-cur*10000*n),100000000*n) if n else 0
            comp=Fraction(p['competition_bps']*max(0,cur-min(peers)),10000) if peers else 0
            change=int((a-b+z-comp)*Fraction(10000-p['stickiness_bps'][f],10000)+Fraction(p.get('drift_bps',0)*cur,10000))+sum(p.get('surcharge_cents',[0]*nf*len(c.sectors))[f:f+1]);limit=cur*p['max_change_bps']//10000
            wanted=min(p['cap_cents'],max(c.price_floor_cents,cur+min(limit,max(-limit,change))))
            require(row['next']==wanted==int(state.prices[f]),'quote transition differs from rational oracle')
    if c.wage_policy is not None:
        market=m['wage_market'];offers=opening_wages(c,history);hires=Counter();cash=Counter()
        for i,f in enumerate(state.last_employment):
            if f<0:continue
            f=int(f);require(state.participation[i] and offers[f]>=reservation(c.wage_policy,state.skills[i,f//nf]),'ineligible worker match')
            hires[f]+=1;cash[f,int(state.household_of_agent[i])]+=offers[f]
        paid=Counter()
        for e in period.transactions:
            if e['reason']=='wages':paid[e['source_id'],e['destination_id']]+=e['cents']
        require(+cash==paid and market['offers']==offers and market['hires']==[hires[f] for f in range(len(offers))],'payroll or wage offer differs')
        require(all(a>=b and v==a-b for a,b,v in zip(market['funded_slots'],market['hires'],market['vacancies'],strict=True)),'vacancy reconciliation differs')
    if c.price_indices is not None:
        from civitas.nominal_index_audit import audit as audit_indices
        audit_indices(c,period,old_prices,history)
        i=m['price_indices']
        require(sum(i['consumer_cash'])==m['macro_nominal_consumption_cents'] and sum(i['producer_quote_value'])==m['macro_nominal_gross_output_quote_cents'],'price index transaction weights differ')
    if c.expectation_policy is not None:
        e=m['nominal_expectations'];require(e['forecast_bps']==opening_forecast(c,history),'forecast differs from lagged history')
        require(e['information_step']==(state.step-2 if state.step>1 else None),'future information in nominal forecast')
        seen=set();pairs={(r['source'],r['destination']):r['discount_bps'] for r in c.expectation_policy['substitution_pairs']}
        for r in e['substitutions']:
            k=(r['source'],r['destination']);key=(r['household'],k)
            require(k in pairs and key not in seen and (r['source_quote'] is None or r['destination_quote']*10000<=r['source_quote']*(10000-pairs[k])),'invalid substitute demand')
            seen.add(key)
