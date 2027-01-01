"""Household Treasury bills: dated issuance at par or at a declared discount (their yield), funded secondary DvP and redemption.

Each fragment carries nominal face value. Secondary prices are explicit dated
orders; no auctions or sovereign bailout. Unfunded maturity remains overdue.
The detached plan is replayed against independent customer/bank stocks; the
actual ledger postings are independently checked against the accepted row.
"""
from collections import Counter
from dataclasses import asdict
from civitas.monetary_ledger import Instrument,claim,equity
from civitas.central_bank_policy import reserve_id
from civitas.numeric import I64_MAX

ISSUE='omo_household_issue';TRADE='omo_household_trade';REDEEM='omo_household_redeem'
KINDS=(ISSUE,TRADE,REDEEM)


def bank(h,reserves):
    return 'bank' if len(reserves)==1 else f'bank:{h%len(reserves)}'


def household(holder):return int(holder.split(':')[1])


def plan_order(raw,i,r,bills,reserves,cash,floor,treasury):
    ident='ombill:'+str(i);n=r['face'];h=r['buyer'];b=bank(h,reserves)
    if r['kind']==ISSUE:
        price=n*r.get('price_bps',10000)//10000;ok=(0<price<=max(0,cash[h]-floor) and price<=reserves[b] and price<=I64_MAX-treasury and n<=raw['max_face_minor']-sum(x['face'] for x in bills.values()))
        row=dict(kind=ISSUE,id=ident,index=i,buyer=h,buyer_bank=b,face=n,cash=price,maturity=r['maturity'],series='omseries:'+ident)
        if ok:cash[h]-=price;reserves[b]-=price;bills[ident]=dict(holder=f'h:{h}',face=n,maturity=r['maturity'],series=row['series'])
    else:
        seller=r['seller'];sb=bank(seller,reserves);source='ombill:'+str(r['source']);old=bills.get(source);price=n*r['price_bps']//10000
        ok=bool(old and old['holder']==f'h:{seller}' and old['maturity']>r['step'] and old['face']>=n and
                price<=max(0,cash[h]-floor) and cash[seller]<=I64_MAX-price and (b==sb or price<=reserves[b] and reserves[sb]<=I64_MAX-price))
        row=dict(kind=TRADE,id=ident,index=i,buyer=h,seller=seller,buyer_bank=b,seller_bank=sb,source=source,face=n,cash=price,price_bps=r['price_bps'],maturity=old['maturity'] if old else None,series=old['series'] if old else None,source_remaining=old['face']-n if ok else old['face'] if old else None)
        if ok:
            cash[h]-=price;cash[seller]+=price
            if b!=sb:reserves[b]-=price;reserves[sb]+=price
            bills[ident]=dict(holder=f'h:{h}',face=n,maturity=old['maturity'],series=old['series'])
            if row['source_remaining']:old['face']-=n
            else:del bills[source]
    row['status']='settled' if ok else 'rejected'
    return row


def plan_redemption(ident,r,bills,reserves,cash,treasury):
    h=household(r['holder']);b=bank(h,reserves);n=min(r['face'],treasury,I64_MAX-cash[h],I64_MAX-reserves[b]);rest=r['face']-n
    row=dict(kind=REDEEM,id=ident,buyer=h,buyer_bank=b,face=r['face'],cash=n,remaining=rest,status='settled' if n else 'rejected')
    if n:cash[h]+=n;reserves[b]+=n
    if rest:r['face']=rest
    else:del bills[ident]
    return row,treasury-n


def changes(row):
    """Signed customer deposit and bank-reserve changes."""
    if row['status']!='settled':return {},{}
    n=row['cash'];h=row['buyer'];b=row['buyer_bank'];kind=row['kind']
    if kind==ISSUE:return {h:-n},{b:-n}
    if kind==REDEEM:return {h:n},{b:n}
    s=row['seller'];sb=row['seller_bank'];return {h:-n,s:n},{} if b==sb else {b:-n,sb:n}


def treasury_change(row):
    return (row['cash'] if row['kind']==ISSUE else -row['cash'] if row['kind']==REDEEM else 0) if row['status']=='settled' else 0


def settle(m,row,step):
    if row['status']!='settled':return None
    n=row['cash'];face=row['face'];ident=row['id'];holder=f"h:{row['buyer']}";kind=row['kind'];pairs=[];opened=();closed=()
    for h,v in changes(row)[0].items():pairs+=m._pair(f'household:{h}',v)
    for bank_id,v in changes(row)[1].items():pairs+=m._pair(m.cb._reserve(bank_id),v)
    if kind==REDEEM:
        pairs+=m._pair(ident,-n)+m._pair(m.treasury,-n)
        if not row['remaining']:closed=(ident,)
    else:
        opened=(Instrument(ident,'bond',m.currency,holder,m.owner,step,row['maturity'],provenance=row['series']),)
        pairs+=m._pair(ident,face)
        if kind==ISSUE:
            pairs+=m._pair(m.treasury,n)
            if n!=face:pairs.extend([(equity(m.owner,m.currency),face-n),(equity(holder,m.currency),n-face)])
        else:
            pairs+=m._pair(row['source'],-face)
            if not row['source_remaining']:closed=(row['source'],)
            pairs.extend([(equity(f"h:{row['seller']}",m.currency),face-n),(equity(holder,m.currency),n-face)])
    return m._post(step,kind,ident,pairs,opened,closed)


