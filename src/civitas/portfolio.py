"""M5 household liquid-wealth targets and pooled deposit products.

The savings account has one maturity clock, reset only by a successful
household top-up. Emergency redemption is capped by a fraction of opening
savings while immature, and is freely available at maturity. Interest is
credited on opening balances once per period; no interest on current-period
contributions. These are stylized contracts, not individual term tranches.
"""
from civitas.monetary_ledger import bounded, claim, equity, Posting
from civitas.numeric import I64_MAX

FIELDS={'income_saving_bps','wealth_target_bps','term_periods','early_release_bps','demand_rate_bps','savings_rate_bps'}
INTEREST_REASONS={'household':'bank_demand_interest','savings':'bank_savings_interest'}

def validate(c):
    p=c.portfolio_policy
    if p is None:return
    if c.monetary_regime!='endogenous_deposit_v1' or type(p) is not dict or not FIELDS<=set(p)<=FIELDS|{'currency_target_bps','currency_trade_cap_cents'}:
        raise ValueError('portfolio requires endogenous deposit settlement and complete policy')
    if set(p)-FIELDS:
        if set(p)-FIELDS!={'currency_target_bps','currency_trade_cap_cents'} or not c.central_bank_enabled:raise ValueError('currency allocation requires issuer and complete policy')
        bounded(p['currency_target_bps'],'currency target',0,10000);bounded(p['currency_trade_cap_cents'],'currency trade cap',1)
    for k in FIELDS:bounded(p[k],k,0,10000 if k!='term_periods' else I64_MAX)
    if c.household_savings_rate or c.savings_emergency_food_enabled:
        raise ValueError('portfolio replaces legacy savings and emergency rules')
    if c.savings_essential_sector not in {s.name for s in c.sectors}:
        raise ValueError('portfolio essential sector required')
    if p['term_periods'] and c.fiscal is not None and c.fiscal['savings_share_bps']:
        raise ValueError('term portfolio cannot coexist with direct fiscal savings subscriptions')
    if c.market_rate_policy is not None and max(p['demand_rate_bps'],p['savings_rate_bps'])>c.market_rate_policy['cap_bps']:
        raise ValueError('portfolio rate above lending quote cap')


