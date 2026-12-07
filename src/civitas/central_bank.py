"""Currency-specific central-bank operations on the authoritative M2 ledger.

M3.1 foundation: currency is an issuer liability, not a second deposit or
an unbacked stock added to a commercial bank. The opening endowment may
leave the issuer with negative equity; no fictitious asset is recognized.
All operations below are atomic paired postings on the same ledger.
"""
from civitas.monetary_ledger import Instrument, Posting, bounded, claim, equity


class CentralBank:
    def __init__(self, ledger, currency):
        self.ledger = ledger
        self.currency = currency
        self.issuer = ledger.issuer(currency)

    def _position(self, ident, kind):
        row = self.ledger.position(ident)
        if row['kind'] != kind or row['currency'] != self.currency or row['status'] != 'open':
            raise ValueError('ineligible central-bank settlement account')
        return row

    def _reserve(self, bank):
        rows = [r for r in self.ledger.positions() if r['kind'] == 'reserve'
                and r['currency'] == self.currency and r['creditor'] == bank
                and r['debtor'] == self.issuer and r['status'] == 'open']
        if len(rows) != 1:
            raise ValueError('exactly one issuer reserve account required')
        return rows[0]['id']

    def _tx(self, step, kind, reference, changes=(), opened=()):
        postings = tuple(Posting(claim(ident, side), sign * amount)
                         for ident, amount in changes
                         for side, sign in (('asset', 1), ('liability', -1)))
        return self.ledger.transact(sequence=self.ledger.next_sequence, step=step,
                                    kind=kind, reference=reference, postings=postings, opened=opened)

    def open_treasury(self, ident, owner, *, step=0):
        """Explicit genesis only; never silently convert a legacy checkpoint."""
        if step != 0 or self.ledger.entity_kind(owner) != 'treasury':
            raise ValueError('treasury opening requires explicit genesis')
        if any(r['kind'] == 'treasury_deposit' and r['currency'] == self.currency
               and r['creditor'] == owner for r in self.ledger.positions()):
            raise ValueError('treasury account already registered')
        return self._tx(step, 'treasury_account_open', 'central_bank_genesis', opened=(
            Instrument(ident, 'treasury_deposit', self.currency, owner, self.issuer, step,
                       provenance='central_bank_genesis'),))

    def exchange_notes(self, deposit, notes, amount, *, issue, step, reference):
        """Withdraw/redeposit notes through the holder's own commercial bank.

        Issue: bank deposit and reserve decrease; physical currency increases.
        Redemption: exact inverse. Base and broad money remain unchanged.
        Note holdings are a separate claim, not duplicated in the deposit.
        """
        bounded(amount, 'currency exchange', 1)
        if type(issue) is not bool:
            raise ValueError('explicit issue/redemption direction required')
        d = self._position(deposit, 'deposit')
        holder = d['creditor']
        if self.ledger.entity_kind(holder) not in ('household', 'firm'):
            raise ValueError('notes require a nonbank money holder')
        reserve = self._reserve(d['debtor'])
        existing = [r for r in self.ledger.positions() if r['kind'] == 'currency'
                    and r['currency'] == self.currency and r['creditor'] == holder]
        if existing:
            if len(existing) != 1 or existing[0]['id'] != notes:
                raise ValueError('ambiguous currency wallet')
            n = self._position(notes, 'currency')
            if n['debtor'] != self.issuer:
                raise ValueError('incorrect currency issuer')
            opened = ()
        elif issue:
            opened = (Instrument(notes, 'currency', self.currency, holder, self.issuer, step,
                                 provenance=reference),)
        else:
            raise ValueError('cannot redeem an unopened currency wallet')
        change = amount if issue else -amount
        return self._tx(step, 'currency_issue' if issue else 'currency_redemption', reference,
                        ((deposit, -change), (reserve, -change), (notes, change)), opened)

    def treasury_sweep(self, deposit, treasury, amount, *, to_issuer, step, reference):
        """Move existing treasury money between its own deposit and issuer account.

        The reserve leg is exact; treasury balances are excluded from base and
        broad aggregates. No fiscal spending, new credit or hidden bailout.
        """
        bounded(amount, 'treasury sweep', 1)
        if type(to_issuer) is not bool:
            raise ValueError('explicit sweep direction required')
        d = self._position(deposit, 'deposit')
        t = self._position(treasury, 'treasury_deposit')
        if d['creditor'] != t['creditor'] or t['debtor'] != self.issuer:
            raise ValueError('treasury sweep requires the same treasury owner and issuer')
        reserve = self._reserve(d['debtor'])
        change = amount if to_issuer else -amount
        return self._tx(step, 'treasury_sweep_in' if to_issuer else 'treasury_sweep_out', reference,
                        ((deposit, -change), (reserve, -change), (treasury, change)))

    def statement(self):
        """Reconcile issuer book and money independently from instrument positions."""
        rows = [r for r in self.ledger.positions() if r['currency'] == self.currency]
        liabilities = {k: sum(r['principal_minor'] for r in rows
                              if r['kind'] == k and r['debtor'] == self.issuer)
                       for k in ('reserve', 'currency', 'treasury_deposit')}
        book = self.ledger.sector_book(self.issuer, self.currency)
        base = liabilities['reserve'] + liabilities['currency']
        if base != self.ledger.money()[self.currency]['base_minor']:
            raise ValueError('issuer monetary base differs from liability registry')
        if sum(liabilities.values()) != book['liabilities_minor']:
            raise ValueError('unclassified issuer liability')
        return {**book, 'currency': self.currency, 'issuer': self.issuer,
                'reserve_liabilities_minor': liabilities['reserve'],
                'currency_liabilities_minor': liabilities['currency'],
                'treasury_deposits_minor': liabilities['treasury_deposit'],
                'base_minor': base}
