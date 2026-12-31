"""Dated, funded end-of-period issuer conversions and independent replay.

Notes remain separately redeemable household financial assets; the existing
retail market accepts commercial deposits. Treasury issuer balances are not
spendable through the fiscal cash projection until swept back. No conversion
is income, expenditure, loan origination, or production.
"""
from civitas.monetary_ledger import bounded, claim
from civitas.numeric import I64_MAX

NOTE_KINDS = ('currency_issue', 'currency_redemption')
KINDS = NOTE_KINDS + ('treasury_sweep_in', 'treasury_sweep_out')


def validate_schedule(scenario):
    rows = scenario.central_bank_operations
    if not scenario.central_bank_enabled or type(rows) is not list:
        raise ValueError('central bank operations require explicit issuer mode and a list')
    count = (scenario.population + scenario.household_size - 1) // scenario.household_size
    for row in rows:
        if type(row) is not dict or row.get('kind') not in KINDS:
            raise ValueError('invalid central bank operation')
        keys = {'step', 'kind', 'cents'} | ({'household'} if row['kind'] in NOTE_KINDS else set())
        # A sweep may name the commercial balance to restore instead of an amount.
        amount = 'target_cents' if row['kind'] == 'treasury_sweep_out' and 'target_cents' in row else 'cents'
        if set(row) != keys - {'cents'} | {amount}:
            raise ValueError('invalid central bank operation fields')
        bounded(row['step'], 'central bank operation step')
        bounded(row[amount], 'central bank operation amount', 1)
        if 'household' in row:
            bounded(row['household'], 'currency holder', 0, count - 1)


def sweep_amount(request, deposit, wallet):
    """Fixed amount, or what restores the declared balance from money already held."""
    if 'target_cents' in request:
        return max(0, min(request['target_cents']-deposit, wallet))
    return request['cents']


def execute(state, scenario):
    bridge = state.deposit_bridge
    cb = bridge.central_bank()
    ledger = bridge.ledger
    trace = []
    def convert(i,request):
        kind = request['kind']
        household = kind in NOTE_KINDS
        h = request.get('household', 0)
        deposit = bridge._checked_deposit(state, 'household' if household else 'government', h)
        wallet = f'notes:{h}' if household else 'treasury:issuer'
        d = ledger.position(deposit)
        reserve = cb._reserve(d['debtor'])
        a, r = d['principal_minor'], ledger.position(reserve)['principal_minor']
        w = (bridge.household_notes(len(state.household_cash))[h] if household else bridge.treasury_balance())
        into_issuer = kind in ('currency_issue', 'treasury_sweep_in')
        n = sweep_amount(request, a, w)
        eligible = n > 0 and (n <= min(a, r) and w <= I64_MAX-n if into_issuer else
                    n <= w and max(a, r) <= I64_MAX-n)
        event = None
        if eligible:
            ref = f'cb:{state.step}:{i}'
            if household:
                event = cb.exchange_notes(deposit, wallet, n, issue=into_issuer, step=state.step, reference=ref)
            else:
                event = cb.treasury_sweep(deposit, wallet, n, to_issuer=into_issuer, step=state.step, reference=ref)
            bridge._sync(state, 'household' if household else 'government', h, deposit)
            state.bank.reserves += -n if into_issuer else n
        trace.append({**request, 'cents':n, 'index':i, 'deposit_before':a, 'reserve_before':r,
                      'wallet_before':w, 'status':'settled' if eligible else 'rejected',
                      'sequence':event.sequence if event is not None else None})
    schedule=scenario.central_bank_operations or []
    for i,request in enumerate(schedule):
        if request['step']==state.step:convert(i,request)
    from civitas.portfolio import note_orders
    reserves=bridge.network.reserve_balances() if bridge.network is not None else {'bank':state.bank.reserves}
    for i,request in enumerate(note_orders(scenario,state.step,list(map(int,state.household_cash)),bridge.household_notes(len(state.household_cash)),reserves),len(schedule)):
        convert(i,request)
    if scenario.open_market_policy is not None:
        from civitas.open_market_period import execute as execute_market
        trace.extend(execute_market(state,scenario))
    if scenario.central_bank_facility is not None:
        from civitas.central_bank_facility_period import execute as execute_facilities
        trace.extend(execute_facilities(state,scenario))
    if scenario.central_bank_rate_bps is not None:
        from civitas.central_bank_policy import remunerate
        from civitas.monetary_rule import effective_rate
        trace.extend(remunerate(state, effective_rate(scenario,state.step,bridge.policy_history)))
    return trace


