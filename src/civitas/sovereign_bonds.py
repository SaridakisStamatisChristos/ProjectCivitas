"""Dated domestic sovereign auctions and term-coupon bonds.

Competitive par auction: lower requested fixed term coupon wins first, ties
by bid index. Partial allocations depend on actual reserve and Treasury room.
Coupon is a single simple contractual percentage of face at maturity, not an
annualized yield; it accrues once at maturity. No foreign-currency issuance in
this single-currency regime. Overdue claims persist unless actually paid or
explicitly written down with identified creditor consent.
"""
from collections import Counter
from civitas.monetary_ledger import bounded,claim,equity
from civitas.numeric import I64_MAX

ACCRUE='omo_coupon_accrue';SERVICE='omo_coupon_service';RESTRUCTURE='omo_restructure'


def validate_auction(r,p,count):
    if set(r)!={'kind','step','currency','face','maturity','max_coupon_bps','bids'} or r['currency']!='CIV':raise ValueError('auction requires domestic sovereign currency CIV')
    t=bounded(r['step'],'auction date');bounded(r['maturity'],'maturity',t+1);bounded(r['face'],'offered face',1,p.max_face_minor)
    bounded(r['max_coupon_bps'],'maximum term coupon',0,10000)
    if type(r['bids']) is not list:raise ValueError('explicit auction bids required')
    for b in r['bids']:
        if type(b) is not dict or set(b)!={'bank_index','face','coupon_bps'}:raise ValueError('invalid sovereign bid')
        bounded(b['bank_index'],'bidder',0,count-1);bounded(b['face'],'bid face',1,p.max_face_minor);bounded(b['coupon_bps'],'bid coupon',0,10000)


def source_id(raw,r):
    return 'ombill:'+str(r['source'])+(':'+str(r['source_bid']) if raw['requests'][r['source']]['kind']=='omo_auction' else '')


def validate_source(raw,r,i):
    j=bounded(r['source'],'source request index',0,i-1);old=raw['requests'][j]
    if old['step']>r['step']:raise ValueError('source from future')
    if ('source_bid' in r)!=(old['kind']=='omo_auction'):raise ValueError('auction source requires bid identity')
    if 'source_bid' in r:bounded(r['source_bid'],'source bid',0,len(old['bids'])-1)


def auction_row(i,j,r,b,bank,n):
    ident=f'ombill:{i}:{j}'
    return dict(kind='omo_issue',id=ident,bank=bank,face=n,cash=n,maturity=r['maturity'],series='omseries:'+ident,index=i,bid_index=j,requested=b['face'],coupon_bps=b['coupon_bps'],currency=r['currency'])


def cash_room(raw,r,treasury):
    """Later auctions sell only what refills the issuer account to the declared ceiling."""
    ceiling=raw.get('treasury_ceiling_minor')
    return I64_MAX-treasury if ceiling is None or r['step']==0 else max(0,ceiling-treasury)


