"""Actual simulation facility scheduling and independent account-level oracle.

Dated requests are deliberately finite; a request is all-or-nothing. The
first integrated regime supports bank-owned firm-loan pledges, reserve
servicing, arrears and explicitly authorized losses on exhausted collateral.
Live collateral assignment is not enabled. Interbank funding and the
explicit insolvency waterfall may coexist with secured issuer facilities.
"""
from collections import defaultdict, Counter
from dataclasses import asdict
from civitas.central_bank_facility import FacilityPolicy, SecuredFacility, PREFIX, PLEDGE, SERVICE
from civitas.monetary_ledger import Instrument, bounded, claim, equity, allowance
from civitas.central_bank_policy import reserve_id

ADVANCE='cb_facility_advance'
KINDS=(ADVANCE,)+SERVICE


def policy_from(raw):
    return FacilityPolicy(**{k:raw[k] for k in FacilityPolicy.__dataclass_fields__})


def validate_config(scenario):
    raw=scenario.central_bank_facility
    if not scenario.central_bank_enabled or scenario.central_bank_rate_bps is None:
        raise ValueError('facility requires an explicit issuer rate')
    required=set(FacilityPolicy.__dataclass_fields__)|{'requests','allow_insolvency_loss'}
    if type(raw) is not dict or not required<=set(raw)<=required|{'maintain_coverage'}:
        raise ValueError('invalid issuer facility configuration')
    if type(raw.get('maintain_coverage',False)) is not bool:
        raise ValueError('explicit collateral margin policy required')
    p=policy_from(raw)
    if p.rate_bps<scenario.central_bank_rate_bps or type(raw['allow_insolvency_loss']) is not bool or type(raw['requests']) is not list:
        raise ValueError('invalid policy corridor or facility request list')
    if scenario.deposit_resolution is not None and not raw['allow_insolvency_loss']:
        raise ValueError('combined resolution requires explicit issuer loss authority')
    for r in raw['requests']:
        if type(r) is not dict or set(r)!={'step','loan_id','cents'}:
            raise ValueError('invalid facility request')
        bounded(r['step'],'facility step')
        bounded(r['loan_id'],'collateral legal loan ID')
        bounded(r['cents'],'requested facility principal',1)


def _row(r):
    return dict(bank=r['debtor'],collateral=r['provenance'][len(PLEDGE):],principal=r['principal_minor'],
                interest=r['interest_minor'],rate=r['rate_bps'],opened=r['opened_step'],maturity=r['maturity_step'])


def book(bridge):
    return {r['id']:_row(r) for r in bridge.ledger.positions() if r['id'].startswith(PREFIX) and r['status']=='open'}


def validate_registry(bridge):
    banks=set(bridge.network.banks) if bridge.network is not None else {'bank'}
    rows=[r for r in bridge.ledger.positions() if r['id'].startswith(PREFIX)]
    pledged=set()
    for r in rows:
        if (r['kind']!='loan' or r['currency']!='CIV' or r['creditor']!='issuer' or r['debtor'] not in banks
                or r.get('allowance_minor',0) or not r['provenance'].startswith('pledge:loan:')):
            raise ValueError('invalid issuer facility instrument')
        col=bridge.ledger.position(r['provenance'][len(PLEDGE):])
        if col['creditor']!=r['debtor'] or col['kind']!='loan' or col['currency']!='CIV':
            raise ValueError('facility collateral identity differs')
        if r['status']=='open':
            if col['id'] in pledged:raise ValueError('duplicate active collateral pledge')
            pledged.add(col['id'])
    return len(rows)


def net_issuance(rows):
    return sum((r['cents'] if r['kind']==ADVANCE else -r['paid_interest']-r['paid_principal'])
               for r in rows if r['kind'] in KINDS and r['status']=='settled')


