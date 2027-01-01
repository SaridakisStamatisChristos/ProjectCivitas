"""M3.3: opening-book lending quotes, in bps per simulation period.

A bank's reserve target is a pricing assumption, not a new hard reserve
requirement. Its funding floor is the maximum of the configured policy,
legacy credit floor and available facility/interbank quote. A proportional
liquidity premium and a loan-loss premium are added; the markup scales
inversely with configured bank count (a competition proxy, not a market
clearing auction). Quotes are fixed for the entire current period.
"""
from civitas.monetary_ledger import bounded

FIELDS={'reserve_target_bps','liquidity_premium_bps','loss_premium_bps','markup_bps','cap_bps'}


def validate(scenario):
    p=scenario.market_rate_policy
    if not scenario.central_bank_enabled or scenario.central_bank_rate_bps is None:
        raise ValueError('market pricing requires an explicit central-bank policy rate')
    if type(p) is not dict or set(p)!=FIELDS:
        raise ValueError('invalid market rate policy')
    for key in FIELDS:bounded(p[key],key,0,10000)
    floors=[scenario.central_bank_rate_bps,scenario.credit_interest_bps,scenario.credit_rate_shock_bps]
    for raw in (scenario.central_bank_facility,scenario.deposit_funding):
        if raw is not None:floors.append(raw['rate_bps'])
    if scenario.portfolio_policy is not None:floors.extend(scenario.portfolio_policy[k] for k in ("demand_rate_bps","savings_rate_bps"))
    if any(x is not None and x>p['cap_bps'] for x in floors):
        raise ValueError('rate cap below funding floor')


def quote_rows(state,scenario):
    from civitas.foreign import credit_spread
    p=scenario.market_rate_policy;b=state.deposit_bridge
    from civitas.monetary_rule import effective_rate
    floor=max(effective_rate(scenario,state.step,b.policy_history),scenario.credit_rate_at(state.step),
              *[x['rate_bps'] for x in (scenario.central_bank_facility,scenario.deposit_funding) if x is not None])
    if scenario.portfolio_policy is not None:floor=max(floor,scenario.portfolio_policy["demand_rate_bps"],scenario.portfolio_policy["savings_rate_bps"])
    rows={};positions=b.ledger.positions();banks=sorted(b.network.banks) if b.network is not None else ['bank']
    for bank in banks:
        r=sum(x['principal_minor'] for x in positions if x['kind']=='reserve' and x['creditor']==bank)
        d=sum(x['principal_minor'] for x in positions if x['kind']=='deposit' and x['debtor']==bank)
        loans=[x for x in positions if x['id'].startswith('loan:') and x['creditor']==bank]
        principal=sum(x['principal_minor'] for x in loans);loss=sum(x['allowance_minor'] for x in loans)
        target=(d*p['reserve_target_bps']+9999)//10000;short=max(0,target-r)
        liquidity=short*p['liquidity_premium_bps']//max(1,target)
        risk=loss*p['loss_premium_bps']//max(1,principal)
        markup=p['markup_bps']//len(banks)
        rate=min(p['cap_bps'],max(floor,floor+liquidity+risk+markup+credit_spread(scenario,state.step)))
        rows[bank]=dict(reserves=r,deposits=d,principal=principal,allowance=loss,reserve_demand=target,
                        reserve_shortfall=short,funding_floor_bps=floor,liquidity_spread_bps=liquidity,
                        risk_spread_bps=risk,markup_bps=markup,rate_bps=rate)
    return rows


def audit_rows(book,scenario):
    """Independent rational oracle from opening book rather than ledger positions."""
    from fractions import Fraction
    from math import ceil,floor
    from civitas.foreign import credit_spread
    p=scenario.market_rate_policy
    base=scenario.credit_rate_shock_bps if scenario.credit_rate_shock_step is not None and book.step>=scenario.credit_rate_shock_step else scenario.credit_interest_bps
    from civitas.monetary_rule import effective_rate
    rates=[base,effective_rate(scenario,book.step,book.policy_history,audit=True)]
    for policy in (scenario.deposit_funding,scenario.central_bank_facility):
        if policy is not None:rates.append(policy['rate_bps'])
    if scenario.portfolio_policy is not None:rates.extend(scenario.portfolio_policy[k] for k in ("demand_rate_bps","savings_rate_bps"))
    cost=max(rates)
    if book.deposit_banks is not None:books=book.deposit_banks
    else:books={'bank':{'reserves':book.bank['reserves'],'deposits':sum(book.household_cash)+sum(book.household_savings)+sum(book.firm_cash)+book.government_cash+sum(book.foreign),'principal':book.bank_principal,'allowance':sum(v for _,v in book.loan_allowances)}}
    result={}
    for name,b in books.items():
        r,d,n,l=(b[k] for k in ('reserves','deposits','principal','allowance'))
        demand=ceil(Fraction(d*p['reserve_target_bps'],10000));gap=max(0,demand-r)
        liq=floor(Fraction(gap*p['liquidity_premium_bps'],max(1,demand)))
        risk=floor(Fraction(l*p['loss_premium_bps'],max(1,n)))
        markup=floor(Fraction(p['markup_bps'],len(books)))
        result[name]=dict(reserves=r,deposits=d,principal=n,allowance=l,reserve_demand=demand,reserve_shortfall=gap,
            funding_floor_bps=cost,liquidity_spread_bps=liq,risk_spread_bps=risk,markup_bps=markup,
            rate_bps=min(p['cap_bps'],max(cost,cost+liq+risk+markup+credit_spread(scenario,book.step))))
    return result
