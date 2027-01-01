"""Versioned exact double-entry monetary settlement substrate (M2.1).

Debit-positive signed balances, paired claims, per-owner/per-currency balance,
and explicit issuer-defined monetary boundaries. No implicit money injection.
This module is not yet a replacement for the legacy Simulation cash engine.
"""
from __future__ import annotations

from bisect import bisect_left, insort
from functools import lru_cache
from itertools import islice
from dataclasses import dataclass, fields
import json
import re
from copy import deepcopy
from collections import defaultdict
from civitas.numeric import I64_MAX

SCHEMA_VERSION = 2
KINDS = {"household", "firm", "bank", "treasury", "central_bank", "external"}
INSTRUMENT_KINDS = {"currency", "reserve", "deposit", "treasury_deposit", "loan", "bond"}
INTEREST_KINDS = {"loan", "bond"}
TOKEN = re.compile(r"[A-Za-z0-9_.:-]{1,128}\Z")
CODE = re.compile(r"[A-Z][A-Z0-9]{0,11}\Z")


def token(value):
    if type(value) is not str or TOKEN.fullmatch(value) is None:
        raise ValueError("invalid stable identifier")
    return value


def bounded(value, label, lo=0, hi=I64_MAX):
    if type(value) is not int or not lo <= value <= hi:
        raise ValueError("invalid integer " + label)
    return value


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


@lru_cache(maxsize=1 << 16)  # one string object per account keeps long journals small
def equity(owner, currency):
    return f"e|{owner}|{currency}|equity"


def nonfinancial_asset(owner, currency):
    return f"e|{owner}|{currency}|nonfinancial"


@lru_cache(maxsize=1 << 16)
def claim(instrument, side, component="principal"):
    if side not in ("asset", "liability") or component not in ("principal", "interest"):
        raise ValueError("invalid claim account")
    return f"i|{instrument}|{component}|{side}"


@lru_cache(maxsize=1 << 16)
def allowance(instrument):
    return f"i|{instrument}|allowance|contra_asset"


@dataclass(frozen=True)
class Instrument:
    id: str
    kind: str
    currency: str
    creditor: str
    debtor: str
    opened_step: int
    maturity_step: int | None = None
    rate_bps: int = 0
    priority: int = 0
    provenance: str = "scenario"


_INSTRUMENT_FIELDS = tuple(f.name for f in fields(Instrument))


@dataclass(frozen=True)
class Account:
    owner: str
    currency: str
    role: str
    instrument: str | None = None
    component: str | None = None


@dataclass(frozen=True, slots=True)
class Posting:
    account: str
    delta: int  # positive debit, negative credit, in currency minor units


@dataclass(frozen=True, slots=True)
class JournalEvent:
    sequence: int
    step: int
    kind: str
    reference: str
    postings: tuple[Posting, ...]
    opened: tuple[Instrument, ...]
    closed: tuple[str, ...]
    money_delta: tuple[tuple[str, int, int], ...]  # currency, base, broad


_FROZEN = (Instrument, Account, Posting, JournalEvent)
_SCALARS = (str, int, bool, type(None))
_FIELD_NAMES = {}


def _immutable(value):
    kind = type(value)
    if kind in _SCALARS or kind in _FROZEN:
        return True
    return kind is tuple and all(_immutable(item) for item in value)


def event_record(event):
    """Specialised ``asdict`` for a JournalEvent (equality with asdict is tested)."""
    return {"sequence": event.sequence, "step": event.step, "kind": event.kind, "reference": event.reference,
            "postings": tuple({"account": p.account, "delta": p.delta} for p in event.postings),
            "opened": tuple({name: getattr(i, name) for name in _INSTRUMENT_FIELDS} for i in event.opened),
            "closed": tuple(event.closed),
            "money_delta": tuple(tuple(m) for m in event.money_delta)}


class _LazyRecords:
    """Journal records built one at a time: slower to scan, but never a second copy in memory."""

    def __init__(self, events):
        self.events = events

    def __len__(self):
        return len(self.events)

    def __iter__(self):
        return map(event_record, self.events)

    def __getitem__(self, k):
        return [event_record(e) for e in self.events[k]] if isinstance(k, slice) else event_record(self.events[k])


