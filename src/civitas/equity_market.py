"""M5 equity exchange: one equal unit per distinct owner, dated posted quotes.

Primary subscriptions create one new unit (dilution); secondary exchange
transfers an existing unit. Marks are noncash observations, never settlement.
Legal identities, rather than reusable slots, are used by all instructions.
"""
from civitas.monetary_ledger import bounded,claim
from civitas.numeric import I64_MAX


def validate(c):
    p=c.equity_market_policy
    if p is None:return
    if (c.integrated_macro_version!=1 or c.firm_identity_mode!='legal_entity_v1' or c.monetary_regime!='endogenous_deposit_v1' or
            c.governance is not None or c.societies is not None or type(p) is not dict or set(p)!={'initial_quote_cents','max_quote_cents','orders'}):
        raise ValueError('equity market requires integrated private legal firms')
    bounded(p['max_quote_cents'],'quote cap',1);bounded(p['initial_quote_cents'],'initial quote',1,p['max_quote_cents'])
    if type(p['orders']) is not list:raise ValueError('dated equity instructions required')
    H=(c.population+c.household_size-1)//c.household_size
    for order in p['orders']:
        if type(order) is not dict or order.get('kind') not in ('mark','primary','secondary'):raise ValueError('invalid equity instruction')
        kind=order['kind'];keys={'step','kind','firm_id','price_cents'}|({'buyer'} if kind!='mark' else set())|({'seller'} if kind=='secondary' else set())
        if set(order)!=keys:raise ValueError('invalid equity instruction fields')
        bounded(order['step'],'equity step',0);bounded(order['firm_id'],'legal firm id',0);bounded(order['price_cents'],'quote',1,p['max_quote_cents'])
        for k in ('buyer','seller'):
            if k in order:bounded(order[k],k,0,H-1)


def replay(registry,p):
    owners={r.firm_id:set(r.owners) for r in registry.records};quotes={r.firm_id:p['initial_quote_cents'] for r in registry.records}
    for event in registry.equity_history or []:
        if event['status']!='settled':continue
        o=event['order'];f=o['firm_id'];k=o['kind']
        if k=='mark':quotes[f]=o['price_cents']
        else:
            if k=='secondary':owners[f].remove(o['seller'])
            owners[f].add(o['buyer'])
    return owners,quotes


def structural_reason(records,owners,quotes,o):
    f=o['firm_id'];step=o['step'];kind=o['kind']
    if f>=len(records):return 'unknown_firm'
    r=records[f]
    if r.opened_step>step:return 'unknown_firm'
    if r.closed_step is not None and r.closed_step<=step+1:return 'inactive_firm'
    if kind=='mark':return None
    if o['price_cents']!=quotes[f]:return 'quote_mismatch'
    if o['buyer'] in owners[f]:return 'already_owner'
    if kind=='secondary' and o['seller'] not in owners[f]:return 'missing_title'
    if kind=='primary' and not owners[f]:return 'unowned_firm'
    return None


def validate_history(state,c):
    r=state.firm_registry;p=c.equity_market_policy
    if p is None:
        if r.equity_history is not None:raise ValueError('unexpected equity market history')
        return
    if type(r.equity_history) is not list:raise ValueError('missing equity market history')
    orders=[(i,o) for i,o in sorted(enumerate(p['orders']),key=lambda x:(x[1]['step'],x[0])) if o['step']<state.step]
    if len(orders)!=len(r.equity_history):raise ValueError('equity history incomplete')
    owners={x.firm_id:set(x.owners) for x in r.records};quotes={x.firm_id:p['initial_quote_cents'] for x in r.records}
    for (i,o),e in zip(orders,r.equity_history):
        if type(e) is not dict or set(e)!={'index','order','status','reason'} or e['index']!=i or e['order']!=o:raise ValueError('equity order history differs')
        reason=structural_reason(r.records,owners,quotes,o)
        if reason is not None:
            if (e['status'],e['reason'])!=('rejected',reason):raise ValueError('invalid historical title or price')
        elif e['status']=='settled':
            if e['reason'] is not None:raise ValueError('invalid settled order reason')
            f=o['firm_id'];kind=o['kind']
            if kind=='mark':quotes[f]=o['price_cents']
            else:
                if kind=='secondary':owners[f].remove(o['seller'])
                owners[f].add(o['buyer'])
        elif o['kind']=='mark' or e['status']!='rejected' or e['reason'] not in ('liquidity','inactive_household'):
            raise ValueError('invalid equity rejection')
    # Bind every settled title to one historical monetary transfer, not merely
    # the self-reported ownership history. Quotes have no journal entry.
    expected=[]
    for e in r.equity_history:
        o=e['order'];k=o['kind']
        if e['status']!='settled' or k=='mark':continue
        src=claim(f"household:{o['buyer']}",'asset');dst=claim(f"firm:{o['firm_id']}" if k=='primary' else f"household:{o['seller']}",'asset');n=o['price_cents']
        expected.append((o['step'],'equity_primary_subscription' if k=='primary' else 'equity_secondary_trade',{src:-n,dst:n}))
    actual=[]
    for event in (state.deposit_bridge.ledger.events if state.deposit_bridge is not None else ()):
        if event.reference not in ('equity_primary_subscription','equity_secondary_trade'):continue
        changes={q.account:q.delta for q in event.postings if q.account.startswith('i|') and q.account.endswith('|asset') and q.account.split('|')[1].startswith(('household:','firm:'))}
        actual.append((event.step,event.reference,changes))
    if actual!=expected:raise ValueError('equity history lacks exact monetary settlement')
    last={x.slot:x.firm_id for x in r.records}
    for slot,f in last.items():
        if tuple(sorted(owners[f]))!=tuple(map(int,state.firm_owner_households[slot])):raise ValueError('equity titles differ from legal registry')


