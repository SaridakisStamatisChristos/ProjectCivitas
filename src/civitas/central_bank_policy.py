"""M3.2 fixed per-period reserve remuneration on actual issuer liabilities.

The scenario's nonnegative rate is in basis points per simulation period,
not annualized. Each bank earns floor(closing reserves * rate / 10000),
with no fractional carry. The central bank books an expense and the bank
books income against newly issued reserves. There is no lending facility
or policy feedback in this increment.
"""
from civitas.monetary_ledger import Posting, bounded, claim, equity

KIND = 'reserve_remuneration'


def validate_rate(rate):
    return bounded(rate, 'fixed policy rate per period (bps)', 0, 10000)


def interest(reserves, rate):
    return bounded(bounded(reserves, 'reserve balance') * validate_rate(rate) // 10000,
                   'reserve remuneration')


def reserve_id(bank):
    return 'opening-reserve' if bank == 'bank' else f'reserve:{bank}'


def pay_reserves(cb, bank, rate, *, step):
    """One authorized payment per bank per period, no same-period compounding."""
    rate = validate_rate(rate)
    ident = cb._reserve(bank)
    ledger = cb.ledger
    if any(e.kind == KIND and e.step == step and e.reference == bank for e in ledger.events):
        raise ValueError('duplicate reserve remuneration')
    before = ledger.position(ident)['principal_minor']
    amount = interest(before, rate)
    if not amount:
        return None
    postings = (Posting(claim(ident, 'asset'), amount), Posting(claim(ident, 'liability'), -amount),
                Posting(equity(bank, cb.currency), -amount), Posting(equity(cb.issuer, cb.currency), amount))
    return ledger.transact(sequence=ledger.next_sequence, step=step, kind=KIND,
                           reference=bank, postings=postings)


def remunerate(state, rate):
    cb = state.deposit_bridge.central_bank()
    banks = sorted(state.deposit_bridge.network.banks) if state.deposit_bridge.network is not None else ['bank']
    rows = []
    for bank in banks:
        before = cb.ledger.position(cb._reserve(bank))['principal_minor']
        amount = interest(before, rate)
        event = pay_reserves(cb, bank, rate, step=state.step)
        if event is not None:
            state.bank.reserves += amount
        rows.append(dict(kind=KIND, bank=bank, rate_bps=rate, reserve_before=before, cents=amount,
                         status='settled' if amount else 'zero', sequence=event.sequence if event else None))
    return rows


def require(ok, message):
    if not ok:
        raise AssertionError(message)


def audit_cash_row(accounts, row):
    n = row['cents']; r = row['reserve_before']; rate = row['rate_bps']
    require(0 <= r <= accounts['bank'][0] and n == r*rate//10000,
            'reserve remuneration cash replay differs')
    require(row['status'] == ('settled' if n else 'zero'), 'reserve remuneration outcome differs')
    accounts['bank'][0] += n


def audit_bank_rows(replay, rows):
    from civitas.monetary_rule import effective_rate
    rate = effective_rate(replay.scenario,replay.opening_book.step,replay.opening_book.policy_history,audit=True)
    multi = hasattr(replay, 'reserve')
    banks = sorted(replay.reserve) if multi else ['bank']
    require([r['bank'] for r in rows] == (banks if rate is not None else []),
            'missing or unexpected reserve remuneration')
    for row in rows:
        bank = row['bank']; before = replay.reserve[bank] if multi else replay.data['reserves']
        n = before*rate//10000
        require(row['rate_bps'] == rate and row['reserve_before'] == before and row['cents'] == n,
                'reserve remuneration independent local balance differs')
        require(row['status'] == ('settled' if n else 'zero') and
                (type(row['sequence']) is int if n else row['sequence'] is None),
                'reserve remuneration journal identity differs')
        replay.data['reserves'] += n
        if multi:
            replay.reserve[bank] += n


def audit_postings(event, row, step):
    bank = row['bank']; n = row['cents']; ident = reserve_id(bank)
    expected = {claim(ident,'asset'): n, claim(ident,'liability'): -n,
                equity(bank,'CIV'): -n, equity('issuer','CIV'): n}
    require(n > 0 and event['kind'] == KIND and event['step'] == step and event['reference'] == bank
            and not event['opened'] and not event['closed'] and len(event['postings']) == 4
            and {p['account']:p['delta'] for p in event['postings']} == expected
            and tuple(tuple(x) for x in event['money_delta']) == (('CIV',n,0),), 'reserve remuneration postings differ')


def audit_policy_history(bridge, scenario, closing_step):
    """Rebuild each bank's reserve stock from journal, not current projections.

    At period boundaries every positive payment must have occurred exactly
    once; no transactions may follow remuneration except other banks' pay.
    """
    rate = scenario.central_bank_rate_bps
    if rate is None:
        require(not any(e.kind == KIND for e in bridge.ledger.events),
                'reserve remuneration forbidden without explicit rate')
        return
    banks = sorted(bridge.network.banks) if bridge.network is not None else ['bank']
    reserves = dict.fromkeys(banks,0)
    accounts = {claim(reserve_id(b),'asset'):b for b in banks}
    paid = set(); active_step = 0
    def at(t):
        return rate if scenario.central_bank_rule is None else bridge.policy_history[t]["decision"]["rate_bps"]
    def finish(t):
        if t<closing_step:
            require(all(b in paid or reserves[b]*at(t)//10000 == 0 for b in banks),
                    'missing positive reserve remuneration in checkpoint')
    for event in getattr(bridge,'shared_event_slice',bridge.event_slice)(0):
        step=event['step']
        require(step <= closing_step, 'future issuer history')
        if active_step < step:
            finish(active_step); paid.clear()
            if step-active_step>1:
                for t in (range(active_step+1,step) if scenario.central_bank_rule is not None else [active_step+1]):finish(t)
            active_step=step
        if event['kind'] == KIND:
            b=event['reference']
            require(rate is not None and b in reserves and b not in paid and step < closing_step,
                    'unauthorized or duplicate reserve remuneration')
            n=reserves[b]*at(step)//10000
            audit_postings(event,dict(bank=b,cents=n),step)
            paid.add(b)
        else:
            require(not paid,'ordinary event after reserve remuneration')
        for p in event['postings']:
            if p['account'] in accounts:
                reserves[accounts[p['account']]] += p['delta']
    if active_step < closing_step:
        finish(active_step); paid.clear()
        if closing_step-active_step>1:
            for t in (range(active_step+1,closing_step) if scenario.central_bank_rule is not None else [active_step+1]):finish(t)