def execute(state,scenario):
    raw=scenario.central_bank_facility; p=policy_from(raw); bridge=state.deposit_bridge
    f=SecuredFacility(bridge.central_bank(),p);ledger=bridge.ledger;rows=[]
    for ident,r in sorted(book(bridge).items()):
        col=ledger.position(r['collateral']); bank=r['bank']
        before=ledger.position(f.cb._reserve(bank))['principal_minor']
        enforce=raw['allow_insolvency_loss'] and state.step>=r['maturity'] and not f._net(col)
        result=f.service(ident,step=state.step,enforce_collateral=enforce,authorize_loss=enforce,
                         maintain_coverage=raw.get('maintain_coverage',False))
        if result['recovered_collateral']:raise AssertionError('live claim assignment not supported')
        kind='cb_facility_resolution' if enforce else 'cb_facility_service'
        row=dict(kind=kind,id=ident,bank=bank,reserve_before=before,**result,
                 status='settled' if result['sequence'] is not None else 'zero')
        state.bank.reserves+=net_issuance([row]);rows.append(row)
    registry={r['id']:r for r in ledger.positions()}
    for index,request in enumerate(raw['requests']):
        if request['step']!=state.step:continue
        ident=PREFIX+str(index); colid='loan:'+str(request['loan_id']); col=registry.get(colid)
        bank=col['creditor'] if col is not None and col['status']=='open' else None
        offer=0
        if col is not None and col['status']=='open' and col['maturity_step']>state.step+p.term_periods:
            offer=f.offer(bank,colid,step=state.step)
        amount=request['cents'];event=None
        if amount<=offer:
            event=f.advance(ident,bank,colid,amount,step=state.step);state.bank.reserves+=amount
        rows.append(dict(kind=ADVANCE,id=ident,bank=bank,collateral=colid,offer=offer,cents=amount,
                         rate=p.rate_bps,maturity=state.step+p.term_periods,
                         status='settled' if event else 'rejected',sequence=event.sequence if event else None))
    return rows


def require(ok,message):
    if not ok:raise AssertionError(message)


