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


def need(policy,current,target,depreciated,produced,sold,surplus):
    replacement=max(0,min(depreciated,target-current))
    expand=sold*10000>=policy['min_sales_bps']*max(1,produced) and (not policy['require_operating_surplus'] or surplus>=0)
    return max(0,target-current) if expand else replacement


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


def audit(period):
    plans=period.metrics['investment_plans'];units={int(f):0 for f in plans};spent={int(f):0 for f in plans}
    for e in period.physical_transactions:
        if e['kind']=='convert_capital':
            f=e['buyer'];units[f]+=e['units'];spent[f]+=e['price_cents']
    for f,row in plans.items():
        if units[int(f)]!=row['acquired_units'] or spent[int(f)]!=row['acquisition_value'] or units[int(f)]>row['requested_units']:
            raise AssertionError('investment plan exceeds funded physical acquisition')