def settle(state,c):
    from copy import deepcopy
    import numpy as np
    p=c.equity_market_policy;r=state.firm_registry;owners,quotes=replay(r,p);events=[];hdelta=[0]*len(state.household_cash);fdelta=[0]*len(state.firm_cash)
    active=set(map(int,state.active_households()));bridge=state.deposit_bridge
    for i,o in enumerate(p['orders']):
        if o['step']!=state.step:continue
        reason=structural_reason(r.records,owners,quotes,o);kind=o['kind'];f=o['firm_id'];n=o['price_cents']
        if reason is None and kind!='mark':
            buyer=o['buyer'];slot=r.records[f].slot;dst='firm' if kind=='primary' else 'household';j=slot if kind=='primary' else o['seller']
            src=bridge._checked_deposit(state,'household',buyer);dest=bridge._checked_deposit(state,dst,j)
            if buyer not in active or kind=='secondary' and j not in active:reason='inactive_household'
            elif (n>max(0,int(state.household_cash[buyer])-c.household_liquidity_floor_cents) or
                  bridge.ledger.position(dest)['principal_minor']>I64_MAX-n or bridge.network is not None and bridge.network._blocker(src,dest,n)):
                reason='liquidity'
            else:
                state.transfer('household',buyer,dst,j,n,'equity_primary_subscription' if kind=='primary' else 'equity_secondary_trade')
                hdelta[buyer]-=n
                if kind=='primary':fdelta[slot]+=n
                else:hdelta[j]+=n;owners[f].remove(j)
                owners[f].add(buyer)
                slots=list(state.firm_owner_households);slots[slot]=np.array(sorted(owners[f]),dtype=np.int64);state.firm_owner_households=tuple(slots)
        if reason is None and kind=='mark':quotes[f]=n
        event=dict(index=i,order=deepcopy(o),status='settled' if reason is None else 'rejected',reason=reason)
        events.append(event);r.equity_history.append(deepcopy(event))
    return events,hdelta,fdelta


def observations(state,c):
    r=state.firm_registry;owners,quotes=replay(r,c.equity_market_policy);value=[0]*len(state.household_cash)
    for f in r.active_ids:
        if f is None:continue
        for h in owners[f]:value[h]+=quotes[f]
    # Historical acquisition basis is paid subscription/trade price. Genesis
    # basis is an explicit allocated capitalization proxy, not a quoted trade.
    basis={};realized=[0]*len(value);unrealized=[0]*len(value);dividends=[0]*len(value);residuals={}
    for firm in r.records:
        amounts=firm.subscription_cents
        if amounts is None and firm.owners:
            q,rem=divmod(firm.capitalization_cents,len(firm.owners));amounts=tuple(q+int(i<rem) for i in range(len(firm.owners)))
        basis[firm.firm_id]=dict(zip(firm.owners,amounts or ()))
    for e in r.equity_history:
        o=e['order'];k=o['kind'];f=o['firm_id'];n=o['price_cents']
        if e['status']!='settled' or k=='mark':continue
        if k=='secondary':realized[o['seller']]+=n-basis[f].pop(o['seller'])
        basis[f][o['buyer']]=n
    for e in state.deposit_bridge.ledger.events:
        if e.reference not in ('dividend','firm_liquidation_distribution'):continue
        firm=recipient=amount=None
        for q in e.postings:
            a=q.account.split('|')
            if len(a)!=4 or a[3]!='asset':continue
            if a[1].startswith('firm:') and q.delta<0:firm=int(a[1].split(':')[1])
            elif a[1].startswith('household:') and q.delta>0:recipient=int(a[1].split(':')[1]);amount=q.delta
        if firm is None or recipient is None:continue
        if e.reference=='dividend':dividends[recipient]+=amount
        else:residuals[firm,recipient]=residuals.get((firm,recipient),0)+amount
    for firm in r.records:
        for h,cost in basis[firm.firm_id].items():
            if firm.closed_step is None:unrealized[h]+=quotes[firm.firm_id]-cost
            else:realized[h]+=residuals.get((firm.firm_id,h),0)-cost
    return dict(market_value_by_household=value,quoted_equity_total=sum(value),quotes={str(f):quotes[f] for f in r.active_ids if f is not None},
                cumulative_realized_gain_by_household=realized,unrealized_gain_by_household=unrealized,cumulative_dividend_income_by_household=dividends)


def audit(opening,closing,period,c):
    rows=period.metrics['equity_market_events'];history=closing.firm_registry.equity_history
    if history!=(opening.equity_history or [])+rows:raise AssertionError('equity history transition differs')
    expected=[];records=closing.firm_registry.records
    for e in rows:
        o=e['order'];k=o['kind']
        if e['status']=='settled' and k!='mark':
            expected.append(dict(source='household',source_id=o['buyer'],destination='firm' if k=='primary' else 'household',destination_id=records[o['firm_id']].slot if k=='primary' else o['seller'],cents=o['price_cents'],reason='equity_primary_subscription' if k=='primary' else 'equity_secondary_trade'))
    if expected!=[t for t in period.transactions if t['reason'].startswith('equity_')]:raise AssertionError('equity titles lack exact settlement')