def record(obj):
    """``dataclasses.asdict`` for ledger records without its deepcopy of scalars.

    Same keys, order, container types and values as ``asdict`` for dataclasses
    whose leaves are str/int/bool/None (tested against asdict on real journals).
    """
    kind = type(obj)
    names = _FIELD_NAMES.get(kind)
    if names is None and hasattr(kind, "__dataclass_fields__"):
        names = _FIELD_NAMES[kind] = tuple(f.name for f in fields(kind))
    if names is not None:
        return {name: record(getattr(obj, name)) for name in names}
    if kind is tuple or kind is list:
        return kind(record(item) for item in obj)
    if kind is dict:
        return {record(k): record(v) for k, v in obj.items()}
    if kind in _SCALARS:
        return obj
    return deepcopy(obj)


class MonetaryLedger:
    def __deepcopy__(self, memo):
        """Copy containers; share immutable frozen records (journal events,
        instruments, accounts) instead of recursively duplicating them. Any
        attribute holding a mutable value falls back to ordinary deepcopy."""
        new = object.__new__(type(self))
        memo[id(self)] = new
        for name, value in self.__dict__.items():
            if name.startswith("_derived"):
                continue  # recomputed on demand; never part of ledger state
            kind = type(value)
            if kind is dict and all(type(k) in _SCALARS for k in value) and all(_immutable(v) for v in value.values()):
                new.__dict__[name] = dict(value)
            elif kind is list and all(_immutable(v) for v in value):
                new.__dict__[name] = list(value)
            elif kind is set and all(type(v) in _SCALARS for v in value):
                new.__dict__[name] = set(value)
            else:
                new.__dict__[name] = deepcopy(value, memo)
        return new

    def __init__(self, entities: dict[str, str], currencies: dict[str, int], issuers: dict[str, str],
                 *, schema_version=SCHEMA_VERSION):
        if type(schema_version) is not int or schema_version not in (1, 2, 3):
            raise ValueError("unsupported monetary ledger version")
        self.schema_version = schema_version
        if type(entities) is not dict or not entities or type(currencies) is not dict or not currencies:
            raise ValueError("entity and currency registries required")
        if type(issuers) is not dict or set(issuers) != set(currencies):
            raise ValueError("one explicit issuer per currency required")
        for owner, kind in entities.items():
            token(owner)
            if type(kind) is not str or kind not in KINDS:
                raise ValueError("invalid entity kind")
        for code, decimals in currencies.items():
            if type(code) is not str or CODE.fullmatch(code) is None:
                raise ValueError("invalid currency code")
            bounded(decimals, "minor-unit precision", 0, 9)
            if type(issuers[code]) is not str or entities.get(issuers[code]) != "central_bank":
                raise ValueError("currency issuer must be a registered central bank")
        self._entities = dict(entities)
        self._genesis_entities = dict(entities)
        self._currencies = dict(currencies)
        self._issuers = dict(issuers)
        self._accounts = {}
        for owner in sorted(entities):
            for code in sorted(currencies):
                self._accounts[equity(owner, code)] = Account(owner, code, "equity")
                self._accounts[nonfinancial_asset(owner, code)] = Account(owner, code, "asset")
        self._balances = dict.fromkeys(self._accounts, 0)
        self._instruments = {}
        self._closed = set()
        self._events = []
        self._money = {c: (0, 0) for c in currencies}

    @property
    def next_sequence(self):
        return len(self._events)

    @property
    def accounts(self):
        return dict(self._accounts)

    @property
    def events(self):
        return tuple(self._events)

    def shared_records(self, start=0):
        """``event_record`` of each event from ``start``, cached and shared.

        For read-only audit replays only: the dicts are reused across calls and
        must never be modified. Extended incrementally (the journal is append-only).
        """
        if self.__dict__.get("_lean_records"):
            return _LazyRecords(self._events[start:])
        cached = self.__dict__.get("_derived_records")
        if cached is None or len(cached) > len(self._events):
            cached = []
        cached.extend(event_record(e) for e in self._events[len(cached):])
        self._derived_records = cached
        return cached[start:]

    def last_event_step(self):
        """Step of the latest journal event, or None (no copy of the journal)."""
        return self._events[-1].step if self._events else None

    def has_reference(self, reference):
        """Whether any journal event carries ``reference``.

        Same answer as scanning ``events``; the index is extended incrementally
        because the journal is append-only.
        """
        count, refs = self.__dict__.get("_derived_references", (0, set()))
        if count > len(self._events):
            count, refs = 0, set()
        for event in self._events[count:]:
            refs.add(event.reference)
        self._derived_references = (len(self._events), refs)
        return reference in refs

    def balance(self, account):
        return self._balances[account]

    def money(self):
        return {code: {"base_minor": v[0], "broad_minor": v[1]} for code, v in sorted(self._money.items())}

    def entity_kind(self, owner):
        return self._entities[owner]

    def issuer(self, currency):
        return self._issuers[currency]

    def events_of(self, kind):
        """All journal events of one kind, in order. The index grows with the append-only journal."""
        count, index = self.__dict__.get("_derived_by_kind", (0, {}))
        if count > len(self._events):
            count, index = 0, {}
        for event in self._events[count:]:
            index.setdefault(event.kind, []).append(event)
        self._derived_by_kind = (len(self._events), index)
        return tuple(index.get(kind, ()))

    def _identities(self):
        """Sorted instrument ids: all of them under None, and by kind. Instruments are never removed."""
        count, index = self.__dict__.get("_derived_ids", (0, None))
        if index is None or count > len(self._instruments):
            count, index = 0, {None: []}
        if not count:
            for ident, inst in self._instruments.items():
                index[None].append(ident)
                index.setdefault(inst.kind, []).append(ident)
            for ids in index.values():
                ids.sort()
        else:
            for ident, inst in islice(self._instruments.items(), count, None):
                insort(index[None], ident)
                insort(index.setdefault(inst.kind, []), ident)
        self._derived_ids = (len(self._instruments), index)
        return index

    def select(self, *, kind=None, prefix="", status=None):
        """``positions()`` restricted to a kind, an id prefix or a status, without building the rest."""
        ids = self._identities().get(kind, ())
        i, out = bisect_left(ids, prefix), []
        while i < len(ids) and ids[i].startswith(prefix):
            if status is None or (ids[i] in self._closed) == (status == "closed"):
                out.append(self.position(ids[i]))
            i += 1
        return tuple(out)

    def principal_totals(self, kind, currency):
        """Summed asset principal per (creditor, debtor) for one instrument kind.

        Same instruments and values that ``positions()`` would sum. Balances change
        only inside ``transact``, which always appends one event, so the cache is
        keyed exactly on (event count, instrument count).
        """
        key = (len(self._events), len(self._instruments))
        cache = self.__dict__.get("_derived_cache")
        if cache is None or cache[0] != key:
            cache = self._derived_cache = (key, {})
        totals = cache[1].get((kind, currency))
        if totals is None:
            totals = {}
            instruments, closed, balances = self._instruments, self._closed, self._balances
            for ident in self._identities().get(kind, ()):
                inst = instruments[ident]
                if inst.currency == currency:
                    pair = (inst.creditor, inst.debtor)
                    totals[pair] = totals.get(pair, 0) + (0 if ident in closed else balances[claim(ident, "asset")])
            cache[1][(kind, currency)] = totals
        return totals

    def principal_by(self, kind, currency, side):
        """Summed principal per creditor (side="creditor") or debtor (side="debtor")."""
        if side not in ("creditor", "debtor"):
            raise ValueError("side must be creditor or debtor")
        self.principal_totals(kind, currency)  # refreshes the cache key
        store = self._derived_cache[1]
        out = store.get((kind, currency, side))
        if out is None:
            out = {}
            index = 0 if side == "creditor" else 1
            for pair, value in self.principal_totals(kind, currency).items():
                out[pair[index]] = out.get(pair[index], 0) + value
            store[(kind, currency, side)] = out
        return out

    def positions(self):
        # Cached on (event count, instrument count): positions change only in
        # transact. Callers receive fresh dict copies, never the cached rows.
        self.principal_totals("deposit", next(iter(self._currencies)))
        store = self._derived_cache[1]
        rows = store.get("positions")
        if rows is None:
            # Between two calls only instruments touched by a transaction can have changed.
            known, dirty = self.__dict__.get("_derived_rows"), self.__dict__.get("_derived_dirty")
            if known is None or dirty is None:
                known, dirty = {}, self._instruments
            for ident in dirty:
                known[ident] = self.position(ident)
            self._derived_rows, self._derived_dirty = known, set()
            rows = store["positions"] = tuple(known[ident] for ident in self._identities()[None])
        return tuple(map(dict.copy, rows))

    def sector_book(self, owner, currency):
        if owner not in self._entities or currency not in self._currencies:
            raise ValueError("unknown institution or currency")
        # Balances and accounts change only inside transact (one event each), so
        # the per-owner book is cached on (event count, account count).
        key = (len(self._events), len(self._accounts))
        cache = self.__dict__.get("_derived_cache")
        if cache is None or cache[0][0] != key[0] or cache[0][1] != len(self._instruments):
            self.principal_totals("deposit", currency)
            cache = self._derived_cache
        books = cache[1].setdefault(("sector_books", len(self._accounts)), {})
        if (owner, currency) not in books:
            books[(owner, currency)] = self._sector_book(owner, currency)
        return dict(books[(owner, currency)])

    def _sector_book(self, owner, currency):
        assets, liabilities, residual = 0, 0, 0
        count, owned = self.__dict__.get("_derived_owned", (0, {}))
        if count > len(self._accounts):
            count, owned = 0, {}
        for ident, account in islice(self._accounts.items(), count, None):
            owned.setdefault((account.owner, account.currency), []).append((ident, account))
        self._derived_owned = (len(self._accounts), owned)
        for ident, account in owned.get((owner, currency), ()):
            value = self._balances[ident]
            if account.role in ("asset", "contra_asset"):
                assets += value
            elif account.role == "liability":
                liabilities -= value
            else:
                residual -= value
        if assets != liabilities + residual:
            raise ValueError("institutional book mismatch")
        return {"assets_minor": assets, "liabilities_minor": liabilities, "equity_minor": residual}

    def principal(self, ident):
        """``position(ident)["principal_minor"]`` without building the row."""
        return self._balances[claim(ident, "asset")]

    def position(self, ident):
        inst = self._instruments[ident]
        # Instrument fields are immutable scalars, so reading them directly equals
        # asdict(inst) (same keys, order and values) without its recursive deepcopy,
        # which dominated integrated-mode runtime. Equality is tested.
        terms = self.__dict__.setdefault("_derived_terms", {})
        known = terms.get(ident)
        if known is None or known[0] is not inst:
            known = terms[ident] = (
                inst, {name: getattr(inst, name) for name in _INSTRUMENT_FIELDS}, claim(ident, "asset"),
                claim(ident, "asset", "interest") if inst.kind in INTEREST_KINDS else None,
                allowance(ident) if self.schema_version >= 2 and inst.kind == "loan" else None)
        _, row, principal, interest, reserve = known
        row, balances = row.copy(), self._balances
        row["status"] = "closed" if ident in self._closed else "open"
        row["principal_minor"] = balances[principal]
        row["interest_minor"] = balances[interest] if interest is not None else 0
        if reserve is not None:
            row["allowance_minor"] = -balances[reserve]
        return row

    def _validate_instrument(self, inst, step, entities=None):
        entities = self._entities if entities is None else entities
        if type(inst) is not Instrument:
            raise ValueError("instrument record required")
        for value in (inst.id, inst.creditor, inst.debtor, inst.provenance):
            token(value)
        if type(inst.kind) is not str or inst.kind not in INSTRUMENT_KINDS:
            raise ValueError("unknown instrument kind")
        if type(inst.currency) is not str or inst.currency not in self._currencies:
            raise ValueError("unknown instrument currency")
        if inst.creditor == inst.debtor or inst.creditor not in entities or inst.debtor not in entities:
            raise ValueError("invalid claim counterparties")
        if bounded(inst.opened_step, "instrument opening step") != step:
            raise ValueError("instrument must be registered at its opening step")
        bounded(inst.rate_bps, "interest rate", 0, 10000)
        bounded(inst.priority, "priority")
        if inst.maturity_step is not None:
            bounded(inst.maturity_step, "maturity", step+1)
        if inst.kind in INTEREST_KINDS and inst.maturity_step is None:
            raise ValueError("dated loan or bond requires maturity")
        creditor = entities[inst.creditor]
        debtor = entities[inst.debtor]
        issuer = self._issuers[inst.currency]
        if inst.kind == "currency" and (inst.debtor != issuer or creditor == "central_bank"):
            raise ValueError("currency must be held outside its issuer")
        if inst.kind == "reserve" and (inst.debtor != issuer or creditor != "bank"):
            raise ValueError("reserves are issuer liabilities to commercial banks")
        if inst.kind == "deposit" and debtor != "bank":
            raise ValueError("commercial deposit must be a bank liability")
        if inst.kind == "treasury_deposit" and (creditor != "treasury" or inst.debtor != issuer):
            raise ValueError("invalid treasury account")
        if inst.kind not in INTEREST_KINDS and inst.rate_bps:
            raise ValueError("interest-bearing monetary accounts require a later regime contract")
        if inst.kind in {"currency", "reserve", "treasury_deposit"} and inst.maturity_step is not None:
            raise ValueError("monetary account is not a dated debt instrument")

    def _claim_accounts(self, inst):
        result = {}
        components = ("principal", "interest") if inst.kind in INTEREST_KINDS else ("principal",)
        for component in components:
            for role, owner in (("asset", inst.creditor), ("liability", inst.debtor)):
                result[claim(inst.id, role, component)] = Account(owner, inst.currency, role, inst.id, component)
        if self.schema_version >= 2 and inst.kind == "loan":
            result[allowance(inst.id)] = Account(inst.creditor, inst.currency, "contra_asset", inst.id, "allowance")
        return result

    def _weights(self, account, inst):
        if account.role != "asset" or account.component != "principal" or inst is None:
            return 0, 0
        base = int(inst.kind in {"currency", "reserve"})
        broad = int(inst.kind in {"currency", "deposit"} and self._entities[inst.creditor] in {"household", "firm"})
        return base, broad

    @staticmethod
    def _check_balance(account, value):
        if type(value) is not int or not -I64_MAX <= value <= I64_MAX:
            raise ValueError("invalid integer account balance")
        if account.role == "asset" and value < 0 or account.role in ("liability", "contra_asset") and value > 0:
            raise ValueError("account normal balance violated")

    def transact(self, *, sequence, step, kind, reference, postings=(), opened=(), closed=()):
        """Preflight every affected balance/claim before mutating any state.

        Sequence is a compare-and-swap-style caller expectation, not a network
        retry mechanism. A transaction cannot cross-balance different owners
        or currencies. Registration and closure are journaled atomically.
        """
        if bounded(sequence, "sequence") != self.next_sequence:
            raise ValueError("stale or duplicate journal sequence")
        bounded(step, "step")
        if self._events and step < self._events[-1].step:
            raise ValueError("journal time cannot move backwards")
        token(kind)
        token(reference)
        postings, opened, closed = tuple(postings), tuple(opened), tuple(closed)
        if not (postings or opened or closed):
            raise ValueError("empty transaction")
        additions, new_instruments = {}, {}
        enrolled = None
        entities = self._entities
        if kind == "firm_entity_registration":
            # The legal identity and zero-balance deposit are one journal event.
            # No claim, transfer, cash creation, or slot reuse is implied.
            if self.schema_version != 3 or step == 0 or postings or closed or len(opened) != 1:
                raise ValueError("invalid legal firm enrollment event")
            match = re.fullmatch(r"f:(0|[1-9][0-9]*)", reference)
            if match is None or reference in entities:
                raise ValueError("firm identity is invalid or already registered")
            legal_id = bounded(int(match[1]), "legal firm ID")
            existing = [int(x[2:]) for x in entities if re.fullmatch(r"f:(0|[1-9][0-9]*)", x)]
            if legal_id != max(existing, default=-1)+1:
                raise ValueError("legal firm IDs must be monotonically allocated")
            inst = opened[0]
            if (type(inst) is not Instrument or inst.id != f"firm:{legal_id}" or inst.kind != "deposit"
                    or inst.creditor != reference or inst.provenance != reference
                    or inst.maturity_step is not None or inst.priority != 0):
                raise ValueError("enrollment requires the new firm's own zero deposit")
            enrolled = reference
            entities = {**self._entities, enrolled: "firm"}
            for code in sorted(self._currencies):
                additions[equity(enrolled, code)] = Account(enrolled, code, "equity")
                additions[nonfinancial_asset(enrolled, code)] = Account(enrolled, code, "asset")
        for inst in opened:
            self._validate_instrument(inst, step, entities)
            if inst.id in self._instruments or inst.id in new_instruments:
                raise ValueError("instrument identity already used")
            new_instruments[inst.id] = inst
            additions.update(self._claim_accounts(inst))
        for ident in closed:
            token(ident)
        if len(set(closed)) != len(closed) or any(
                i not in self._instruments or i in self._closed for i in closed):
            raise ValueError("unknown, duplicate or already closed instrument")
        def inst_for(ident):
            return new_instruments.get(ident) or self._instruments.get(ident)
        changes = defaultdict(int)
        owner_currency = defaultdict(int)
        affected = set(new_instruments) | set(closed)
        money_delta = defaultdict(lambda: [0, 0])
        accounts, balances, closed_before = self._accounts, self._balances, self._closed
        for p in postings:
            if type(p) is not Posting or type(p.account) is not str:
                raise ValueError("invalid posting")
            ident, delta = p.account, p.delta
            if type(delta) is not int or not -I64_MAX <= delta <= I64_MAX:
                raise ValueError("invalid integer posting")
            if not delta:
                raise ValueError("zero posting")
            a = additions.get(ident) or accounts.get(ident)
            if a is None:
                raise ValueError("unknown posting account")
            instrument = a.instrument
            changes[ident] += delta
            owner_currency[a.owner, a.currency] += delta
            if instrument is not None:
                if instrument in closed_before:
                    raise ValueError("closed instrument cannot receive postings")
                affected.add(instrument)
                if a.role == "asset" and a.component == "principal":
                    w = self._weights(a, inst_for(instrument))
                    money_delta[a.currency][0] += w[0]*delta
                    money_delta[a.currency][1] += w[1]*delta
        if any(owner_currency.values()):
            raise ValueError("unbalanced journal by institution and currency")
        next_balances = {}
        for ident, delta in changes.items():
            value = balances.get(ident, 0) + delta
            self._check_balance(additions.get(ident) or accounts[ident], value)
            next_balances[ident] = value
        def resulting(ident):
            value = next_balances.get(ident)
            return balances.get(ident, 0) if value is None else value
        for ident in affected:
            inst = inst_for(ident)
            for component in ("principal", "interest") if inst.kind in INTEREST_KINDS else ("principal",):
                asset = resulting(claim(ident, "asset", component))
                liability = resulting(claim(ident, "liability", component))
                if asset != -liability:
                    raise ValueError("unmatched instrument claim: " + ident)
                if ident in closed and asset:
                    raise ValueError("cannot close nonzero instrument: " + ident)
            if inst.kind == "loan" and self.schema_version >= 2:
                if not 0 <= -resulting(allowance(ident)) <= resulting(claim(ident, "asset")):
                    raise ValueError("loan allowance exceeds gross principal")
        new_money = dict(self._money)
        for code, (base, broad) in money_delta.items():
            old = self._money[code]
            new_money[code] = (bounded(old[0]+base, "base money"), bounded(old[1]+broad, "broad money"))
        event = JournalEvent(sequence, step, kind, reference, postings, opened, closed,
                             tuple((c, v[0], v[1]) for c, v in sorted(money_delta.items()) if any(v)))
        # Every check above precedes the authoritative writes.
        if enrolled is not None:self._entities[enrolled] = "firm"
        self._accounts.update(additions)
        self._balances.update(dict.fromkeys(additions, 0))
        self._balances.update(next_balances)
        self._instruments.update(new_instruments)
        self._closed.update(closed)
        self._money = new_money
        self._events.append(event)
        if "_derived_dirty" in self.__dict__:
            self._derived_dirty.update(affected)
        return event

    def enroll_firm(self, legal_id, bank, currency, *, step):
        """Version-3 atomic legal-entity enrollment with an empty bank account."""
        bounded(legal_id, "legal firm ID")
        owner = f"f:{legal_id}"
        return self.transact(sequence=self.next_sequence, step=step,
            kind="firm_entity_registration", reference=owner,
            opened=(Instrument(f"firm:{legal_id}", "deposit", currency, owner, bank,
                               step, provenance=owner),))

    def audit(self):
        totals = defaultdict(int)
        money = {code: [0, 0] for code in self._currencies}
        for ident, account in self._accounts.items():
            value = self._balances[ident]
            self._check_balance(account, value)
            totals[account.owner, account.currency] += value
            w = self._weights(account, self._instruments.get(account.instrument))
            money[account.currency][0] += w[0]*value
            money[account.currency][1] += w[1]*value
        if any(totals.values()):
            raise ValueError("institution/currency balance sheet mismatch")
        if {c: tuple(v) for c, v in money.items()} != self._money:
            raise ValueError("monetary stock bridge mismatch")
        for ident, inst in self._instruments.items():
            for component in ("principal", "interest") if inst.kind in INTEREST_KINDS else ("principal",):
                a, b = self.balance(claim(ident, "asset", component)), self.balance(claim(ident, "liability", component))
                if a != -b or ident in self._closed and a:
                    raise ValueError("instrument reconciliation failure")
            if self.schema_version >= 2 and inst.kind == "loan":
                if not 0 <= -self.balance(allowance(ident)) <= self.balance(claim(ident, "asset")):
                    raise ValueError("loan allowance reconciliation failure")
        return {"institutions": len(self._entities), "instruments": len(self._instruments),
                "journal_events": len(self._events), "money": self.money()}

    def to_dict(self):
        return json.loads(canonical({"schema_version": self.schema_version, "entities": self._entities,
            "currencies": self._currencies, "issuers": self._issuers,
            "events": [event_record(e) for e in self._events], "balances": self._balances,
            **({"genesis_entities": self._genesis_entities} if self.schema_version == 3 else {}),
            "positions": {i: self.position(i) for i in sorted(self._instruments)}, "money": self.money()}))

    @classmethod
    def from_dict(cls, data):
        if type(data) is not dict or set(data) != ({
                "schema_version", "entities", "currencies", "issuers", "events", "balances", "positions", "money"}
                | ({"genesis_entities"} if data.get("schema_version") == 3 else set())):
            raise ValueError("invalid monetary ledger schema")
        if type(data["schema_version"]) is not int or data["schema_version"] not in (1, 2, 3) or type(data["events"]) is not list:
            raise ValueError("unsupported monetary ledger version")
        ledger = cls(data.get("genesis_entities", data["entities"]), data["currencies"], data["issuers"], schema_version=data["schema_version"])
        try:
            for e in data["events"]:
                if type(e) is not dict or set(e) != set(JournalEvent.__dataclass_fields__):
                    raise ValueError("invalid journal event")
                ledger.transact(sequence=e["sequence"], step=e["step"], kind=e["kind"], reference=e["reference"],
                                postings=tuple(Posting(**p) for p in e["postings"]),
                                opened=tuple(Instrument(**i) for i in e["opened"]), closed=tuple(e["closed"]))
            ledger.audit()
            if canonical(ledger.to_dict()) != canonical(data):
                raise ValueError("replayed ledger differs from recorded state or monetary bridge")
        except (TypeError, KeyError) as exc:
            raise ValueError("malformed monetary ledger") from exc
        return ledger