def require(ok, message):
    if not ok:
        raise AssertionError(message)


def audit_cash(accounts, notes, treasury, period):
    """Independent account-level oracle; bank replay checks local reserve input."""
    previous = -1
    for row in period.metrics['central_bank_operations']:
        if row["kind"].startswith("omo_"):
            from civitas.open_market_period import reserve_change,treasury_change
            from civitas.household_bills import KINDS as hh_kinds,changes
            if row['kind'] in hh_kinds:
                for h,n in changes(row)[0].items():
                    accounts['household'][h]+=n
                    require(0<=accounts['household'][h]<=I64_MAX,'household market settlement out of bounds')
            accounts["bank"][0]+=reserve_change(row);treasury+=treasury_change(row)
            continue
        if row["kind"].startswith("cb_facility_"):
            from civitas.central_bank_facility_period import net_issuance
            accounts["bank"][0]+=net_issuance([row])
            continue
        if row["kind"] == "reserve_remuneration":
            from civitas.central_bank_policy import audit_cash_row
            audit_cash_row(accounts,row)
            continue
        kind = row['kind']; n = bounded(row['cents'], 'conversion', 0 if 'target_cents' in row else 1)
        require(kind in KINDS and row['index'] > previous, 'issuer request order differs')
        previous = row['index']
        household = kind in NOTE_KINDS; h = row.get('household', 0)
        a = accounts['household' if household else 'government']
        w = notes[h] if household else treasury
        require(row['deposit_before'] == a[h] and row['wallet_before'] == w,
                'issuer operation opening stocks differ')
        if 'target_cents' in row:
            require(n == max(0, min(row['target_cents']-a[h], w)), 'need-based Treasury transfer differs')
        r = row['reserve_before']
        require(0 <= r <= accounts['bank'][0], 'issuer operation reserve outside aggregate')
        sign = 1 if kind in ('currency_issue','treasury_sweep_in') else -1
        change = sign*n
        allowed = n > 0 and (0 <= a[h]-change <= I64_MAX and 0 <= w+change <= I64_MAX
                   and 0 <= r-change <= I64_MAX)
        require(row['status'] == ('settled' if allowed else 'rejected'), 'issuer settlement decision differs')
        if allowed:
            require(type(row['sequence']) is int, 'missing issuer journal sequence')
            a[h] -= change; accounts['bank'][0] -= change
            if household: notes[h] += change
            else: treasury += change
        else:
            require(row['sequence'] is None, 'rejected conversion has journal sequence')
    return treasury