def bid_limit(raw,r,room,face):
    """With a declared ceiling the need is shared in proportion to bids; otherwise the first
    bidder would absorb every small issue and drain its own reserves."""
    if raw.get('treasury_ceiling_minor') is None or r['step']==0:return I64_MAX
    total=sum(b['face'] for b in r['bids'] if b['coupon_bps']<=r['max_coupon_bps'])
    return -(-min(room,r['face'])*face//total) if total else 0


def execute_auction(m,raw,i,r,record,banks):
    from civitas.open_market_period import bank_name
    remaining=r['face'];room=cash_room(raw,r,m.ledger.position(m.treasury)['principal_minor'])
    for j,b in sorted(enumerate(r['bids']),key=lambda x:(x[1]['coupon_bps'],x[0])):
        bank=bank_name(b['bank_index'],banks);reserve=m.ledger.position(m.cb._reserve(bank))['principal_minor'];treasury=m.ledger.position(m.treasury)['principal_minor']
        n=min(remaining,b['face'],reserve,bid_limit(raw,r,room,b['face']),cash_room(raw,r,treasury),m.policy.max_face_minor-sum(x['principal_minor'] for x in m.active())) if b['coupon_bps']<=r['max_coupon_bps'] else 0
        row=auction_row(i,j,r,b,bank,n);event=m.issue(row['id'],bank,n,step=r['step'],maturity=r['maturity'],coupon_bps=b['coupon_bps']) if n else None
        remaining-=n;record(row,event)


def oracle_auction(raw,i,r,bills,reserves,treasury):
    from civitas.open_market_period import bank_name
    out=[];sold=0;room=cash_room(raw,r,treasury)
    for j in sorted(range(len(r['bids'])),key=lambda k:(r['bids'][k]['coupon_bps'],k)):
        b=r['bids'][j];bank=bank_name(b['bank_index'],reserves)
        n=max(0,min(r['face']-sold,b['face'],reserves[bank],bid_limit(raw,r,room,b['face']),cash_room(raw,r,treasury),raw['max_face_minor']-sum(x['face'] for x in bills.values()))) if b['coupon_bps']<=r['max_coupon_bps'] else 0
        row=auction_row(i,j,r,b,bank,n);row['status']='settled' if n else 'rejected';out.append(row)
        if n:
            sold+=n;reserves[bank]-=n;treasury+=n
            bills[row['id']]=dict(holder=bank,face=n,maturity=r['maturity'],series=row['series'],**({'coupon_bps':b['coupon_bps'],'interest':0} if b['coupon_bps'] else {}))
    return out,treasury


def bond_row(ident,r,kind,**kw):
    return dict(kind=kind,id=ident,bank=r['holder'],face=r['face'],interest=r.get('interest',0),coupon_bps=r['coupon_bps'],**kw)


def execute_service(m,ident,r,step,record):
    if step==r['maturity']:
        n=r['face']*r['coupon_bps']//10000
        if n:
            row=bond_row(ident,r,ACCRUE,cash=0,accrued=n)
            record(row,settle(m,row,step));r={**r,'interest':r['interest']+n}
    reserve=I64_MAX if r['holder']==m.issuer else I64_MAX-m.ledger.position(m.cb._reserve(r['holder']))['principal_minor']
    cash=min(r['face']+r['interest'],m.ledger.position(m.treasury)['principal_minor'],reserve);coupon=min(cash,r['interest']);principal=cash-coupon
    row=bond_row(ident,r,SERVICE,cash=cash,coupon_paid=coupon,principal_paid=principal,remaining=r['face']-principal,interest_remaining=r['interest']-coupon)
    record(row,settle(m,row,step) if cash else None)


def oracle_service(ident,r,step,bills,reserves,treasury):
    out=[]
    if step==r['maturity']:
        n=r['face']*r['coupon_bps']//10000
        if n:out.append(dict(bond_row(ident,r,ACCRUE,cash=0,accrued=n),status='settled'));r['interest']+=n
    cash=min(treasury,r['face']+r['interest'],I64_MAX-reserves[r['holder']] if r['holder']!='issuer' else I64_MAX)
    coupon=min(r['interest'],cash);principal=cash-coupon
    out.append(dict(bond_row(ident,r,SERVICE,cash=cash,coupon_paid=coupon,principal_paid=principal,remaining=r['face']-principal,interest_remaining=r['interest']-coupon),status='settled' if cash else 'rejected'))
    r['face']-=principal;r['interest']-=coupon;treasury-=cash
    if r['holder']!='issuer':reserves[r['holder']]+=cash
    if not r['face'] and not r['interest']:del bills[ident]
    return out,treasury


def plan_restructure(raw,i,r,bills,bank):
    ident=source_id(raw,r);old=bills.get(ident)
    ok=bool(old and old['holder']==bank and old['maturity']<=r['step'] and r['principal_writeoff']<=old['face'] and r['coupon_writeoff']<=old.get('interest',0))
    face=old['face'] if old else 0;interest=old.get('interest',0) if old else 0
    return dict(kind=RESTRUCTURE,id=ident,index=i,bank=bank,face=face,interest=interest,cash=0,principal_writeoff=r['principal_writeoff'],coupon_writeoff=r['coupon_writeoff'],remaining=face-r['principal_writeoff'] if ok else face,interest_remaining=interest-r['coupon_writeoff'] if ok else interest,status='settled' if ok else 'rejected')


def settle(m,row,step):
    ident=row['id'];holder=row['bank'];kind=row['kind'];pairs=[];closed=()
    def pair(component,n):
        if n:pairs.extend([(claim(ident,'asset',component),n),(claim(ident,'liability',component),-n)])
    if kind==ACCRUE:
        n=row['accrued'];pair('interest',n);pairs.extend([(equity(holder,m.currency),-n),(equity(m.owner,m.currency),n)])
    elif kind==SERVICE:
        pair('principal',-row['principal_paid']);pair('interest',-row['coupon_paid']);n=row['cash'];pairs+=m._pair(m.treasury,-n)
        if holder!=m.issuer:pairs+=m._pair(m.cb._reserve(holder),n)
    else:
        pair('principal',-row['principal_writeoff']);pair('interest',-row['coupon_writeoff']);n=row['principal_writeoff']+row['coupon_writeoff'];pairs.extend([(equity(holder,m.currency),n),(equity(m.owner,m.currency),-n)])
    if kind!=ACCRUE and not row['remaining'] and not row['interest_remaining']:closed=(ident,)
    return m._post(step,kind,ident,pairs,closed=closed)


def audit_postings(event,row,step):
    from civitas.central_bank_policy import reserve_id
    kind=row['kind'];ident=row['id'];h=row['bank'];expected={};closed=[];base=0
    def pair(i,n,component='principal'):
        if n:expected[claim(i,'asset',component)]=n;expected[claim(i,'liability',component)]=-n
    if kind==ACCRUE:
        n=row['accrued'];pair(ident,n,'interest');expected[equity(h,'CIV')]=-n;expected[equity('treasury','CIV')]=n
    elif kind==SERVICE:
        pair(ident,-row['principal_paid']);pair(ident,-row['coupon_paid'],'interest');pair('treasury:issuer',-row['cash'])
        if h!='issuer':base=row['cash'];pair(reserve_id(h),base)
    else:
        p=row['principal_writeoff'];q=row['coupon_writeoff'];pair(ident,-p);pair(ident,-q,'interest');expected[equity(h,'CIV')]=p+q;expected[equity('treasury','CIV')]=-p-q
    if kind!=ACCRUE and not row['remaining'] and not row['interest_remaining']:closed=[ident]
    if not (event['kind']==kind and event['reference']==ident and event['step']==step and not event['opened'] and list(event['closed'])==closed and Counter((p['account'],p['delta']) for p in event['postings'])==Counter(expected.items()) and tuple(tuple(x) for x in event['money_delta'])==((('CIV',base,0),) if base else ())):raise AssertionError('sovereign coupon or restructuring journal differs')


def bank_trade(raw,i,r,bills,reserves):
    """Bank-to-bank funded transfer of title; coupon contracts transfer whole."""
    from civitas.open_market_period import bank_name
    source=source_id(raw,r);old=bills.get(source);seller=bank_name(r['seller_bank_index'],reserves);buyer=bank_name(r['buyer_bank_index'],reserves)
    n=r['face'];price=n*r['price_bps']//10000
    ok=bool(old and old['holder']==seller and old['maturity']>r['step'] and old['face']>=n and (not old.get('coupon_bps') or n==old['face']) and price<=reserves[buyer] and price<=I64_MAX-reserves[seller])
    return dict(kind='omo_bank_trade',id=f'ombill:{i}',index=i,source=source,seller=seller,buyer=buyer,face=n,cash=price,price_bps=r['price_bps'],maturity=old['maturity'] if old else None,series=old['series'] if old else None,source_remaining=old['face']-n if ok else old['face'] if old else None,status='settled' if ok else 'rejected',**({'coupon_bps':old['coupon_bps']} if old and old.get('coupon_bps') else {}))


def trade_postings(row,step):
    from civitas.central_bank_policy import reserve_id
    from civitas.monetary_ledger import Instrument
    n=row['face'];cash=row['cash'];buyer=row['buyer'];seller=row['seller'];ident=row['id'];pairs=[]
    for i,v in ((row['source'],-n),(ident,n),(reserve_id(buyer),-cash),(reserve_id(seller),cash)):
        pairs.extend([(claim(i,'asset'),v),(claim(i,'liability'),-v)])
    if n!=cash:pairs.extend([(equity(seller,'CIV'),n-cash),(equity(buyer,'CIV'),cash-n)])
    inst=Instrument(ident,'bond','CIV',buyer,'treasury',step,row['maturity'],rate_bps=row.get('coupon_bps',0),provenance=row['series'])
    return pairs,(inst,),(() if row['source_remaining'] else (row['source'],))


def observations(raw,step,rows,book):
    auctions=[]
    for i,r in enumerate(raw['requests']):
        if r['kind']!='omo_auction' or r['step']!=step:continue
        bids=[x for x in rows if x['kind']=='omo_issue' and x['index']==i];allocated=sum(x['face'] for x in bids if x['status']=='settled');demand=sum(b['face'] for b in r['bids'])
        if allocated>min(demand,r['face']) or len(bids)!=len(r['bids']):raise AssertionError('auction allocation differs from offer')
        auctions.append(dict(index=i,currency='CIV',offered=r['face'],bid_demand=demand,allocated=allocated,unsold=r['face']-allocated,unfilled_bid_demand=demand-allocated))
    return dict(currency='CIV',foreign_currency_debt_supported=False,auctions=auctions,principal=sum(r['face'] for r in book.values()),coupon_payable=sum(r.get('interest',0) for r in book.values()),overdue_principal=sum(r['face'] for r in book.values() if r['maturity']<=step),overdue_coupon=sum(r.get('interest',0) for r in book.values() if r['maturity']<=step),holders={i:dict(r) for i,r in sorted(book.items())})
