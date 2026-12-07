"""Single-bank settlement operations over the authoritative monetary ledger.

No separate simulator or independently mutable deposit balances. The existing
engine must bind its actual payments and LoanContract schedule to these
operations before the endogenous regime can be enabled in Scenario.
"""
from dataclasses import dataclass
from civitas.monetary_ledger import MonetaryLedger, Instrument, Posting, claim, equity, allowance, bounded
from civitas.numeric import I64_MAX


@dataclass(frozen=True)
class CreditPolicy:
    capital_bps: int
    reserve_bps: int
    borrower_limit_minor: int

    def __post_init__(self):
        bounded(self.capital_bps, "capital ratio", 0, 10000)
        bounded(self.reserve_bps, "reserve ratio", 0, 10000)
        bounded(self.borrower_limit_minor, "borrower limit", 1)


def asset(ident, component="principal"):
    return claim(ident, "asset", component)


def liability(ident, component="principal"):
    return claim(ident, "liability", component)


class SingleBankSettlement:
    def __init__(self, ledger, bank, currency, policy):
        if not isinstance(ledger, MonetaryLedger) or ledger.schema_version != 2:
            raise ValueError("settlement requires monetary ledger schema 2")
        if ledger.entity_kind(bank) != "bank" or not isinstance(policy, CreditPolicy):
            raise ValueError("commercial bank and explicit credit policy required")
        ledger.issuer(currency)
        self.ledger, self.bank, self.currency, self.policy = ledger, bank, currency, policy

    def _tx(self, step, kind, reference, pairs, opened=(), closed=()):
        # Skip exact zero accounting legs; never round fractional minor units.
        postings = tuple(Posting(k, v) for k, v in pairs if v)
        return self.ledger.transact(sequence=self.ledger.next_sequence, step=step,
            kind=kind, reference=reference, postings=postings, opened=opened, closed=closed)

    @classmethod
    def opening_book(cls, *, entities, bank, issuer, currency, precision, deposits, policy):
        """One explicitly balanced opening endowment, not a recurrent bailout.

        deposits: iterable of (stable deposit instrument ID, owner ID, minor units).
        Opening issuer reserves equal total funded deposits; zero initial bank
        equity. Subsequent paid capital subscriptions use existing deposits.
        This opening issuer counterpart is a synthetic endowment, not a claim
        about a real central bank or its statutory issuance authority.
        """
        ledger = MonetaryLedger(entities, {currency: precision}, {currency: issuer})
        obj = cls(ledger, bank, currency, policy)
        reserve_id = "opening-reserve"
        instruments = [Instrument(reserve_id, "reserve", currency, bank, issuer, 0, provenance="opening_endowment")]
        pairs, total = [], 0
        for ident, owner, value in deposits:
            bounded(value, "opening deposit")
            if ledger.entity_kind(owner) not in {"household", "firm", "treasury"}:
                raise ValueError("unsupported opening depositor")
            instruments.append(Instrument(ident, "deposit", currency, owner, bank, 0,
                                          provenance="opening_endowment"))
            pairs.extend([(asset(ident), value), (equity(owner,currency), -value),
                          (liability(ident), -value)])
            total += value
        bounded(total, "opening reserve")
        pairs.extend([(asset(reserve_id), total), (liability(reserve_id), -total),
                      (equity(issuer,currency), total)])
        obj._tx(0, "opening_endowment", "opening", pairs, instruments)
        return obj

    def _deposit(self, ident):
        p = self.ledger.position(ident)
        if (p["kind"] != "deposit" or p["currency"] != self.currency or p["debtor"] != self.bank
                or p["status"] != "open"):
            raise ValueError("not an open deposit at this bank")
        return p

    def _loan(self, ident):
        p = self.ledger.position(ident)
        if (p["kind"] != "loan" or p["currency"] != self.currency or p["creditor"] != self.bank
                or p["status"] != "open"):
            raise ValueError("not an open loan at this bank")
        return p

    def _borrower_deposit(self, loan, deposit):
        p = self._loan(loan)
        d = self._deposit(deposit)
        if p["debtor"] != d["creditor"]:
            raise ValueError("deposit does not belong to borrower")
        return p

    def open_deposit(self, ident, owner, *, step, reference):
        if self.ledger.entity_kind(owner) not in {"household", "firm", "treasury"}:
            raise ValueError("unsupported depositor")
        return self._tx(step, "open_deposit", reference, (), (
            Instrument(ident, "deposit", self.currency, owner, self.bank, step, provenance=reference),))

    def pay(self, source, destination, amount, *, step, reference):
        payer = self._deposit(source)["creditor"]
        recipient = self._deposit(destination)["creditor"]
        bounded(amount, "payment", 1)
        if source == destination:
            raise ValueError("self payment has no settlement")
        return self._tx(step, "deposit_payment", reference, [
            (asset(source), -amount), (liability(source), amount),
            (asset(destination), amount), (liability(destination), -amount),
            (equity(payer, self.currency), amount),
            (equity(recipient, self.currency), -amount)])

    def subscribe_capital(self, deposit, amount, *, step, reference):
        p = self._deposit(deposit)
        if self.ledger.entity_kind(p["creditor"]) != "household":
            raise ValueError("initial paid capital requires a household subscriber")
        bounded(amount, "paid capital", 1)
        # Ownership allocation is a separate residual-equity registry in the
        # actual engine, not a redeemable monetary claim in this journal.
        return self._tx(step, "paid_capital", reference, [
            (asset(deposit), -amount), (equity(p["creditor"], self.currency), amount),
            (liability(deposit), amount), (equity(self.bank, self.currency), -amount)])

    def credit_headroom(self, borrower):
        if self.ledger.entity_kind(borrower) not in {"firm", "household"}:
            return 0
        p = self.ledger.positions()
        loans = [x for x in p if x["kind"]=="loan" and x["creditor"]==self.bank and x["currency"]==self.currency]
        total = sum(x["principal_minor"] for x in loans)
        own = sum(x["principal_minor"] for x in loans if x["debtor"]==borrower)
        reserves = sum(x["principal_minor"] for x in p if x["kind"]=="reserve"
                       and x["creditor"]==self.bank and x["currency"]==self.currency)
        deposits = sum(x["principal_minor"] for x in p if x["kind"]=="deposit"
                       and x["debtor"]==self.bank and x["currency"]==self.currency)
        net_equity = self.ledger.sector_book(self.bank,self.currency)["equity_minor"]
        if net_equity <= 0:
            return 0
        capital = net_equity*10000//self.policy.capital_bps-total if self.policy.capital_bps else I64_MAX
        liquidity = reserves*10000//self.policy.reserve_bps-deposits if self.policy.reserve_bps else I64_MAX
        return max(0,min(capital,liquidity,self.policy.borrower_limit_minor-own,I64_MAX))

    def originate(self, loan, deposit, amount, *, rate_bps, maturity_step, step, reference):
        p = self._deposit(deposit)
        bounded(amount, "principal", 1)
        if amount > self.credit_headroom(p["creditor"]):
            raise ValueError("loan exceeds explicit capital, reserve or borrower bound")
        inst = Instrument(loan,"loan",self.currency,self.bank,p["creditor"],step,maturity_step,
                          rate_bps,provenance=reference)
        return self._tx(step, "loan_origination", reference, [
            (asset(loan),amount),(liability(loan),-amount),
            (asset(deposit),amount),(liability(deposit),-amount)],(inst,))

    def accrue_interest(self, loan, cents, *, step, reference):
        p = self._loan(loan)
        bounded(cents, "accrued interest", 1)
        if step <= p["opened_step"]:
            raise ValueError("interest cannot accrue before first subsequent period")
        # Scheduling and exact fractional carry belong to existing LoanContract.
        return self._tx(step, "interest_accrual", reference, [
            (asset(loan,"interest"),cents),(equity(self.bank,self.currency),-cents),
            (liability(loan,"interest"),-cents),(equity(p["debtor"],self.currency),cents)])

    def pay_interest(self, loan, deposit, cents, *, step, reference):
        p = self._borrower_deposit(loan, deposit)
        bounded(cents, "interest payment", 1, p["interest_minor"])
        return self._tx(step, "interest_payment", reference, [
            (asset(deposit),-cents),(liability(deposit),cents),
            (asset(loan,"interest"),-cents),(liability(loan,"interest"),cents)])

    def provision(self, loan, target, *, step, reference):
        p = self._loan(loan)
        bounded(target, "loss allowance", 0, p["principal_minor"])
        delta = target - p["allowance_minor"]
        if not delta:
            raise ValueError("provision target has not changed")
        return self._tx(step, "loan_provision", reference, [
            (allowance(loan),-delta),(equity(self.bank,self.currency),delta)])

    def repay(self, loan, deposit, amount, *, step, reference):
        p = self._borrower_deposit(loan,deposit)
        bounded(amount, "principal repayment", 1, p["principal_minor"])
        if p["interest_minor"]:
            raise ValueError("accrued interest ranks before principal")
        remaining = p["principal_minor"]-amount
        release = max(0,p["allowance_minor"]-remaining)
        return self._tx(step, "principal_repayment", reference, [
            (asset(deposit),-amount),(liability(deposit),amount),
            (asset(loan),-amount),(liability(loan),amount),
            (allowance(loan),release),(equity(self.bank,self.currency),-release)],
            closed=(loan,) if remaining==0 else ())

    def write_off(self, loan, principal, interest, *, step, reference):
        p = self._loan(loan)
        bounded(principal, "principal writeoff", 0, p["principal_minor"])
        bounded(interest, "interest writeoff", 0, p["interest_minor"])
        if not principal and not interest:
            raise ValueError("zero writeoff")
        used = min(principal,p["allowance_minor"])
        closed = principal==p["principal_minor"] and interest==p["interest_minor"]
        if principal==p["principal_minor"] and not closed:
            raise ValueError("cannot extinguish principal with interest remaining")
        return self._tx(step, "loan_writeoff", reference, [
            (asset(loan),-principal),(liability(loan),principal),
            (allowance(loan),used),(equity(self.bank,self.currency),principal-used),
            (equity(p["debtor"],self.currency),-principal),
            (asset(loan,"interest"),-interest),(liability(loan,"interest"),interest),
            (equity(self.bank,self.currency),interest),(equity(p["debtor"],self.currency),-interest)],
            closed=(loan,) if closed else ())
