"""M7.1: dated appropriations, actual public goods and paid public labor.

Treasury's commercial-bank deposit funds expenditure; the issuer account is
separate. Nondepreciating public infrastructure is a physical capital stock
at acquisition cost. Paid service work is reported in worker-periods, not an
invented market-output quote. Public workers must be otherwise unemployed.
"""
from civitas.monetary_ledger import bounded,claim
from civitas.numeric import add_at, I64_MAX


def validate(c):
    p=c.public_budget
    if p is None:return
    if c.integrated_macro_version!=1 or c.monetary_regime!='endogenous_deposit_v1' or type(p) is not dict or set(p)!={'schema_version','orders','payroll'}:
        raise ValueError('public budget requires integrated deposit economy')
    bounded(p['schema_version'],'public budget schema',1,1)
    if type(p['orders']) is not list or type(p['payroll']) is not list:raise ValueError('invalid public orders')
    for r in p['orders']:
        if type(r) is not dict or set(r)!={'step','sector','units','budget_cents','purpose'}:raise ValueError('invalid appropriation')
        bounded(r['step'],'public appropriation date');bounded(r['sector'],'public purchase sector',0,len(c.sectors)-1)
        bounded(r['units'],'public requested units',1);bounded(r['budget_cents'],'public appropriation')
        if r['purpose'] not in ('consumption','investment') or (r['purpose']=='investment' and (not c.capital_enabled or c.sectors[r['sector']].name!=c.capital_input_sector)):
            raise ValueError('invalid public purchase purpose or investment commodity')
    seen=set()
    for r in p['payroll']:
        if type(r) is not dict or set(r)!={'step','max_workers','wage_cents','budget_cents'}:raise ValueError('invalid public payroll appropriation')
        bounded(r['step'],'public payroll date');bounded(r['max_workers'],'public jobs',0,c.population)
        bounded(r['wage_cents'],'public wage',1);bounded(r['budget_cents'],'public payroll appropriation')
        if r['step'] in seen:raise ValueError('duplicate payroll date')
        seen.add(r['step'])