def audit_banks(replay, period, contracts):
    """Replay reserve and deposit movement for each independent bank book."""
    all_rows = period.metrics['central_bank_operations']
    trace = [r for r in all_rows if r['kind'] in KINDS]
    market_rows=[r for r in all_rows if r['kind'].startswith('omo_')]
    facility_rows=[r for r in all_rows if r['kind'].startswith('cb_facility_')]
    policy_rows = [r for r in all_rows if r['kind'] == 'reserve_remuneration']
    require(all_rows == trace + market_rows + facility_rows + policy_rows, 'issuer policy chronology differs')
    expected = [(i, request) for i, request in enumerate(replay.scenario.central_bank_operations or [])
                if request['step'] == replay.opening_book.step]
    require(len(trace)>=len(expected),'scheduled issuer request missing')
    treasury=replay.opening_book.issuer_treasury
    households=list(replay.opening_book.household_cash)
    for tx in period.transactions:
        if tx['source']=='household':households[tx['source_id']]-=tx['cents']
        if tx['destination']=='household':households[tx['destination_id']]+=tx['cents']
    from civitas.resolution_audit import deltas
    for ident,n in deltas(period.bank_transactions):
        if ident.startswith('household:'):households[int(ident.split(':')[1])]+=n
    notes=list(replay.opening_book.household_notes)
    def apply(row,i,request):
        nonlocal treasury
        require(row['index']==i and all(row[k]==v for k,v in request.items()), 'unauthorized issuer request')
        household = request['kind'] in NOTE_KINDS
        h = request.get('household',0)
        multi = hasattr(replay,'reserve')
        bank = replay.bank_for('household' if household else 'government',h) if multi else None
        r = replay.reserve[bank] if multi else replay.data['reserves']
        require(row['reserve_before']==r,'issuer local reserve differs from independent bank replay')
        if row['status'] == 'settled':
            n = row['cents'] if request['kind'] in ('currency_issue','treasury_sweep_in') else -row['cents']
            replay.data['reserves']-=n; replay.deposits-=n
            if household:
                replay.households-=n;households[h]-=n;notes[h]+=n
            else:treasury+=n
            if multi:
                replay.reserve[bank]-=n;replay.local[bank]-=n
                if replay.accounts is not None:
                    replay.accounts[f"{'household' if household else 'government'}:{h}"]-=n
            require(replay.data['reserves']>=0 and replay.deposits>=0 and replay.households>=0,'negative issuer-converted bank stock')

    for row,(i,request) in zip(trace[:len(expected)],expected,strict=True):apply(row,i,request)
    from civitas.portfolio import note_orders
    reserves=replay.reserve if hasattr(replay,'reserve') else {'bank':replay.data['reserves']}
    generated=note_orders(replay.scenario,replay.opening_book.step,households,notes,reserves)
    require(len(trace)==len(expected)+len(generated),'endogenous currency allocation missing or extra')
    for i,(row,request) in enumerate(zip(trace[len(expected):],generated,strict=True),len(replay.scenario.central_bank_operations or [])):
        require(row['status']=='settled','unfunded endogenous currency allocation');apply(row,i,request)
    from civitas.open_market_period import audit_rows as audit_market_rows
    audit_market_rows(replay,market_rows,treasury,households)
    from civitas.central_bank_facility_period import audit_rows
    audit_rows(replay,facility_rows,contracts)
    if replay.scenario.central_bank_facility is not None:
        loss=sum(r.get('issuer_loss',0) for r in facility_rows)+sum(sum(r.get('issuer_debt',{}).values()) for r in period.bank_transactions if r['kind']=='bank_resolution')
        require(period.metrics['central_bank_facility_loss_cents']==loss and period.metrics['central_bank_facility_outstanding_cents']==replay.facility_debt(), 'issuer facility observations differ')
    from civitas.central_bank_policy import audit_bank_rows
    audit_bank_rows(replay,policy_rows)


def audit_postings(event,row,book):
    """Exact signed journal legs from authorized request, not producer posting builder."""
    if row['kind'].startswith('omo_'):
        from civitas.open_market_period import audit_postings as audit_market_postings
        audit_market_postings(event,row,book.step)
        return
    if row['kind'].startswith('cb_facility_'):
        from civitas.central_bank_facility_period import audit_postings as audit_facility_postings
        audit_facility_postings(event,row,book.step)
        return
    if row['kind']=='reserve_remuneration':
        from civitas.central_bank_policy import audit_postings as audit_policy_postings
        audit_policy_postings(event,row,book.step)
        return
    kind=row['kind']; h=row.get('household',0); household=kind in NOTE_KINDS
    n=row['cents'] if kind in ('currency_issue','treasury_sweep_in') else -row['cents']
    dep=f'household:{h}' if household else 'government:0'
    wallet=f'notes:{h}' if household else 'treasury:issuer'
    reserve='opening-reserve' if book.deposit_banks is None else f'reserve:bank:{h%len(book.deposit_banks)}'
    expected={}
    for ident,v in ((dep,-n),(reserve,-n),(wallet,n)):
        expected[claim(ident,'asset')]=v;expected[claim(ident,'liability')]=-v
    actual={p['account']:p['delta'] for p in event['postings']}
    require(len(event['postings'])==len(expected) and actual==expected,'issuer journal postings differ')
    require(event['kind']==kind and event['reference']==f"cb:{book.step}:{row['index']}" and not event['closed'],'issuer journal provenance differs')
    expected_delta=() if household else (('CIV',-n,0),)
    require(tuple(tuple(x) for x in event['money_delta'])==expected_delta,'issuer monetary boundary differs')
    if event['opened']:
        require(kind=='currency_issue' and len(event['opened'])==1,'unexpected issuer instrument opening')
        inst=event['opened'][0]
        require(inst['id']==wallet and inst['creditor']==f'h:{h}' and inst['debtor']=='issuer' and inst['kind']=='currency' and inst['currency']=='CIV' and inst['opened_step']==book.step and inst['provenance']==event['reference'],'issuer wallet identity differs')