def contribution(cash,savings,income,floor,p):
    target=(cash+savings)*p['wealth_target_bps']//10000
    return min(max(0,target-savings),max(0,income)*p['income_saving_bps']//10000,max(0,cash-floor))


def redemption_limits(state,p):
    last={}
    for event in state.deposit_bridge.ledger.events:
        if event.reference!='savings_deposit' and not event.reference.startswith('rtgs:saving:'):continue
        for posting in event.postings:
            a=posting.account.split('|')
            if len(a)==4 and a[1].startswith('savings:') and a[3]=='asset' and posting.delta>0:
                last[int(a[1].split(':')[1])]=event.step
    return [int(n)*(10000 if state.step-last.get(h,-p['term_periods'])>=p['term_periods'] else p['early_release_bps'])//10000
            for h,n in enumerate(state.household_savings)]


def can_purchase(state,h,f,price,shortfall):
    """Simulate both legs on detached local reserve balances before any debit."""
    b=state.deposit_bridge
    src=b._checked_deposit(state,'savings',h);wallet=b._checked_deposit(state,'household',h);dst=b._checked_deposit(state,'firm',f)
    cash=int(state.household_cash[h]);savings=int(state.household_savings[h])
    if shortfall>savings or cash+shortfall<price or cash+shortfall>I64_MAX or int(state.firm_cash[f])>I64_MAX-price:return False
    if b.network is None:return True
    reserves=b.network.reserve_balances()
    for a,z,n in ((src,wallet,shortfall),(wallet,dst,price)):
        x,y=b.deposit_adapter(a).bank,b.deposit_adapter(z).bank
        if x!=y and n:
            if reserves[x]<n or reserves[y]>I64_MAX-n:return False
            reserves[x]-=n;reserves[y]+=n
    return True


def credit_interest(state,c,opening):
    b=state.deposit_bridge;p=c.portfolio_policy;paid=[0]*len(opening.household)
    for kind,balances,rate in [('household',opening.household,p['demand_rate_bps']),('savings',opening.savings,p['savings_rate_bps'])]:
        reason=INTEREST_REASONS[kind]
        for h,amount in enumerate(balances):
            n=amount*rate//10000
            if not n:continue
            ident=b._checked_deposit(state,kind,h);r=b.ledger.position(ident)
            b.ledger.transact(sequence=b.ledger.next_sequence,step=state.step,kind='deposit_interest_credit',reference=reason,
                postings=(Posting(claim(ident,'asset'),n),Posting(claim(ident,'liability'),-n),Posting(equity(r['creditor'],'CIV'),-n),Posting(equity(r['debtor'],'CIV'),n)))
            b._sync(state,kind,h,ident);b._trace(state,'bank',0,kind,h,n,reason);paid[h]+=n
    return paid


def audit_interest(opening,period,p):
    from fractions import Fraction
    expected=[]
    for kind,balances,rate in [('household',opening.household,p['demand_rate_bps']),('savings',opening.savings,p['savings_rate_bps'])]:
        for h,v in enumerate(balances):
            n=int(Fraction(v*rate,10000))
            if n:expected.append(dict(source='bank',source_id=0,destination=kind,destination_id=h,cents=n,reason=INTEREST_REASONS[kind]))
    actual=[t for t in period.transactions if t['reason'] in INTEREST_REASONS.values()]
    if actual!=expected:raise AssertionError('opening balance deposit interest differs from contract')


def audit_access(opening,period,c,limits):
    """Independent customer-flow replay of the contractual redemption limit.

    Maturity history is derived from the actual deposit journal before opening;
    withdrawal must immediately fund a real essential-goods purchase. The
    saving target is independently reconstructed at the declared boundary.
    """
    from fractions import Fraction
    cash=list(opening.household);saved=list(opening.savings);income=[0]*len(cash)
    withdrawn=[0]*len(cash);txs=period.transactions
    for i,tx in enumerate(txs):
        if tx['reason']=='savings_withdrawal':
            h=tx['source_id'];n=tx['cents'];withdrawn[h]+=n
            if withdrawn[h]>limits[h] or i+1==len(txs):raise AssertionError('contractual redemption limit exceeded')
            next_tx=txs[i+1]
            if (next_tx['reason']!='sale' or next_tx['source_id']!=h or next_tx['cents']!=cash[h]+n or
                    c.sectors[next_tx['destination_id']//c.firms_per_sector].name!=c.savings_essential_sector):
                raise AssertionError('term redemption did not fund essential purchase')
        if i==period.metrics['portfolio_savings_offset']:break
        n=tx['cents'];a,b=tx['source'],tx['destination'];x,y=tx['source_id'],tx['destination_id']
        if a=='household':cash[x]-=n
        if b=='household':cash[y]+=n
        if a=='savings':saved[x]-=n
        if b=='savings':saved[y]+=n
        if tx['reason'] in ('wages','fiscal_public_wages','fiscal_unemployment_benefit','transfer','dividend','fiscal_transfer'):income[y]+=n
        if tx['reason'] in ('wage_tax','fiscal_social_contribution'):income[x]-=n
    if c.deposit_cross_bank_savings:return # independently replayed by queue oracle
    p=c.portfolio_policy;expected=[]
    for h,(a,b,v) in enumerate(zip(cash,saved,income)):
        target=int(Fraction((a+b)*p['wealth_target_bps'],10000))
        n=min(max(0,target-b),int(Fraction(max(0,v)*p['income_saving_bps'],10000)),max(0,a-c.household_liquidity_floor_cents))
        if n:expected.append((h,n))
    if expected!=[(tx['source_id'],tx['cents']) for tx in txs if tx['reason']=='savings_deposit']:
        raise AssertionError('portfolio contribution differs from boundary income and wealth')


def note_orders(c,step,cash,notes,reserves):
    """Target redeemable currency from funded liquid balances at closing.

    This is a conservative liquidity allocation, not retail note tender.
    Redemption restores demand-deposit liquidity for subsequent periods.
    Stable household ordering makes limited-reserve allocation explicit.
    """
    from civitas.household_bills import bank
    p=c.portfolio_policy or {};target=p.get('currency_target_bps')
    if target is None:return []
    cap=p['currency_trade_cap_cents'];floor=c.household_liquidity_floor_cents
    rows=[];reserve=dict(reserves)
    for h,(a,w) in enumerate(zip(cash,notes,strict=True)):
        total=a+w;desired=min(total*target//10000,max(0,total-floor));b=bank(h,reserve)
        gap=desired-w;r=reserve[b]
        if gap>0:n=min(gap,cap,a,r,I64_MAX-w)
        else:n=-min(-gap,cap,w,I64_MAX-a,I64_MAX-r)
        if n:
            rows.append(dict(step=step,kind='currency_issue' if n>0 else 'currency_redemption',household=h,cents=abs(n)))
            reserve[b]-=n
    return rows


def audit_note_history(bridge,c,closing_step):
    """Reconstruct authorized endogenous closing conversions from journal stocks.

    The rule is evaluated after scheduled conversions and before any OMO,
    facility or remuneration. Missing, extra or reordered events fail.
    """
    from collections import defaultdict
    from civitas.central_bank_period import audit_postings,require
    from civitas.central_bank_policy import reserve_id
    from types import SimpleNamespace
    if (c.portfolio_policy or {}).get('currency_target_bps') is None:return
    schedule=c.central_bank_operations or [];offset=len(schedule)
    banks=sorted(bridge.network.banks) if bridge.network is not None else ['bank'];count=(c.population+c.household_size-1)//c.household_size
    balances=defaultdict(int);step=0;expected=None;cursor=0
    def begin():
        nonlocal expected,cursor
        if expected is not None:return
        cash=[balances[claim(f'household:{h}','asset')] for h in range(count)];notes=[balances[claim(f'notes:{h}','asset')] for h in range(count)]
        reserves={b:balances[claim(reserve_id(b),'asset')] for b in banks}
        expected=note_orders(c,step,cash,notes,reserves);cursor=0
    def finish():
        begin();require(cursor==len(expected),'missing endogenous currency allocation')
    def advance(t):
        nonlocal step,expected
        if t<=step:return
        finish()
        # If there were no postings in skipped periods, the same balances
        # imply the same desired action; verify one representative gap step.
        if t>step+1:
            step+=1;expected=None;finish()
        step=t;expected=None
    for e in getattr(bridge,'shared_event_slice',bridge.event_slice)(0):
        t=e['step'];require(t<=closing_step,'future portfolio allocation');advance(t)
        k=e['kind'];ref=e['reference'].split(':')
        generated=k in ('currency_issue','currency_redemption') and len(ref)==3 and ref[0]=='cb' and ref[2].isdecimal() and int(ref[2])>=offset
        if generated:
            require(t<closing_step,'uncompleted portfolio allocation');begin();require(cursor<len(expected),'extra portfolio allocation')
            row=expected[cursor];i=offset+cursor;cursor+=1
            audit_postings(e,{**row,'index':i},SimpleNamespace(step=t,deposit_banks=bridge.network.banks if bridge.network is not None else None))
        elif k.startswith(('omo_','cb_facility_')) or k=='reserve_remuneration':finish()
        else:require(expected is None,'ordinary event after endogenous currency allocation')
        for p in e['postings']:balances[p['account']]+=p['delta']
    advance(closing_step)
