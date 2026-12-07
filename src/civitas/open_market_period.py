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
from civitas import household_bills as hb


def policy_from(raw):return MarketPolicy(**{k:raw[k] for k in MarketPolicy.__dataclass_fields__})


def validate(scenario):
    raw=scenario.open_market_policy
    if not scenario.central_bank_enabled or type(raw) is not dict or set(raw)!=set(MarketPolicy.__dataclass_fields__)|{'requests'}:
        raise ValueError('open-market operations require explicit issuer and market policy')
    p=policy_from(raw)
    if type(raw['requests']) is not list:raise ValueError('dated market requests required')
    for i,r in enumerate(raw['requests']):
        if type(r) is not dict or r.get('kind') not in KINDS[:3]+hb.KINDS[:2]:raise ValueError('invalid market request')
        if r['kind'] in hb.KINDS:
            issue=r['kind']==hb.ISSUE
            if set(r)!={'step','kind','buyer','face'}|({'maturity'} if issue else {'seller','source','price_bps'}):raise ValueError('invalid household bill order fields')
            step=bounded(r['step'],'market step');count=(scenario.population+scenario.household_size-1)//scenario.household_size
            bounded(r['buyer'],'bill buyer',0,count-1);n=bounded(r['face'],'market face',1,p.max_face_minor)
            if issue:bounded(r['maturity'],'bill maturity',step+1)
            else:
                bounded(r['seller'],'bill seller',0,count-1)
                if r['buyer']==r['seller']:raise ValueError('same household bill counterparties')
                j=bounded(r['source'],'source request index',0,i-1)
                if raw['requests'][j]['step']>step:raise ValueError('bill source from future')
                bps=bounded(r['price_bps'],'market price',p.min_price_bps,p.max_price_bps);bounded(n*bps//10000,'settlement price',1)
            continue
        issue=r['kind']=='omo_issue' 
        if set(r)!={'step','kind','bank_index','face'}|({'maturity'} if issue else {'source','price_bps'}):
            raise ValueError('invalid market request fields')
        step=bounded(r['step'],'market step');bounded(r['bank_index'],'bank index',0,scenario.deposit_bank_count-1)
        n=bounded(r['face'],'market face',1,p.max_face_minor)
        if issue:bounded(r['maturity'],'bill maturity',step+1)
        else:
            j=bounded(r['source'],'source request index',0,i-1)
            if raw['requests'][j]['step']>step:raise ValueError('bill source from future')
            bps=bounded(r['price_bps'],'market price',p.min_price_bps,p.max_price_bps)
            bounded(n*bps//10000,'settlement price',1)


def book(bridge):
    return {r['id']:dict(holder=r['creditor'],face=r['principal_minor'],maturity=r['maturity_step'],series=r['provenance'])
            for r in bridge.ledger.positions() if r['id'].startswith(PREFIX) and r['status']=='open'}


def validate_registry(bridge):
    rows=[r for r in bridge.ledger.positions() if r['id'].startswith(PREFIX)]
    banks=set(bridge.network.banks) if bridge.network is not None else {'bank'}
    for r in rows:
        if (r['kind']!='bond' or r['currency']!='CIV' or r['debtor']!='treasury' or r['creditor'] not in banks|{'issuer'} and not (r['creditor'].startswith('h:') and bridge.ledger.entity_kind(r['creditor'])=='household')
                or r['rate_bps'] or r['interest_minor'] or not r['provenance'].startswith(SERIES)
                or r['priority']!=0):raise ValueError('invalid market security registry')
    return len(rows)


def bank_name(index,banks):return 'bank' if len(banks)==1 else f'bank:{index}'


def reserve_change(row):
    if row['status']!='settled':return 0
    if row['kind'] in hb.KINDS:return sum(hb.changes(row)[1].values())
    return {'omo_issue':-row['cash'],'omo_buy':row['cash'],'omo_sell':-row['cash'],
            'omo_redeem':row['cash'] if row['bank']!='issuer' else 0}[row['kind']]


def treasury_change(row):
    if row['status']!='settled':return 0
    if row['kind'] in hb.KINDS:return hb.treasury_change(row)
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
            if r['holder'].startswith('h:'):
                bills,reserves,cash=household_inputs();row,_=hb.plan_redemption(ident,bills[ident],bills,reserves,cash,bridge.treasury_balance());record_household(row);continue
            cash=min(r['face'],bridge.treasury_balance())
            record(dict(kind='omo_redeem',id=ident,bank=r['holder'],face=r['face'],cash=cash,
                        remaining=r['face']-cash),m.redeem(ident,step=step))
    banks=bridge.network.banks if bridge.network is not None else {'bank':None}
    for i,r in enumerate(raw['requests']):
        if r['step']!=step:continue
        if r['kind'] in hb.KINDS:
            bills,reserves,cash=household_inputs();row=hb.plan_order(raw,i,r,bills,reserves,cash,scenario.household_liquidity_floor_cents,bridge.treasury_balance());record_household(row);continue
        ident=PREFIX+str(i);bank=bank_name(r['bank_index'],banks);n=r['face'];kind=r['kind']
        balances=book(bridge);reserve=bridge.ledger.position(m.cb._reserve(bank))['principal_minor'];event=None
        if kind=='omo_issue':
            eligible=reserve>=n and sum(x['face'] for x in balances.values())+n<=p.max_face_minor
            row=dict(kind=kind,id=ident,bank=bank,face=n,cash=n,maturity=r['maturity'],series=SERIES+ident,index=i)
            if eligible:event=m.issue(ident,bank,n,step=step,maturity=r['maturity'])
        else:
            source=PREFIX+str(r['source']);s=balances.get(source);buy=kind=='omo_buy';cash=n*r['price_bps']//10000
            eligible=bool(s and s['holder']==(bank if buy else 'issuer') and s['maturity']>step and s['face']>=n and (buy or reserve>=cash))
            row=dict(kind=kind,id=ident,bank=bank,source=source,face=n,cash=cash,price_bps=r['price_bps'],
                     maturity=s['maturity'] if s else None,series=s['series'] if s else None,
                     source_remaining=s['face']-n if eligible else s['face'] if s else None,index=i)
            if eligible:event=m.trade(source,ident,bank,n,r['price_bps'],buy=buy,step=step)
        record(row,event)
    return rows


def oracle(raw,step,bills,reserves,treasury,households=None,liquidity_floor=0):
    """Independent nominal book oracle; mutate detached stocks only."""
    from fractions import Fraction
    from math import floor
    if raw is None:return [],treasury
    result=[]
    for ident,b in sorted(list(bills.items())):
        if step<b['maturity']:continue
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
            source=PREFIX+str(request['source']);old=bills.get(source);buy=kind=='omo_buy';seller=bank if buy else 'issuer';buyer='issuer' if buy else bank
            price=floor(Fraction(face*request['price_bps'],10000));ok=old is not None and old['holder']==seller and old['maturity']>step and old['face']>=face and (buy or price<=reserves[bank])
            maturity=old['maturity'] if old else None;series=old['series'] if old else None
            remaining=(old['face']-face if ok else old['face']) if old else None
            row=dict(kind=kind,id=ident,bank=bank,source=source,face=face,cash=price,price_bps=request['price_bps'],maturity=maturity,series=series,source_remaining=remaining,index=i)
            if ok:
                reserves[bank]+=price if buy else -price;bills[ident]=dict(holder=buyer,face=face,maturity=maturity,series=series)
                if remaining:old['face']=remaining
                else:del bills[source]
        result.append({**row,'status':'settled' if ok else 'rejected'})
    return result,treasury


def require(ok,message):
    if not ok:raise AssertionError(message)


def audit_rows(replay,rows,treasury,households=None):
    multi=hasattr(replay,'reserve');reserves=dict(replay.reserve) if multi else {'bank':replay.data['reserves']}
    expected,_=oracle(replay.scenario.open_market_policy,replay.opening_book.step,replay.bills,reserves,treasury,households,replay.scenario.household_liquidity_floor_cents)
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
    kind=row['kind'];ident=row['id'];bank=row['bank'];face=row['face'];cash=row['cash'];expected=[];opened=[];closed=[]
    def pair(i,n):
        if n:expected.extend([(claim(i,'asset'),n),(claim(i,'liability'),-n)])
    if kind=='omo_issue':
        pair(ident,face);pair(reserve_id(bank),-cash);pair('treasury:issuer',cash)
        opened=[asdict(Instrument(ident,'bond','CIV',bank,'treasury',step,row['maturity'],provenance=row['series']))]
    elif kind=='omo_redeem':
        pair(ident,-cash);pair('treasury:issuer',-cash)
        if bank!='issuer':pair(reserve_id(bank),cash)
        if row['remaining']==0:closed=[ident]
    else:
        buy=kind=='omo_buy';seller=bank if buy else 'issuer';buyer='issuer' if buy else bank
        pair(row['source'],-face);pair(ident,face);pair(reserve_id(bank),cash if buy else -cash)
        if face!=cash:expected.extend([(equity(seller,'CIV'),face-cash),(equity(buyer,'CIV'),cash-face)])
        opened=[asdict(Instrument(ident,'bond','CIV',buyer,'treasury',step,row['maturity'],provenance=row['series']))]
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
        bills={i:dict(holder=r['creditor'],face=balances[claim(i,'asset')],maturity=r['maturity_step'],series=r['provenance']) for i,r in registry.items() if i not in closed}
        hh=[balances[claim(f'household:{h}','asset')] for h in range((scenario.population+scenario.household_size-1)//scenario.household_size)]
        rows,_=oracle(raw,step,bills,reserve,balances[claim('treasury:issuer','asset')],hh,scenario.household_liquidity_floor_cents);expected=[r for r in rows if r['status']=='settled'];cursor=0
    def finish():
        begin();require(cursor==len(expected),'missing market journal event')
    def advance(t):
        nonlocal step,expected
        if t<=step:return
        finish();milestones={step+1}|{r['step'] for r in raw['requests']}|{r['maturity_step'] for i,r in registry.items() if i not in closed}
        for m in sorted(x for x in milestones if step<x<t):
            step=m;expected=None;finish()
        step=t;expected=None
    for e in bridge.event_slice(0):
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