def validate_state(s,c):
    a=s.public_assets
    if c.public_budget is None:
        if a is not None:raise ValueError('unexpected public assets')
        return
    if type(a) is not dict or set(a)!={'capital_units','capital_basis_cents','workers'}:raise ValueError('invalid public assets schema')
    bounded(a['capital_units'],'public capital units');bounded(a['capital_basis_cents'],'public capital acquisition basis')
    workers=a['workers']
    if type(workers) is not list or any(type(i) is not int or not 0<=i<c.population for i in workers) or workers!=sorted(set(workers)) or any(not s.participation[i] or s.last_employment[i]>=0 for i in workers):raise ValueError('invalid public workforce')
    capital_orders=[r for r in c.public_budget['orders'] if r['purpose']=='investment' and r['step']<s.step]
    if a['capital_units']>sum(r['units'] for r in capital_orders) or a['capital_basis_cents']>sum(r['budget_cents'] for r in capital_orders):raise ValueError('public capital exceeds historical appropriations')
    if s.deposit_bridge is None:
        if s.step!=0 or a!={'capital_units':0,'capital_basis_cents':0,'workers':[]}:raise ValueError('public assets require live deposit ledger')
        return
    paid=-sum(p.delta for e in s.deposit_bridge.ledger.events if e.reference=='fiscal_capital_purchase' for p in e.postings if p.account==claim('government:0','asset'))
    if paid!=a['capital_basis_cents'] or bool(a['capital_units'])!=bool(paid):raise ValueError('public capital basis differs from paid acquisition journal')
    r=next((x for x in c.public_budget['payroll'] if x['step']==s.step-1),None)
    if len(workers)>(min(r['max_workers'],r['budget_cents']//r['wage_cents']) if r else 0):raise ValueError('public employment exceeds dated appropriation')
    wage_paid=-sum(p.delta for e in s.deposit_bridge.ledger.events if e.step==s.step-1 and e.reference=='fiscal_public_wages' for p in e.postings if p.account==claim('government:0','asset'))
    if wage_paid!=len(workers)*(r['wage_cents'] if r else 0):raise ValueError('public payroll differs from journal')


def payroll(s,c,wages,income):
    r=next((r for r in c.public_budget['payroll'] if r['step']==s.step),None)
    opening=s.gov_cash;workers=[];paid=0
    if r is not None:
        wage=r['wage_cents']
        for i in range(len(s.last_employment)):
            if len(workers)>=r['max_workers'] or wage>min(r['budget_cents']-paid,s.gov_cash):break
            if not s.participation[i] or s.last_employment[i]>=0:continue
            h=int(s.household_of_agent[i])
            if wage>min(s.deposit_bridge.payment_bound(s,'government',0,'household',h),I64_MAX-int(wages[h]),I64_MAX-int(income[h])):continue
            s.transfer('government',0,'household',h,wage,'fiscal_public_wages');add_at(wages,h,wage);add_at(income,h,wage)
            workers.append(i);paid+=wage
    s.public_assets['workers']=workers
    return dict(order=r,opening_cash=opening,closing_cash=s.gov_cash,workers=workers,paid=paid,
                unfilled=(r['max_workers'] if r else 0)-len(workers),unspent=(r['budget_cents'] if r else 0)-paid)


def procure(s,c,sold,revenue,cogs):
    from civitas.macro_closure import competitive,rank_sellers
    rows=[];nf=c.firms_per_sector
    for i,r in enumerate(c.public_budget['orders']):
        if r['step']!=s.step:continue
        row=dict(order=i,**r,opening_cash=s.gov_cash,paid=0,delivered=0)
        candidates=sorted((f for f in range(r['sector']*nf,(r['sector']+1)*nf) if s.firm_active[f]),key=lambda f:(int(s.prices[f]),f))
        shared=competitive(c,s,candidates) if 'price_band_bps' in (c.macro_closure_policy or {}) and candidates else []
        candidates=rank_sellers(c,s,candidates) or candidates
        investment=r['purpose']=='investment'
        for f in candidates:
            price=int(s.prices[f]);available=int(s.inventory[f])
            budget=min(r['budget_cents']-row['paid'],s.gov_cash,s.deposit_bridge.payment_bound(s,'government',0,'firm',f),I64_MAX-int(revenue[f]))
            limit=(I64_MAX-s.public_assets['capital_units']) if investment else (I64_MAX-int(s.cumulative_consumption[r['sector']]))
            if investment:budget=min(budget,I64_MAX-s.public_assets['capital_basis_cents'])
            n=min(r['units']-row['delivered'],available,budget//price,limit,I64_MAX-int(sold[f]))
            if f in shared:
                # Orders are split in proportion to stock instead of emptying one firm.
                left=sum(int(s.inventory[g]) for g in shared)
                n=min(n,-(-(r['units']-row['delivered'])*available//left)) if left else n
                shared.remove(f)
            if not n:continue
            value=n*price;basis=int(s.firm_inventory_basis_cents[f])*n//available
            s.transfer('government',0,'firm',f,value,'fiscal_capital_purchase' if investment else 'fiscal_procurement')
            s.inventory[f]-=n;s.firm_inventory_basis_cents[f]-=basis
            add_at(sold,f,n);add_at(revenue,f,value);add_at(cogs,f,basis)
            if investment:
                s.public_assets['capital_units']+=n;s.public_assets['capital_basis_cents']+=value
            else:add_at(s.cumulative_consumption,r['sector'],n)
            s.physical_events.append(dict(kind='public_purchase',firm=f,order=i,purpose=r['purpose'],units=n,basis_cents=basis,price_cents=value))
            row['paid']+=value;row['delivered']+=n
        row.update(unspent=r['budget_cents']-row['paid'],unfilled=r['units']-row['delivered'],closing_cash=s.gov_cash)
        rows.append(row)
    return rows


def measurements(c,s,rows,payroll,private,workforce,cogs):
    consumption=[r for r in rows if r['purpose']=='consumption'];investment=[r for r in rows if r['purpose']=='investment'];n=len(payroll['workers'])
    return dict(fiscal_procurement_cents=sum(r['paid'] for r in consumption),government_final_consumption_units=sum(r['delivered'] for r in consumption),
                government_final_consumption_by_sector={q.name:sum(r['delivered'] for r in consumption if r['sector']==i) for i,q in enumerate(c.sectors)},
                fiscal_public_investment_cents=sum(r['paid'] for r in investment),government_public_capital_added_units=sum(r['delivered'] for r in investment),
                government_public_capital_stock_units=s.public_assets['capital_units'],government_public_capital_basis_cents=s.public_assets['capital_basis_cents'],
                fiscal_public_wages_cents=payroll['paid'],public_service_worker_periods=n,public_employed=n,total_employed=private+n,total_unemployed=workforce-private-n,
                firm_public_procurement_cogs_cents=cogs,public_budget_orders=rows,public_payroll=payroll)


def phase_inputs(p,opening,name):
    phase=next(x for x in p.metrics['macro_chronology']['phases'] if x['phase']==name)
    cash=opening.government[0]
    for e in p.transactions[:phase['streams']['cash']['start']]:
        if e['source']=='government':cash-=e['cents']
        if e['destination']=='government':cash+=e['cents']
    # Central bank operations occur at closing, and protection at resolution.
    events=p.physical_transactions[phase['streams']['physical']['start']:phase['streams']['physical']['stop']]
    tx=p.transactions[phase['streams']['cash']['start']:phase['streams']['cash']['stop']]
    return cash,events,tx


def audit(c,p,opening,s):
    """Independent order/appropriation and actual cash/physical trace reconciliation."""
    m=p.metrics;step=m['macro_chronology']['opening_step']
    cash,events,tx=phase_inputs(p,opening,'government_payroll')
    r=next((r for r in c.public_budget['payroll'] if r['step']==step),None);workers=s.public_assets['workers'];paid=sum(e['cents'] for e in tx)
    if events or any(e['reason']!='fiscal_public_wages' for e in tx) or (not r and workers) or len(tx)!=len(workers) or (r and (paid>min(cash,r['budget_cents']) or len(workers)>r['max_workers'])):raise AssertionError('public payroll appropriation exceeded')
    if [(e['destination_id'],e['cents']) for e in tx]!=[(int(s.household_of_agent[i]),r['wage_cents']) for i in workers] or any(s.last_employment[i]>=0 or not s.participation[i] for i in workers):raise AssertionError('unfunded or duplicated service labor')
    wanted=dict(order=r,opening_cash=cash,closing_cash=cash-paid,workers=workers,paid=paid,unfilled=(r['max_workers'] if r else 0)-len(workers),unspent=(r['budget_cents'] if r else 0)-paid)
    if m['public_payroll']!=wanted or m['public_service_worker_periods']!=len(workers) or m['total_employed']!=m['employed']+len(workers) or m['total_unemployed']!=m['labor_force']-m['total_employed']:raise AssertionError('public employment report differs')
    cash,events,tx=phase_inputs(p,opening,'government_procurement')
    if any(e['kind']!='public_purchase' for e in events) or any(e['reason'] not in ('fiscal_procurement','fiscal_capital_purchase') for e in tx):raise AssertionError('unexpected procurement phase event')
    if [(e['firm'],e['price_cents'],e['purpose']) for e in events]!=[(e['destination_id'],e['cents'],'investment' if e['reason']=='fiscal_capital_purchase' else 'consumption') for e in tx]:raise AssertionError('public delivery not paid')
    expected=[];seen=[]
    for i,r in enumerate(c.public_budget['orders']):
        if r['step']!=step:continue
        rows=[e for e in events if e['order']==i];seen+=rows
        n=sum(e['units'] for e in rows);paid=sum(e['price_cents'] for e in rows)
        if n>r['units'] or paid>min(cash,r['budget_cents']) or any(e['firm']//c.firms_per_sector!=r['sector'] or e['purpose']!=r['purpose'] for e in rows):raise AssertionError('appropriation or funding exceeded')
        expected.append(dict(order=i,**r,opening_cash=cash,paid=paid,delivered=n,unspent=r['budget_cents']-paid,unfilled=r['units']-n,closing_cash=cash-paid));cash-=paid
    if seen!=events or expected!=m['public_budget_orders']:raise AssertionError('public budget replay differs')


def cash_statement(p):
    """Two Treasury accounts, one consolidated cash-flow statement.

    Debt principal is financing, not revenue or government consumption. Bank
    deposit loss is a valuation change. Sweeps are internal reclassifications.
    Coupon accrual and creditor-approved writeoffs change debt without cash.
    """
    from collections import Counter
    from civitas.resolution_audit import deltas
    op,cl=(p.metrics['macro_chronology'][k]['book'] for k in ('opening','closing'))
    def cash(b):return b['government_cash_cents']+b.get('issuer_treasury_deposit_cents',0)
    receipts=Counter();expenses=Counter()
    for e in p.transactions:
        if e['source']=='government':expenses[e['reason']]+=e['cents']
        if e['destination']=='government':receipts[e['reason']]+=e['cents']
    protection=sum(r['paid'] for r in p.bank_transactions if r['kind']=='funded_deposit_protection')
    if protection:expenses['funded_deposit_protection']+=protection
    valuation=sum(n for i,n in deltas(p.bank_transactions) if i=='government:0')+protection
    issued=redeemed=sweep=interest_paid=accrued=principal_writeoff=coupon_writeoff=0
    for r in p.metrics.get('central_bank_operations',[]):
        if r['status']!='settled':continue
        k=r['kind']
        if k in ('omo_issue','omo_household_issue'):
            # A discount is interest paid in advance on the face value borrowed.
            discount=r['face']-r['cash'];issued+=r['face'];interest_paid+=discount;accrued+=discount
        elif k in ('omo_redeem','omo_household_redeem'):redeemed+=r['cash']
        elif k=='omo_coupon_accrue':accrued+=r['accrued']
        elif k=='omo_coupon_service':redeemed+=r['principal_paid'];interest_paid+=r['coupon_paid']
        elif k=='omo_restructure':principal_writeoff+=r['principal_writeoff'];coupon_writeoff+=r['coupon_writeoff']
        elif k=='treasury_sweep_in':sweep+=r['cents']
        elif k=='treasury_sweep_out':sweep-=r['cents']
    primary=sum(receipts.values())-sum(expenses.values())
    if cash(op)+primary+issued-redeemed-interest_paid+valuation!=cash(cl):raise AssertionError('consolidated Treasury cash-flow statement does not reconcile')
    if op.get('market_treasury_bill_debt_cents',0)+issued-redeemed+accrued-interest_paid-principal_writeoff-coupon_writeoff!=cl.get('market_treasury_bill_debt_cents',0):raise AssertionError('Treasury principal financing bridge differs')
    return dict(opening_commercial_cash=op['government_cash_cents'],opening_issuer_cash=op.get('issuer_treasury_deposit_cents',0),
                closing_commercial_cash=cl['government_cash_cents'],closing_issuer_cash=cl.get('issuer_treasury_deposit_cents',0),
                receipts=dict(receipts),expenses=dict(expenses),primary_cash_balance=primary,net_financing=issued-redeemed,
                principal_issued=issued,principal_redeemed=redeemed,interest_paid=interest_paid,net_sweep_to_issuer=sweep,deposit_valuation_change=valuation,
                closing_debt=cl.get('market_treasury_bill_debt_cents',0),cash_discrepancy=0,**({'coupon_accrued':accrued,'principal_writeoff':principal_writeoff,'coupon_writeoff':coupon_writeoff} if any((accrued,principal_writeoff,coupon_writeoff,interest_paid)) else {}))