def audit_postings(event,row,step):
    """Exact independent signed claim, cash, equity and legal-title oracle."""
    def require(ok):
        if not ok:raise AssertionError('household bill posting or title differs')
    kind=row['kind'];n=row['cash'];face=row['face'];ident=row['id'];buyer=f"h:{row['buyer']}";expected=[];opened=[];closed=[]
    def pair(i,v):
        if v:expected.extend([(claim(i,'asset'),v),(claim(i,'liability'),-v)])
    deposits,reserves=changes(row)
    for h,v in deposits.items():pair(f'household:{h}',v)
    for b,v in reserves.items():pair(reserve_id(b),v)
    if kind==REDEEM:
        pair(ident,-n);pair('treasury:issuer',-n)
        if row['remaining']==0:closed=[ident]
    else:
        pair(ident,face)
        opened=[asdict(Instrument(ident,'bond','CIV',buyer,'treasury',step,row['maturity'],provenance=row['series']))]
        if kind==ISSUE:
            pair('treasury:issuer',n)
            if n!=face:expected.extend([(equity('treasury','CIV'),face-n),(equity(buyer,'CIV'),n-face)])
        else:
            pair(row['source'],-face)
            if row['source_remaining']==0:closed=[row['source']]
            if n!=face:expected.extend([(equity(f"h:{row['seller']}",'CIV'),face-n),(equity(buyer,'CIV'),n-face)])
    base=sum(reserves.values());broad=sum(deposits.values());money=(('CIV',base,broad),) if base or broad else ()
    require(event['kind']==kind and event['reference']==ident and event['step']==step and list(event['opened'])==opened and list(event['closed'])==closed)
    require(Counter((p['account'],p['delta']) for p in event['postings'])==Counter(expected) and tuple(tuple(x) for x in event['money_delta'])==money)


def observations(bridge,count,step):
    """Cash acquisition basis and last executed series quote, not book equity.

    Partial sales/redemptions allocate integer acquisition cost pro rata;
    final disposal allocates all remaining cost. Overdue face is disclosed,
    not automatically valued at zero or forgiven.
    """
    positions={};prices={};realized=[0]*count
    from civitas.monetary_ledger import event_record
    for e in bridge.ledger._events:  # only the few bill events are expanded, not the whole journal
        if e.kind not in KINDS:continue
        e=event_record(e);kind=e['kind']
        deltas={p['account']:p['delta'] for p in e['postings']}
        if kind==REDEEM:
            ident=e['reference'];q=positions[ident];n=-deltas[claim(ident,'asset')]
            allocated=q['basis']*n//q['face'];realized[q['household']]+=n-allocated
            q['face']-=n;q['basis']-=allocated
            if not q['face']:del positions[ident]
            continue
        inst=e['opened'][0];ident=inst['id'];h=household(inst['creditor']);n=deltas[claim(ident,'asset')];paid=-deltas[claim(f'household:{h}','asset')]
        if kind==TRADE:
            source=next(i for i in positions if deltas.get(claim(i,'asset'),0)<0);old=positions[source]
            allocated=old['basis']*n//old['face'];realized[old['household']]+=paid-allocated
            old['face']-=n;old['basis']-=allocated
            if not old['face']:del positions[source]
        prices[inst['provenance']]=(paid,n)
        positions[ident]=dict(household=h,face=n,basis=paid,series=inst['provenance'],maturity=inst['maturity_step'])
    worth=[0]*count;unrealized=[0]*count;overdue=[0]*count;face=[0]*count
    book=bridge.market_book()
    for i,r in positions.items():
        h=r['household'];q,n=prices[r['series']];v=r['face']*q//n
        face[h]+=r['face'];worth[h]+=v;unrealized[h]+=v-r['basis']
        if r['maturity']<=step:overdue[h]+=r['face']
        actual=book[i]
        if (actual['holder'],actual['face'],actual['maturity'])!=(f'h:{h}',r['face'],r['maturity']):raise AssertionError('household bill basis registry differs')
    if set(positions)!={i for i,r in book.items() if r['holder'].startswith('h:')}:raise AssertionError('household bill title registry differs')
    return dict(face_by_household=face,quoted_value_by_household=worth,cumulative_realized_gain_by_household=realized,unrealized_gain_by_household=unrealized,overdue_face_by_household=overdue)