def oracle(raw,step,active,reserves,equities,collateral):
    """Independent integer oracle, using reconstructed closing firm claims."""
    rows=[]
    if raw is None:return rows
    for ident,r in sorted(list(active.items())):
        b=r['bank']; before=reserves[b]; p=r['principal']; i=r['interest']
        accrued=p*r['rate']//10000;i+=accrued
        ip=min(i,before);i-=ip
        mature=step>=r['maturity']
        col=collateral.get(r['collateral']); net=col['net'] if col else 0
        coverage=net*(10000-raw['haircut_bps'])//10000
        margin=max(0,p-coverage) if raw.get('maintain_coverage',False) else 0
        pp=min(p if mature else margin,before-ip);p-=pp
        enforce=raw['allow_insolvency_loss'] and mature and not net
        loss=min(p+i,max(0,accrued-equities[b])) if enforce and before==ip+pp else 0
        li=min(i,loss);i-=li;p-=loss-li
        status='settled' if accrued or ip or pp or loss else 'zero'
        rows.append(dict(kind='cb_facility_resolution' if enforce else 'cb_facility_service',id=ident,bank=b,
            reserve_before=before,accrued=accrued,paid_interest=ip,paid_principal=pp,recovered_collateral=0,
            issuer_loss=loss,loss_interest=li,loss_principal=loss-li,principal=p,interest=i,delinquent=bool(mature and p+i),status=status,
            **({'margin_call':margin,'uncovered_principal':max(0,p-coverage)} if raw.get('maintain_coverage',False) else {})))
        reserves[b]-=ip+pp;equities[b]+=loss-accrued
        if p+i:r.update(principal=p,interest=i)
        else:del active[ident]
    for idx,request in enumerate(raw['requests']):
        if request['step']!=step:continue
        ident=PREFIX+str(idx);colid='loan:'+str(request['loan_id']); col=collateral.get(colid)
        b=col['bank'] if col else None
        offer=0; maturity=step+raw['term_periods']; rate=raw['rate_bps']
        if (col and col['net']>0 and col['maturity']>maturity and equities[b]>0
                and not any(r['collateral']==colid for r in active.values())):
            offer=max(0,min(raw['max_outstanding_minor']-sum(r['principal'] for r in active.values()),
                            col['net']*(10000-raw['haircut_bps'])//10000))
        n=request['cents'];status='settled' if n<=offer else 'rejected'
        rows.append(dict(kind=ADVANCE,id=ident,bank=b,collateral=colid,offer=offer,cents=n,
                         rate=rate,maturity=maturity,status=status))
        if status=='settled':
            reserves[b]+=n;active[ident]=dict(bank=b,collateral=colid,principal=n,interest=0,rate=rate,opened=step,maturity=maturity)
    return rows


def audit_rows(replay,rows,contracts):
    raw=replay.scenario.central_bank_facility
    if raw is None:
        require(not rows and not replay.facilities,'unexpected facility rows');return
    multi=hasattr(replay,'reserve')
    reserves=dict(replay.reserve) if multi else {'bank':replay.data['reserves']}
    collateral={f'loan:{x[5]}':dict(bank=replay.lender_for(x[1]) if multi else 'bank',
                net=x[2]-replay.allowances.get(x[5],0),maturity=x[3]+x[7]) for x in contracts}
    if multi:
        from civitas.funding_audit import net_value
        equities={b:reserves[b]-replay.local[b]-replay.facility_debt(b)+replay.bill_assets(b)+net_value(replay.funding,b)+sum(x[2]+x[9]-replay.allowances.get(x[5],0)
                   for x in contracts if replay.lender_for(x[1])==b) for b in reserves}
    else:equities={'bank':replay.equity(contracts)}
    expected=oracle(raw,replay.opening_book.step,replay.facilities,reserves,equities,collateral)
    require(len(rows)==len(expected),'missing or extra facility row')
    for observed,wanted in zip(rows,expected,strict=True):
        seq=observed.get('sequence');require(type(seq) is int if wanted['status']=='settled' else seq is None,'facility journal sequence mismatch')
        require(observed=={**wanted,'sequence':seq},'facility decision or service differs from independent oracle')
    replay.data['reserves']=sum(reserves.values())
    if multi:replay.reserve=reserves


def audit_postings(event,row,step):
    b=row['bank'];ident=row['id'];kind=row['kind'];expected=[]
    def pair(i,n,component='principal'):
        if n:expected.extend([(claim(i,'asset',component),n),(claim(i,'liability',component),-n)])
    def eq(n):
        if n:expected.extend([(equity('issuer','CIV'),-n),(equity(b,'CIV'),n)])
    opened=[];closed=[]
    if kind==ADVANCE:
        n=row['cents'];pair(ident,n);pair(reserve_id(b),n)
        opened=[asdict(Instrument(ident,'loan','CIV','issuer',b,step,row['maturity'],row['rate'],provenance=PLEDGE+row['collateral']))]
    else:
        accrued=row['accrued'];ip=row['paid_interest'];pp=row['paid_principal'];loss=row['issuer_loss']
        li,lp=row['loss_interest'],row['loss_principal']
        require(li>=0 and lp>=0 and li+lp==loss,'invalid facility loss component')
        pair(ident,accrued,'interest');eq(accrued)
        pair(ident,-ip,'interest');pair(ident,-pp);pair(reserve_id(b),-ip-pp)
        pair(ident,-li,'interest');pair(ident,-lp);eq(-loss)
        if not row['principal']+row['interest']:closed=[ident]
    actual=Counter((p['account'],p['delta']) for p in event['postings'])
    d=net_issuance([row]);money=(('CIV',d,0),) if d else ()
    require(event['step']==step and event['reference']==ident and event['kind']==kind
            and list(event['opened'])==opened and list(event['closed'])==closed
            and actual==Counter(expected)
            and tuple(tuple(x) for x in event['money_delta'])==money,'facility postings or monetary bridge differs')


def audit_history(bridge,scenario,closing_step):
    raw=scenario.central_bank_facility
    if raw is None:
        require(not any(e.kind.startswith('cb_facility_') or any(i.id.startswith(PREFIX) for i in e.opened) for e in bridge.ledger.events),'facility forbidden without explicit policy')
        return
    events=getattr(bridge,'shared_event_slice',bridge.event_slice)(0)
    banks=sorted(bridge.network.banks) if bridge.network is not None else ['bank']
    balances=defaultdict(int);registry={};closed=set();step=0;expected=None;cursor=0
    def begin():
        nonlocal expected,cursor
        if expected is not None:return
        reserves={b:balances[claim(reserve_id(b),'asset')] for b in banks}
        equities={b:-balances[equity(b,'CIV')] for b in banks}
        collateral={i:dict(bank=r['creditor'],net=0 if i in closed else balances[claim(i,'asset')]+balances[allowance(i)],maturity=r['maturity_step'])
                    for i,r in registry.items() if i.startswith('loan:') and i not in closed}
        active={i:dict(bank=r['debtor'],collateral=r['provenance'][len(PLEDGE):],principal=balances[claim(i,'asset')],
                       interest=balances[claim(i,'asset','interest')],rate=r['rate_bps'],opened=r['opened_step'],maturity=r['maturity_step'])
                for i,r in registry.items() if i.startswith(PREFIX) and i not in closed}
        expected=[r for r in oracle(raw,step,active,reserves,equities,collateral) if r['status']=='settled'];cursor=0
    def finish():
        begin();require(cursor==len(expected),'missing facility journal event')
    def advance_to(t):
        nonlocal step,expected
        if step>=t:return
        finish()
        # With no events between these milestones, stocks are constant.
        # A first missing service, due principal or dated request is detected
        # without iterating an attacker-controlled period count.
        milestones={step+1}|{r['step'] for r in raw['requests']}|{r['maturity_step'] for i,r in registry.items() if i.startswith(PREFIX) and i not in closed}
        for m in sorted(x for x in milestones if step<x<t):
            step=m;expected=None;finish()
        step=t;expected=None
    for event in events:
        t=event['step'];require(t<=closing_step,'future facility history')
        advance_to(t)
        kind=event['kind']
        if kind in KINDS:
            require(t<closing_step,'facility event at uncompleted period')
            begin();require(cursor<len(expected),'unauthorized facility journal event')
            row=expected[cursor];cursor+=1;audit_postings(event,row,step)
        elif kind=='reserve_remuneration':finish()
        else:
            require(expected is None,'ordinary transaction after facility settlement')
            require(not any(i['id'].startswith(PREFIX) for i in event['opened']), 'unauthorized facility opening')
            facility_changes=[p for p in event['postings'] if p['account'].startswith('i|'+PREFIX)]
            if kind=='bank_resolution':
                from civitas.resolution_audit import allocate
                policy=scenario.deposit_resolution
                require(policy is not None and raw['allow_insolvency_loss'] and event['reference'].startswith('resolution:'), 'unauthorized issuer resolution')
                b,cap=event['reference'][len('resolution:'):].rsplit(':',1)
                require(b in banks and cap==str(policy['protected_cap_minor']), 'invalid resolution provenance')
                deficit=max(0,balances[equity(b,'CIV')])
                junior=sum(balances[claim(i,'asset')]+balances[claim(i,'asset','interest')] for i,r in registry.items()
                           if i.startswith('funding:') and i not in closed and r['debtor']==b)
                uncovered={}
                for i,r in registry.items():
                    if i.startswith(PREFIX) and i not in closed and r['debtor']==b:
                        col=r['provenance'][len(PLEDGE):]
                        net=0 if col in closed else balances[claim(col,'asset')]+balances[allowance(col)]
                        uncovered[i]=max(0,balances[claim(i,'asset')]+balances[claim(i,'asset','interest')]-net)
                cuts=allocate(min(max(0,deficit-junior),sum(uncovered.values())),uncovered)
                wanted=[]
                for i,n in sorted(cuts.items()):
                    ip=min(n,balances[claim(i,'asset','interest')]);pp=n-ip
                    for component,v in [('interest',ip),('principal',pp)]:
                        if v:wanted.extend([(claim(i,'asset',component),-v),(claim(i,'liability',component),v)])
                require(Counter((p['account'],p['delta']) for p in facility_changes)==Counter(wanted), 'issuer resolution cuts differ from checkpoint oracle')
            else:
                require(not facility_changes, 'unauthorized facility claim change')
        for i in event['opened']:registry[i['id']]=i
        for p in event['postings']:balances[p['account']]+=p['delta']
        closed.update(event['closed'])
        if kind in SERVICE:
            require(balances[claim(row['id'],'asset')]==row['principal'] and balances[claim(row['id'],'asset','interest')]==row['interest'],'facility loss allocation or outstanding stock differs')
    advance_to(closing_step)