def audit_history(state,scenario):
    """Reject non-scheduled issuer movements in restored checkpoints."""
    from types import SimpleNamespace
    b=state.deposit_bridge
    from civitas.open_market import KINDS as market_kinds
    genesis=0;seen=set();previous=(-1,-1)
    deposit_claim=claim('government:0','asset');wallet_claim=claim('treasury:issuer','asset');treasury_after=(0,0)
    from civitas.central_bank_policy import audit_policy_history
    audit_policy_history(b,scenario,state.step)
    from civitas.central_bank_facility_period import audit_history as audit_facility_history
    audit_facility_history(b,scenario,state.step)
    from civitas.open_market_period import audit_history as audit_market_history
    audit_market_history(b,scenario,state.step)
    from civitas.portfolio import audit_note_history
    audit_note_history(b,scenario,state.step)
    for event in getattr(b,'shared_event_slice',b.event_slice)(0):
        kind=event['kind']
        treasury_deposit,treasury_wallet=treasury_after
        treasury_after=(treasury_deposit+sum(p['delta'] for p in event['postings'] if p['account']==deposit_claim),
                        treasury_wallet+sum(p['delta'] for p in event['postings'] if p['account']==wallet_claim))
        special=any(p['account'].startswith(('i|notes:','i|treasury:issuer|')) for p in event['postings']) or any(
            inst['kind'] in ('currency','treasury_deposit') for inst in event['opened'])
        if kind=='treasury_account_open':
            genesis+=1
            require(genesis==1 and event['step']==0 and event['reference']=='central_bank_genesis' and not event['postings']
                    and not event['closed'] and len(event['opened'])==1 and event['opened'][0]['id']=='treasury:issuer',
                    'invalid issuer genesis history')
        elif kind in market_kinds:
            pass  # independent market history verified above
        elif kind in ('cb_facility_advance','cb_facility_service','cb_facility_resolution'):
            pass  # facility authorization/history verified separately
        elif kind == 'reserve_remuneration':
            pass  # independent full issuer history replay above
        elif kind in KINDS:
            parts=event['reference'].split(':')
            require(len(parts)==3 and parts[0]=='cb' and parts[1]==str(event['step']) and parts[2].isdecimal(), 'invalid issuer operation reference')
            i=int(parts[2]);schedule=scenario.central_bank_operations or []
            if i>=len(schedule) and (scenario.portfolio_policy or {}).get('currency_target_bps') is not None:
                require(kind in NOTE_KINDS,'unexpected generated issuer operation');continue  # independent portfolio history above
            require(i<len(schedule) and i not in seen and event['step']<state.step and (event['step'],i)>previous,'duplicate, out-of-order or future issuer history')
            previous=(event['step'],i)
            row=schedule[i]
            if 'target_cents' in row:
                # Amount follows from the two Treasury balances in the replayed journal.
                row={**row,'cents':sweep_amount(row,treasury_deposit,treasury_wallet)}
                require(row['cents']>0,'unneeded Treasury transfer')
            require(row['step']==event['step'] and row['kind']==kind,'unscheduled issuer journal event')
            audit_postings(event,{**row,'index':i},SimpleNamespace(step=event['step'],deposit_banks=b.network.banks if b.network is not None else None))
            seen.add(i)
        else:
            require(not special,'unauthorized issuer wallet movement')
    require(genesis==1,'missing issuer treasury genesis')
