"""Dated market instructions, funded maturity, independent replay and history.

One bank and one bill fragment per request; quantities are face minor units.
Automatic funded maturities precede dated instructions; each accepted issue
or trade receives the stable identifier ombill:<schedule index>.
"""
from collections import defaultdict, Counter
from dataclasses import asdict
from civitas.open_market import OpenMarket, MarketPolicy, PREFIX, SERIES, KINDS
from civitas.monetary_ledger import Instrument, bounded, claim, equity
from civitas.central_bank_policy import reserve_id
from civitas import household_bills as hb, sovereign_bonds as sb
from civitas.numeric import I64_MAX
from civitas.fiscal_monetary import blocked as regime_blocked


def policy_from(raw):return MarketPolicy(**{k:raw[k] for k in MarketPolicy.__dataclass_fields__})


def validate(scenario):
    raw=scenario.open_market_policy
    if not scenario.central_bank_enabled or type(raw) is not dict or set(raw)-{'treasury_ceiling_minor'}!=set(MarketPolicy.__dataclass_fields__)|{'requests'}:
        raise ValueError('open-market operations require explicit issuer and market policy')
    p=policy_from(raw)
    if 'treasury_ceiling_minor' in raw:bounded(raw['treasury_ceiling_minor'],'Treasury cash ceiling',1)
    if type(raw['requests']) is not list:raise ValueError('dated market requests required')
    for i,r in enumerate(raw['requests']):
        if type(r) is not dict or r.get('kind') not in KINDS[:3]+hb.KINDS[:2]+('omo_auction',sb.RESTRUCTURE,'omo_bank_trade'):raise ValueError('invalid market request')
        if r['kind']=='omo_auction':
            sb.validate_auction(r,p,scenario.deposit_bank_count);continue
        if r['kind']=='omo_bank_trade':
            if set(r)-{'source_bid'}!={'step','kind','seller_bank_index','buyer_bank_index','source','face','price_bps'}:raise ValueError('invalid bank trade request')
            bounded(r['step'],'trade date');bounded(r['seller_bank_index'],'seller',0,scenario.deposit_bank_count-1);bounded(r['buyer_bank_index'],'buyer',0,scenario.deposit_bank_count-1)
            if r['seller_bank_index']==r['buyer_bank_index']:raise ValueError('identical bank counterparties')
            n=bounded(r['face'],'trade face',1,p.max_face_minor);bps=bounded(r['price_bps'],'market price',p.min_price_bps,p.max_price_bps);bounded(n*bps//10000,'settlement price',1);sb.validate_source(raw,r,i);continue
        if r['kind']==sb.RESTRUCTURE:
            if set(r)-{'source_bid'}!={'step','kind','bank_index','source','principal_writeoff','coupon_writeoff'}:raise ValueError('invalid restructuring order')
            bounded(r['step'],'restructure date');bounded(r['bank_index'],'consenting creditor',0,scenario.deposit_bank_count-1)
            n=bounded(r['principal_writeoff'],'principal writeoff');q=bounded(r['coupon_writeoff'],'coupon writeoff')
            bounded(n+q,'total writeoff',1);sb.validate_source(raw,r,i);continue
        if r['kind'] in hb.KINDS:
            issue=r['kind']==hb.ISSUE
            if set(r)-({'price_bps'} if issue else set())!={'step','kind','buyer','face'}|({'maturity'} if issue else {'seller','source','price_bps'}):raise ValueError('invalid household bill order fields')
            step=bounded(r['step'],'market step');count=(scenario.population+scenario.household_size-1)//scenario.household_size
            bounded(r['buyer'],'bill buyer',0,count-1);n=bounded(r['face'],'market face',1,p.max_face_minor)
            if issue:
                bounded(r['maturity'],'bill maturity',step+1)
                if 'price_bps' in r:bounded(r['price_bps'],'issue price',1,10000)
            else:
                bounded(r['seller'],'bill seller',0,count-1)
                if r['buyer']==r['seller']:raise ValueError('same household bill counterparties')
                j=bounded(r['source'],'source request index',0,i-1)
                if raw['requests'][j]['step']>step:raise ValueError('bill source from future')
                bps=bounded(r['price_bps'],'market price',p.min_price_bps,p.max_price_bps);bounded(n*bps//10000,'settlement price',1)
            continue
        issue=r['kind']=='omo_issue' 
        if set(r)-({'source_bid'} if not issue else set())!={'step','kind','bank_index','face'}|({'maturity'} if issue else {'source','price_bps'}):
            raise ValueError('invalid market request fields')
        step=bounded(r['step'],'market step');bounded(r['bank_index'],'bank index',0,scenario.deposit_bank_count-1)
        n=bounded(r['face'],'market face',1,p.max_face_minor)
        if issue:bounded(r['maturity'],'bill maturity',step+1)
        else:
            sb.validate_source(raw,r,i)
            bps=bounded(r['price_bps'],'market price',p.min_price_bps,p.max_price_bps)
            bounded(n*bps//10000,'settlement price',1)


def book(bridge):
    return {r['id']:dict(holder=r['creditor'],face=r['principal_minor'],maturity=r['maturity_step'],series=r['provenance'],**({'coupon_bps':r['rate_bps'],'interest':r['interest_minor']} if r['rate_bps'] else {}))
            for r in bridge.ledger.positions() if r['id'].startswith(PREFIX) and r['status']=='open'}


def validate_registry(bridge):
    rows=[r for r in bridge.ledger.positions() if r['id'].startswith(PREFIX)]
    banks=set(bridge.network.banks) if bridge.network is not None else {'bank'}
    for r in rows:
        if (r['kind']!='bond' or r['currency']!='CIV' or r['debtor']!='treasury' or r['creditor'] not in banks|{'issuer'} and not (r['creditor'].startswith('h:') and bridge.ledger.entity_kind(r['creditor'])=='household')
                or (r['creditor'].startswith('h:') and r['rate_bps']) or (not r['rate_bps'] and r['interest_minor']) or not r['provenance'].startswith(SERIES)
                or r['priority']!=0):raise ValueError('invalid market security registry')
    return len(rows)


def bank_name(index,banks):return 'bank' if len(banks)==1 else f'bank:{index}'


def reserve_change(row):
    if row['status']!='settled':return 0
    if row['kind'] in hb.KINDS:return sum(hb.changes(row)[1].values())
    if row['kind'] in (sb.ACCRUE,sb.RESTRUCTURE,'omo_bank_trade'):return 0
    if row['kind']==sb.SERVICE:return row['cash'] if row['bank']!='issuer' else 0
    return {'omo_issue':-row['cash'],'omo_buy':row['cash'],'omo_sell':-row['cash'],
            'omo_redeem':row['cash'] if row['bank']!='issuer' else 0}[row['kind']]


def treasury_change(row):
    if row['status']!='settled':return 0
    if row['kind'] in hb.KINDS:return hb.treasury_change(row)
    if row['kind']==sb.SERVICE:return -row['cash']
    return row['cash'] if row['kind']=='omo_issue' else -row['cash'] if row['kind']=='omo_redeem' else 0


def net_issuance(rows):return sum(reserve_change(r)+treasury_change(r) for r in rows if r['kind'] in KINDS)


def execute(state,scenario):
    bridge=state.deposit_bridge;raw=scenario.open_market_policy;p=policy_from(raw)
    m=OpenMarket(bridge.central_bank(),'treasury:issuer',p);rows=[];step=state.step
    def record(row,event):
        row.update(status='settled' if event is not None else 'rejected',sequence=event.sequence if event is not None else None)
        state.bank.reserves+=reserve_change(row);rows.append(row)
    def household_inputs():
        reserves=bridge.network.reserve_balances() if bridge.network is not None else {'bank':state.bank.reserves}
        return book(bridge),reserves,list(map(int,state.household_cash))
    def record_household(row):
        event=hb.settle(m,row,step)
        for h in hb.changes(row)[0]:bridge._sync(state,'household',h,f'household:{h}')
        record(row,event)
    for ident,r in sorted(book(bridge).items()):
        if r['maturity']<=step:
            if r.get('coupon_bps'):
                sb.execute_service(m,ident,r,step,record);continue
            if r['holder'].startswith('h:'):
                bills,reserves,cash=household_inputs();row,_=hb.plan_redemption(ident,bills[ident],bills,reserves,cash,bridge.treasury_balance());record_household(row);continue
            cash=min(r['face'],bridge.treasury_balance())
            record(dict(kind='omo_redeem',id=ident,bank=r['holder'],face=r['face'],cash=cash,
                        remaining=r['face']-cash),m.redeem(ident,step=step))
    banks=bridge.network.banks if bridge.network is not None else {'bank':None}
    for i,r in enumerate(raw['requests']):
        if r['step']!=step:continue
        if r['kind']=='omo_auction':sb.execute_auction(m,raw,i,r,record,banks);continue
        if r['kind']=='omo_bank_trade':
            reserves={b:bridge.ledger.position(m.cb._reserve(b))['principal_minor'] for b in banks};row=sb.bank_trade(raw,i,r,book(bridge),reserves);event=None
            if row['status']=='settled':
                pairs,opened,closed=sb.trade_postings(row,step);event=m._post(step,row['kind'],row['id'],pairs,opened,closed)
            record(row,event);continue
        if r['kind']==sb.RESTRUCTURE:
            row=sb.plan_restructure(raw,i,r,book(bridge),bank_name(r['bank_index'],banks));record(row,sb.settle(m,row,step) if row['status']=='settled' else None);continue
        if r['kind'] in hb.KINDS:
            bills,reserves,cash=household_inputs();row=hb.plan_order(raw,i,r,bills,reserves,cash,scenario.household_liquidity_floor_cents,bridge.treasury_balance());record_household(row);continue
        ident=PREFIX+str(i);bank=bank_name(r['bank_index'],banks);n=r['face'];kind=r['kind']
        balances=book(bridge);reserve=bridge.ledger.position(m.cb._reserve(bank))['principal_minor'];event=None
        if kind=='omo_issue':
            eligible=reserve>=n and sum(x['face'] for x in balances.values())+n<=p.max_face_minor
            row=dict(kind=kind,id=ident,bank=bank,face=n,cash=n,maturity=r['maturity'],series=SERIES+ident,index=i)
            if eligible:event=m.issue(ident,bank,n,step=step,maturity=r['maturity'])
        else:
            source=sb.source_id(raw,r);s=balances.get(source);buy=kind=='omo_buy';cash=n*r['price_bps']//10000
            eligible=bool(s and s['holder']==(bank if buy else 'issuer') and s['maturity']>step and s['face']>=n and (not s.get('coupon_bps') or s['face']==n) and (buy or reserve>=cash))
            blocked=regime_blocked(scenario.fiscal_monetary_regime,kind);eligible=eligible and not blocked
            row=dict(kind=kind,id=ident,bank=bank,source=source,face=n,cash=cash,price_bps=r['price_bps'],
                     maturity=s['maturity'] if s else None,series=s['series'] if s else None,
                     source_remaining=s['face']-n if eligible else s['face'] if s else None,index=i,**({'coupon_bps':s['coupon_bps']} if s and s.get('coupon_bps') else {}))
            if blocked:row['regime_blocked']=True
            if eligible:event=m.trade(source,ident,bank,n,r['price_bps'],buy=buy,step=step)
        record(row,event)
    return rows


def oracle(raw,step,bills,reserves,treasury,households=None,liquidity_floor=0,regime=None):
    """Independent nominal book oracle; mutate detached stocks only."""
    from fractions import Fraction
    from math import floor
    if raw is None:return [],treasury
    result=[]
    for ident,b in sorted(list(bills.items())):
        if step<b['maturity']:continue
        if b.get('coupon_bps'):
            rows,treasury=sb.oracle_service(ident,b,step,bills,reserves,treasury);result.extend(rows);continue
        if b['holder'].startswith('h:'):
            row,treasury=hb.plan_redemption(ident,b,bills,reserves,households,treasury);result.append(row);continue
        payment=min(treasury,b['face']);rest=b['face']-payment
        result.append(dict(kind='omo_redeem',id=ident,bank=b['holder'],face=b['face'],cash=payment,remaining=rest,
                           status='settled' if payment else 'rejected'))
        treasury-=payment
        if b['holder']!='issuer':reserves[b['holder']]+=payment
        if rest:b['face']=rest
        else:del bills[ident]
    for i,request in enumerate(raw['requests']):
        if request['step']!=step:continue
        if request['kind']=='omo_bank_trade':
            source=sb.source_id(raw,request);old=bills.get(source);seller=bank_name(request['seller_bank_index'],reserves);buyer=bank_name(request['buyer_bank_index'],reserves)
            n=request['face'];cash=floor(Fraction(n*request['price_bps'],10000));ok=old is not None and old['holder']==seller and step<old['maturity'] and n<=old['face'] and (not old.get('coupon_bps') or n==old['face']) and 0<=reserves[buyer]-cash and reserves[seller]+cash<=I64_MAX
            row=dict(kind='omo_bank_trade',id=PREFIX+str(i),index=i,source=source,seller=seller,buyer=buyer,face=n,cash=cash,price_bps=request['price_bps'],maturity=old['maturity'] if old else None,series=old['series'] if old else None,source_remaining=old['face']-n if ok else old['face'] if old else None,status='settled' if ok else 'rejected',**({'coupon_bps':old['coupon_bps']} if old and old.get('coupon_bps') else {}));result.append(row)
            if ok:
                reserves[seller]+=cash;reserves[buyer]-=cash;bills[row['id']]=dict(old,holder=buyer,face=n)
                if row['source_remaining']:old['face']=row['source_remaining']
                else:del bills[source]
            continue
        if request['kind']=='omo_auction':
            rows,treasury=sb.oracle_auction(raw,i,request,bills,reserves,treasury);result.extend(rows);continue
        if request['kind']==sb.RESTRUCTURE:
            source=sb.source_id(raw,request);old=bills.get(source);bank=bank_name(request['bank_index'],reserves);face=old['face'] if old else 0;interest=old.get('interest',0) if old else 0;p=request['principal_writeoff'];q=request['coupon_writeoff']
            ok=old is not None and old['holder']==bank and step>=old['maturity'] and p<=face and q<=interest
            row=dict(kind=sb.RESTRUCTURE,id=source,index=i,bank=bank,face=face,interest=interest,cash=0,principal_writeoff=p,coupon_writeoff=q,remaining=face-p if ok else face,interest_remaining=interest-q if ok else interest,status='settled' if ok else 'rejected');result.append(row)
            if ok:
                old=bills[row['id']];old['face']=row['remaining']
                if 'interest' in old:old['interest']=row['interest_remaining']
                if not row['remaining'] and not row['interest_remaining']:del bills[row['id']]
            continue
        if request['kind'] in hb.KINDS:
            row=hb.plan_order(raw,i,request,bills,reserves,households,liquidity_floor,treasury);result.append(row);treasury+=hb.treasury_change(row);continue
        ident=PREFIX+str(i);bank=bank_name(request['bank_index'],reserves);face=request['face'];kind=request['kind']
        if kind=='omo_issue':
            ok=face<=min(reserves[bank],raw['max_face_minor']-sum(b['face'] for b in bills.values()))
            maturity=request['maturity'];series=SERIES+ident
            row=dict(kind=kind,id=ident,bank=bank,face=face,cash=face,maturity=maturity,series=series,index=i)
            if ok:
                reserves[bank]-=face;treasury+=face;bills[ident]=dict(holder=bank,face=face,maturity=maturity,series=series)
        else:
            source=sb.source_id(raw,request);old=bills.get(source);buy=kind=='omo_buy';seller=bank if buy else 'issuer';buyer='issuer' if buy else bank
            price=floor(Fraction(face*request['price_bps'],10000));ok=old is not None and old['holder']==seller and old['maturity']>step and old['face']>=face and (not old.get('coupon_bps') or old['face']==face) and (buy or price<=reserves[bank])
            blocked=regime is not None and regime['mode']=='independent_market_finance' and kind=='omo_buy';ok=ok and not blocked
            maturity=old['maturity'] if old else None;series=old['series'] if old else None
            remaining=(old['face']-face if ok else old['face']) if old else None
            row=dict(kind=kind,id=ident,bank=bank,source=source,face=face,cash=price,price_bps=request['price_bps'],maturity=maturity,series=series,source_remaining=remaining,index=i,**({'coupon_bps':old['coupon_bps']} if old and old.get('coupon_bps') else {}))
            if blocked:row['regime_blocked']=True
            if ok:
                reserves[bank]+=price if buy else -price;bills[ident]=dict(holder=buyer,face=face,maturity=maturity,series=series,**({'coupon_bps':old['coupon_bps'],'interest':0} if old.get('coupon_bps') else {}))
                if remaining:old['face']=remaining
                else:del bills[source]
        result.append({**row,'status':'settled' if ok else 'rejected'})
    return result,treasury


def require(ok,message):
    if not ok:raise AssertionError(message)


def audit_rows(replay,rows,treasury,households=None):
    multi=hasattr(replay,'reserve');reserves=dict(replay.reserve) if multi else {'bank':replay.data['reserves']}
    expected,_=oracle(replay.scenario.open_market_policy,replay.opening_book.step,replay.bills,reserves,treasury,households,replay.scenario.household_liquidity_floor_cents,replay.scenario.fiscal_monetary_regime)
    require(len(rows)==len(expected),'missing or extra market instruction')
    for actual,wanted in zip(rows,expected,strict=True):
        seq=actual.get('sequence');require(type(seq) is int if wanted['status']=='settled' else seq is None,'invalid market sequence')
        require(actual=={**wanted,'sequence':seq},'market decision differs from opening-stock oracle')
        if actual['kind'] in hb.KINDS:
            for h,n in hb.changes(actual)[0].items():
                replay.deposits+=n;replay.households+=n
                if multi:
                    replay.local[replay.bank_for('household',h)]+=n
                    if replay.accounts is not None:replay.accounts[f'household:{h}']+=n
    replay.data['reserves']=sum(reserves.values())
    if multi:replay.reserve=reserves


def audit_postings(event,row,step):
    if row['kind'] in hb.KINDS:return hb.audit_postings(event,row,step)
    if row['kind'] in (sb.ACCRUE,sb.SERVICE,sb.RESTRUCTURE):return sb.audit_postings(event,row,step)
    if row['kind']=='omo_bank_trade':
        face=row['face'];cash=row['cash'];buyer=row['buyer'];seller=row['seller'];ident=row['id']
        expected={claim(row['source'],'asset'):-face,claim(row['source'],'liability'):face,claim(ident,'asset'):face,claim(ident,'liability'):-face,claim(reserve_id(buyer),'asset'):-cash,claim(reserve_id(buyer),'liability'):cash,claim(reserve_id(seller),'asset'):cash,claim(reserve_id(seller),'liability'):-cash}
        if face!=cash:expected.update({equity(seller,'CIV'):face-cash,equity(buyer,'CIV'):cash-face})
        opened=[asdict(Instrument(ident,'bond','CIV',buyer,'treasury',step,row['maturity'],rate_bps=row.get('coupon_bps',0),provenance=row['series']))];closed=[] if row['source_remaining'] else [row['source']]
        require(event['kind']==row['kind'] and event['reference']==ident and event['step']==step and list(event['opened'])==opened and list(event['closed'])==closed and Counter((p['account'],p['delta']) for p in event['postings'])==Counter(expected.items()) and not event['money_delta'],'bank trade title or settlement differs');return
    kind=row['kind'];ident=row['id'];bank=row['bank'];face=row['face'];cash=row['cash'];expected=[];opened=[];closed=[]
    def pair(i,n):
        if n:expected.extend([(claim(i,'asset'),n),(claim(i,'liability'),-n)])
    if kind=='omo_issue':
        pair(ident,face);pair(reserve_id(bank),-cash);pair('treasury:issuer',cash)
        opened=[asdict(Instrument(ident,'bond','CIV',bank,'treasury',step,row['maturity'],rate_bps=row.get('coupon_bps',0),provenance=row['series']))]
    elif kind=='omo_redeem':
        pair(ident,-cash);pair('treasury:issuer',-cash)
        if bank!='issuer':pair(reserve_id(bank),cash)
        if row['remaining']==0:closed=[ident]
    else:
        buy=kind=='omo_buy';seller=bank if buy else 'issuer';buyer='issuer' if buy else bank
        pair(row['source'],-face);pair(ident,face);pair(reserve_id(bank),cash if buy else -cash)
        if face!=cash:expected.extend([(equity(seller,'CIV'),face-cash),(equity(buyer,'CIV'),cash-face)])
        opened=[asdict(Instrument(ident,'bond','CIV',buyer,'treasury',step,row['maturity'],rate_bps=row.get('coupon_bps',0),provenance=row['series']))]
        if row['source_remaining']==0:closed=[row['source']]
    delta=reserve_change({**row,'status':'settled'});money=(('CIV',delta,0),) if delta else ()
    require(event['kind']==kind and event['reference']==ident and event['step']==step and list(event['opened'])==opened and list(event['closed'])==closed
            and Counter((p['account'],p['delta']) for p in event['postings'])==Counter(expected)
            and tuple(tuple(x) for x in event['money_delta'])==money,'market posting or ownership differs')


def audit_history(bridge,scenario,closing_step):
    raw=scenario.open_market_policy
    if raw is None:
        require(not any(e.kind in KINDS or any(i.id.startswith(PREFIX) for i in e.opened) for e in bridge.ledger.events),'market operations forbidden without policy');return
    banks=sorted(bridge.network.banks) if bridge.network is not None else ['bank']
    balances=defaultdict(int);registry={};closed=set();expected=None;cursor=0;step=0
    def begin():
        nonlocal expected,cursor
        if expected is not None:return
        reserve={b:balances[claim(reserve_id(b),'asset')] for b in banks}
        bills={i:dict(holder=r['creditor'],face=balances[claim(i,'asset')],maturity=r['maturity_step'],series=r['provenance'],**({'coupon_bps':r['rate_bps'],'interest':balances[claim(i,'asset','interest')]} if r['rate_bps'] else {})) for i,r in registry.items() if i not in closed}
        hh=[balances[claim(f'household:{h}','asset')] for h in range((scenario.population+scenario.household_size-1)//scenario.household_size)]
        rows,_=oracle(raw,step,bills,reserve,balances[claim('treasury:issuer','asset')],hh,scenario.household_liquidity_floor_cents,scenario.fiscal_monetary_regime);expected=[r for r in rows if r['status']=='settled'];cursor=0
    def finish():
        begin();require(cursor==len(expected),'missing market journal event')
    def advance(t):
        nonlocal step,expected
        if t<=step:return
        finish();milestones={step+1}|{r['step'] for r in raw['requests']}|{r['maturity_step'] for i,r in registry.items() if i not in closed}
        for m in sorted(x for x in milestones if step<x<t):
            step=m;expected=None;finish()
        step=t;expected=None
    for e in getattr(bridge,'shared_event_slice',bridge.event_slice)(0):
        t=e['step'];require(t<=closing_step,'future market history');advance(t);kind=e['kind']
        if kind in KINDS:
            require(t<closing_step,'market event at uncompleted period');begin();require(cursor<len(expected),'unauthorized market event');audit_postings(e,expected[cursor],step);cursor+=1
        elif kind.startswith('cb_facility_') or kind=='reserve_remuneration':finish()
        else:
            require(expected is None,'ordinary transaction after market settlement')
            require(not any(i['id'].startswith(PREFIX) for i in e['opened']) and not any(p['account'].startswith('i|'+PREFIX) for p in e['postings']),'unauthorized market security change')
        for i in e['opened']:
            if i['id'].startswith(PREFIX):registry[i['id']]=i
        for p in e['postings']:balances[p['account']]+=p['delta']
        closed.update(e['closed'])
    advance(closing_step)
