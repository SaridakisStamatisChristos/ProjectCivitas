"""M5.3 bounded replacement and demand-led expansion of physical capital."""
from civitas.monetary_ledger import bounded
from civitas.numeric import I64_MAX


def validate(c):
    p=c.investment_policy
    if p is None:return
    if c.integrated_macro_version!=1 or not c.capital_enabled or c.monetary_regime!='endogenous_deposit_v1' or type(p) is not dict or set(p)!={'min_sales_bps','max_credit_rate_bps','require_operating_surplus'}:
        raise ValueError('investment policy requires integrated endogenous-deposit physical capital model')
    for key in ('min_sales_bps','max_credit_rate_bps'):bounded(p[key],key,0,10000)
    if type(p['require_operating_surplus']) is not bool:raise ValueError('explicit investment surplus rule required')


def need(policy,current,target,depreciated,produced,sold,surplus,c=None,step=0):
    from civitas.macro_closure import capital_order
    expand=sold*10000>=policy['min_sales_bps']*max(1,produced) and (not policy['require_operating_surplus'] or surplus>=0)
    return capital_order(c,target,current,depreciated,expand,step)


def settlement_bound(state,buyer,seller,budget,headroom):
    """Maximum affordable value and maximum reserve-constrained loan headroom.

    Remote origination delivers reserves to the buyer's bank. Local credit
    creates only a deposit. No reserve creation is assumed by a commercial
    bank. The engine buys only after this preflight.
    """
    b=state.deposit_bridge
    src=b._checked_deposit(state,'firm',buyer);dst=b._checked_deposit(state,'firm',seller)
    limit=I64_MAX-int(state.firm_cash[seller]);total=budget+headroom
    headroom=min(headroom,I64_MAX-int(state.firm_cash[buyer]))
    if b.network is not None:
        x,y=b.deposit_adapter(src).bank,b.deposit_adapter(dst).bank
        if x!=y:
            reserves=b.network.reserve_balances();remote=b.credit_bank(src)!=x
            # If remote credit delivers the shortfall, payment of the
            # originally budgeted amount must still be reserve funded.
            if remote:headroom=min(headroom,I64_MAX-reserves[x])
            if remote and reserves[x]<budget:
                total=min(total,reserves[x])
            else:total=min(total,reserves[x]+headroom if remote else reserves[x])
            limit=min(limit,I64_MAX-reserves[y])
    return min(total,budget+headroom,limit)


def audit(period,c,opening_physical,opening_book,cash_cut=None):
    """Independent executed-flow and decision oracle, in integer units."""
    from collections import Counter
    from civitas.macro_closure import capital_order, capital_target
    plans=period.metrics['investment_plans'];units=Counter();spent=Counter();dep=Counter();produced=Counter();sold=Counter();cost=Counter();wages=Counter();revenue=Counter();interest=Counter();cash_purchases=Counter()
    for e in period.physical_transactions:
        k=e['kind']
        if k=='convert_capital':
            f=e['buyer'];units[f]+=e['units'];spent[f]+=e['price_cents']
            if e['supplier']!=f:cash_purchases[f,e['supplier']]+=e['price_cents']
        elif k=='depreciate':dep[e['firm']]+=e['units']
        elif k=='manufacture':produced[e['firm']]+=e['units'];cost[e['firm']]+=e['basis_cents']
        elif k in ('consumer_sale','public_purchase','export_sale'):sold[e['firm']]+=e['units']
        elif k in ('intermediate_use','input_dispatch'):sold[e['supplier']]+=e['units']
    actual=Counter()
    # Interest enters the decision only if paid before the investment phase: the
    # plan is formed at that point and cannot use later payments (for example a
    # liquidation or resolution later in the same period). The cut-off is the
    # engine's recorded position of the first investment-phase cash event.
    cut=cash_cut
    for i,e in enumerate(period.transactions):
        k=e['reason'];n=e['cents']
        if k in ('sale','intermediate_purchase','fiscal_procurement','fiscal_capital_purchase','export_sale'):revenue[e['destination_id']]+=n
        if k in ('wages','resource_fee','import_payment'):wages[e['source_id']]+=n
        if k=='bank_interest_payment' and (cut is None or i<cut):interest[e['source_id']]+=n
        if k=='capital_purchase':actual[e['source_id'],e['destination_id']]+=n
    if actual!=cash_purchases:raise AssertionError('investment settlement differs from physical capital purchase')
    policy=c.investment_policy
    for f,row in plans.items():
        f=int(f);n=row['expected_output'];target=capital_target(c,n,row['rate_bps'])
        current=opening_physical.capital[f]-dep[f]
        # Reentry starts with zero physical stock; opening stock is authoritative.
        surplus=revenue[f]-(cost[f] if produced[f] else wages[f])-interest[f]
        expansion=(sold[f]*10000>=policy['min_sales_bps']*max(1,produced[f]) and (not policy['require_operating_surplus'] or surplus>=0))
        wanted=capital_order(c,target,current,dep[f],expansion,opening_book.step)
        if (row['target'],row['opening_after_depreciation'],row['depreciated'],row['produced'],row['sold'],row['operating_surplus'],row['requested_units'])!=(target,current,dep[f],produced[f],sold[f],surplus,wanted):
            raise AssertionError('investment demand differs from independent executed-flow oracle')
        if (units[f],spent[f])!=(row['acquired_units'],row['acquisition_value']) or units[f]>wanted:
            raise AssertionError('investment plan exceeds funded physical acquisition')
    for e in period.financial_transactions:
        if e['kind']=='originate' and e.get('purpose')!='refinancing':
            f=str(e['borrower_firm'])
            if f not in plans or e['rate_bps']!=plans[f]['rate_bps'] or e['rate_bps']>policy['max_credit_rate_bps']:
                raise AssertionError('investment borrowing exceeds rate authorization')
