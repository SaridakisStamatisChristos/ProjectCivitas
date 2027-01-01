"""M2.3: exact interbank RTGS and deterministic, non-reserving payment queue.

One shared authoritative MonetaryLedger, separate reserve claims, no pooled
bank balances and no daylight overdraft. Pending instructions are not money
or completed purchases. No implicit funding or automatic goods delivery.
"""
from dataclasses import dataclass, asdict
from itertools import islice
from civitas.monetary_ledger import MonetaryLedger, Instrument, Posting, equity, token, bounded, canonical
from civitas.deposit_settlement import SingleBankSettlement, CreditPolicy, asset, liability
from civitas.numeric import I64_MAX


@dataclass(frozen=True)
class PaymentOrder:
    id: str
    source: str
    destination: str
    amount: int
    submitted_step: int
    reference: str


class ClearingNetwork:
    """Single-currency, separately capitalized banks.

    Queue order is (submitted_step, stable instruction ID), not call order.
    One clearing pass attempts each eligible order once; blocked orders do
    not block unrelated solvent instructions and can be retried next pass.
    No balance reservation or implicit credit; a failed attempt is read-only.
    """

    def __init__(self, ledger, currency, policies):
        if not isinstance(ledger, MonetaryLedger) or ledger.schema_version not in (2,3):
            raise ValueError("schema 2 monetary ledger required")
        if type(policies) is not dict or not policies:
            raise ValueError("explicit bank policies required")
        self.ledger, self.currency = ledger, currency
        self.policies = dict(policies)
        self.banks = {b: SingleBankSettlement(ledger,b,currency,p) for b,p in sorted(policies.items())}
        self._orders = {}
        self._settled = {}
        self._cancelled = {}
        self._clock = ledger.last_event_step() or 0
        self._reserve_registry()

    def _reserve_registry(self):
        # The registry depends only on instrument terms (immutable) and on which
        # instruments are open; instruments are never removed and closure only
        # grows, so (instrument count, closed count) identifies its inputs exactly.
        ledger=self.ledger
        key=(len(ledger._instruments),len(ledger._closed))
        cached=self.__dict__.get("_registry_cache")
        if cached is not None and cached[0] is ledger and cached[1]==key:
            return dict(cached[2])
        if cached is not None and cached[0] is ledger and key[0]>=cached[1][0]:
            # Only instruments registered since the last look can change the answer, apart
            # from a reserve account being closed.
            reserves=dict(cached[2]);start=cached[1][0]
            if any(i in ledger._closed for i in reserves.values()):
                raise ValueError("ambiguous or unknown reserve institution")
        else:
            reserves={};start=0
        self._scan_reserve_registry(reserves,islice(ledger._instruments.values(),start,None))
        self._registry_cache=(ledger,key,dict(reserves))
        return reserves

    def _scan_reserve_registry(self,reserves,instruments):
        ledger=self.ledger
        for inst in instruments:
            if inst.kind=="reserve" and inst.currency==self.currency:
                bank=inst.creditor
                if bank not in self.banks or bank in reserves or inst.id in ledger._closed or inst.debtor!=ledger.issuer(self.currency):
                    raise ValueError("ambiguous or unknown reserve institution")
                reserves[bank]=inst.id
            if inst.kind=="deposit" and inst.currency==self.currency and inst.debtor not in self.banks:
                raise ValueError("unregistered deposit bank")
        if set(reserves)!=set(self.banks):
            raise ValueError("every bank needs exactly one open reserve account")

    @classmethod
    def opening_book(cls, *, entities, issuer, currency, precision, deposits, policies, schema_version=2):
        """One matched reserve endowment, allocated to actual funded accounts.

        deposits: (stable account ID, owner, bank, minor units). Each bank
        opens with reserves equal to its own deposits and zero book equity.
        Actual paid capital subscriptions may follow via that bank's adapter.
        """
        ledger=MonetaryLedger(entities,{currency:precision},{currency:issuer},schema_version=schema_version)
        totals={b:0 for b in policies}
        opened=[];postings=[]
        def post(a,v):
            if v:postings.append(Posting(a,v))
        for ident,owner,bank,amount in sorted(deposits):
            bounded(amount,"opening deposit")
            if bank not in policies or ledger.entity_kind(owner) not in {"household","firm","treasury","external"}:
                raise ValueError("invalid opening deposit owner or bank")
            opened.append(Instrument(ident,"deposit",currency,owner,bank,0,provenance="opening_endowment"))
            post(asset(ident),amount);post(liability(ident),-amount);post(equity(owner,currency),-amount)
            totals[bank]+=amount
        for bank,amount in sorted(totals.items()):
            bounded(amount,"opening reserves")
            ident=f"reserve:{bank}"
            opened.append(Instrument(ident,"reserve",currency,bank,issuer,0,provenance="opening_endowment"))
            post(asset(ident),amount);post(liability(ident),-amount);post(equity(issuer,currency),amount)
        ledger.transact(sequence=0,step=0,kind="opening_endowment",reference="opening",postings=postings,opened=opened)
        return cls(ledger,currency,policies)

    def reserve_balances(self):
        return {b:self.ledger.principal(i) for b,i in self._reserve_registry().items()}

    def _deposit(self,ident):
        row=self.ledger.position(ident)
        if row["kind"]!="deposit" or row["currency"]!=self.currency or row["status"]!="open" or row["debtor"] not in self.banks:
            raise ValueError("not a clearing deposit account")
        return row

    def _time(self,step):
        bounded(step,"clearing step")
        last=self.ledger.last_event_step();last=0 if last is None else last
        if step<max(last,self._clock):
            raise ValueError("clearing time cannot move backwards")

    def _validate_order(self,order,*,check_open=True):
        if type(order) is not PaymentOrder:
            raise ValueError("payment order required")
        for value in (order.id,order.source,order.destination,order.reference):
            token(value)
        # Journal reference has a bounded stable namespace.
        token("rtgs:"+order.id)
        bounded(order.amount,"payment amount",1)
        bounded(order.submitted_step,"submitted step")
        if order.source==order.destination:
            raise ValueError("self payment has no settlement")
        if check_open:
            self._deposit(order.source);self._deposit(order.destination)

    def _payment_postings(self,source,destination,amount):
        s,d=self._deposit(source),self._deposit(destination)
        pairs=[(asset(source),-amount),(liability(source),amount),
               (asset(destination),amount),(liability(destination),-amount),
               (equity(s["creditor"],self.currency),amount),
               (equity(d["creditor"],self.currency),-amount)]
        if s["debtor"]!=d["debtor"]:
            reserves=self._reserve_registry()
            x,y=reserves[s["debtor"]],reserves[d["debtor"]]
            pairs.extend([(asset(x),-amount),(liability(x),amount),
                          (asset(y),amount),(liability(y),-amount)])
        return tuple(Posting(a,v) for a,v in pairs if v)

    def _blocker(self,source,destination,amount):
        s,d=self._deposit(source),self._deposit(destination)
        if s["principal_minor"]<amount:return "insufficient_deposit"
        if d["principal_minor"]>I64_MAX-amount:return "destination_overflow"
        if s["debtor"]!=d["debtor"]:
            reserves=self.reserve_balances()
            if reserves[s["debtor"]]<amount:return "insufficient_reserves"
            if reserves[d["debtor"]]>I64_MAX-amount:return "reserve_overflow"
        return None

    def pay_now(self,source,destination,amount,*,step,reference):
        """Synchronous final settlement, used by delivery-versus-payment engine paths."""
        self._time(step)
        bounded(amount,"payment",1)
        if source==destination:raise ValueError("self payment has no settlement")
        blocker=self._blocker(source,destination,amount)
        if blocker:raise ValueError("RTGS rejected: "+blocker)
        event=self.ledger.transact(sequence=self.ledger.next_sequence,step=step,kind="deposit_payment",
                 reference=reference,postings=self._payment_postings(source,destination,amount))
        self._clock=step
        return event

    def submit(self,order):
        self._validate_order(order)
        self._time(order.submitted_step)
        if order.id in self._orders or self.ledger.has_reference("rtgs:"+order.id):
            raise ValueError("payment identity already used")
        self._orders[order.id]=order
        self._clock=order.submitted_step

    def order(self,ident):
        return self._orders[ident]

    def orders(self):
        return tuple(self._orders[i] for i in sorted(self._orders))

    def pending(self):
        return tuple(sorted((o for i,o in self._orders.items() if i not in self._settled and i not in self._cancelled),
                            key=lambda o:(o.submitted_step,o.id)))

    def cancel(self,ident,*,step):
        self._time(step)
        if ident not in self._orders or ident in self._settled or ident in self._cancelled:
            raise ValueError("payment is not pending")
        self._cancelled[ident]=step
        self._clock=step

    def clear(self,*,step,eligible=None):
        self._time(step)
        result=[]
        for o in self.pending():
            blocker=("policy_blocked" if eligible is not None and not eligible(o)
                     else self._blocker(o.source,o.destination,o.amount))
            if blocker:
                result.append({"id":o.id,"status":"pending","reason":blocker})
                continue
            # The journal preflights every account, matched claim and aggregate
            # before committing the atomic settlement. No mutation on rejection.
            try:
                event=self.ledger.transact(sequence=self.ledger.next_sequence,step=step,
                    kind="rtgs_payment",reference="rtgs:"+o.id,
                    postings=self._payment_postings(o.source,o.destination,o.amount))
            except ValueError:
                result.append({"id":o.id,"status":"pending","reason":"journal_rejected"})
                continue
            self._settled[o.id]=event.sequence
            result.append({"id":o.id,"status":"settled","sequence":event.sequence})
        self._clock=step
        return result

    def select_credit_account(self,owner,amount,*,preferred_banks=()):
        """Choose a funded-capacity offer, not an automatic transfer or loan.

        Explicit bank preference first, then stable bank/account ID. An
        existing open deposit account is required. No cross-bank pooling.
        """
        bounded(amount,"requested credit",1)
        if len(set(preferred_banks))!=len(preferred_banks) or any(b not in self.banks for b in preferred_banks):
            raise ValueError("invalid bank preferences")
        ranks={b:i for i,b in enumerate(preferred_banks)}
        rows=[r for r in self.ledger.positions() if r["kind"]=="deposit" and r["currency"]==self.currency
              and r["creditor"]==owner and r["status"]=="open"]
        for r in sorted(rows,key=lambda r:(ranks.get(r["debtor"],len(ranks)),r["debtor"],r["id"])):
            if self.banks[r["debtor"]].credit_headroom(owner)>=amount:
                return r["id"]
        return None

    def originate(self,loan,deposit,amount,*,step,rate_bps,maturity_step,reference):
        self._time(step)
        bank=self._deposit(deposit)["debtor"]
        event=self.banks[bank].originate(loan,deposit,amount,step=step,rate_bps=rate_bps,
                                         maturity_step=maturity_step,reference=reference)
        self._clock=step
        return event

    def remote_credit_headroom(self,lender,deposit):
        d=self._deposit(deposit);adapter=self.banks[lender]
        local=adapter.credit_headroom(d["creditor"])
        if lender==d["debtor"]:return local
        p=self.policies[lender]
        dep=self.ledger.principal_by("deposit",self.currency,"debtor").get(lender,0)
        reserve=self.reserve_balances()[lender]
        surplus=reserve-(dep*p.reserve_bps+9999)//10000-p.reserve_buffer_minor
        return max(0,min(local,surplus))

    def originate_remote(self,lender,loan,deposit,amount,*,step,rate_bps,maturity_step,reference):
        """One atomic funded transfer: lender's new claim and customer's deposit at another bank."""
        self._time(step);d=self._deposit(deposit)
        bounded(amount,"remote principal",1)
        if lender==d["debtor"]:
            return self.originate(loan,deposit,amount,step=step,rate_bps=rate_bps,
                                  maturity_step=maturity_step,reference=reference)
        if amount>self.remote_credit_headroom(lender,deposit):
            raise ValueError("remote loan exceeds individual funded capacity")
        inst=Instrument(loan,"loan",self.currency,lender,d["creditor"],step,maturity_step,rate_bps,provenance=reference)
        reserves=self._reserve_registry();x,y=reserves[lender],reserves[d["debtor"]]
        pairs=[(asset(loan),amount),(liability(loan),-amount),
               (asset(deposit),amount),(liability(deposit),-amount),
               (asset(x),-amount),(liability(x),amount),(asset(y),amount),(liability(y),-amount)]
        event=self.ledger.transact(sequence=self.ledger.next_sequence,step=step,
             kind="loan_origination",reference=reference,postings=tuple(Posting(a,v) for a,v in pairs),opened=(inst,))
        self._clock=step
        return event

    def service(self,loan,deposit,amount,*,component,step,reference):
        """Atomic repayment from a deposit at either the lender or another bank."""
        self._time(step)
        p=self.ledger.position(loan);d=self._deposit(deposit)
        if p["kind"]!="loan" or p["currency"]!=self.currency or p["status"]!="open" or p["creditor"] not in self.banks or p["debtor"]!=d["creditor"]:
            raise ValueError("invalid loan/payment counterparties")
        if component not in ("principal","interest"):
            raise ValueError("invalid service component")
        outstanding=p["principal_minor"] if component=="principal" else p["interest_minor"]
        bounded(amount,"loan settlement",1,outstanding)
        if component=="principal" and p["interest_minor"]:
            raise ValueError("interest ranks before principal")
        if d["principal_minor"]<amount:
            raise ValueError("insufficient borrower deposit")
        creditor,payer=p["creditor"],d["debtor"]
        pairs=[(asset(deposit),-amount),(liability(deposit),amount),
               (asset(loan,component),-amount),(liability(loan,component),amount)]
        if payer!=creditor:
            reserves=self._reserve_registry();x,y=reserves[payer],reserves[creditor]
            if self.ledger.principal(x)<amount:
                raise ValueError("insufficient payer reserves")
            pairs.extend([(asset(x),-amount),(liability(x),amount),(asset(y),amount),(liability(y),-amount)])
        closed=()
        if component=="principal":
            from civitas.monetary_ledger import allowance
            remaining=outstanding-amount
            release=max(0,p["allowance_minor"]-remaining)
            if release:pairs.extend([(allowance(loan),release),(equity(creditor,self.currency),-release)])
            if not remaining:closed=(loan,)
        event=self.ledger.transact(sequence=self.ledger.next_sequence,step=step,
             kind="principal_repayment" if component=="principal" else "interest_payment",
             reference=reference,postings=tuple(Posting(a,v) for a,v in pairs if v),closed=closed)
        self._clock=step
        return event

    def audit(self):
        report=self.ledger.audit();self._reserve_registry()
        if set(self._settled)&set(self._cancelled) or not set(self._settled)|set(self._cancelled)<=set(self._orders):
            raise ValueError("clearing order status registry mismatch")
        if len(set(self._settled.values()))!=len(self._settled):
            raise ValueError("duplicate settled journal sequence")
        events=self.ledger._events
        for ident,o in self._orders.items():
            self._validate_order(o,check_open=False)
            if ident!=o.id or o.submitted_step>self._clock:
                raise ValueError("order identity/time mismatch")
            if ident not in self._settled and ident not in self._cancelled:
                self._validate_order(o)
            if ident in self._cancelled:
                bounded(self._cancelled[ident],"cancellation time",o.submitted_step,self._clock)
            if ident in self._settled:
                seq=bounded(self._settled[ident],"settled sequence",0,len(events)-1)
                e=events[seq]
                if (e.kind!="rtgs_payment" or e.reference!="rtgs:"+ident or not o.submitted_step<=e.step<=self._clock
                    or e.postings!=self._payment_postings(o.source,o.destination,o.amount)):
                    raise ValueError("settled order differs from journal")
        if {e.sequence for e in self.ledger.events_of("rtgs_payment")}!=set(self._settled.values()):
            raise ValueError("orphan RTGS event")
        return {**report,"pending_count":len(self.pending()),"pending_minor":sum(o.amount for o in self.pending()),
                "settled_count":len(self._settled),"cancelled_count":len(self._cancelled),
                "reserves":self.reserve_balances()}

    def to_dict(self):
        self.audit()
        return {"schema_version":1,"currency":self.currency,"policies":{b:p.to_dict() for b,p in sorted(self.policies.items())},
                "ledger":self.ledger.to_dict(),"clock":self._clock,
                "orders":[asdict(self._orders[i]) for i in sorted(self._orders)],
                "settled":dict(sorted(self._settled.items())),"cancelled":dict(sorted(self._cancelled.items()))}

    @classmethod
    def from_dict(cls,raw):
        if type(raw) is not dict or set(raw)!={"schema_version","currency","policies","ledger","clock","orders","settled","cancelled"} or type(raw["schema_version"]) is not int or raw["schema_version"]!=1:
            raise ValueError("invalid clearing checkpoint schema")
        try:
            ledger=MonetaryLedger.from_dict(raw["ledger"])
            obj=cls(ledger,raw["currency"],{b:CreditPolicy(**p) for b,p in raw["policies"].items()})
            obj._clock=bounded(raw["clock"],"clearing clock")
            if type(raw["orders"]) is not list or type(raw["settled"]) is not dict or type(raw["cancelled"]) is not dict:
                raise ValueError("invalid queue checkpoint")
            for row in raw["orders"]:
                o=PaymentOrder(**row);obj._validate_order(o,check_open=False)
                if o.id in obj._orders:raise ValueError("duplicate payment order")
                obj._orders[o.id]=o
            obj._settled=dict(raw["settled"]);obj._cancelled=dict(raw["cancelled"])
            obj.audit()
            if canonical(obj.to_dict())!=canonical(raw):raise ValueError("noncanonical clearing checkpoint")
            return obj
        except (TypeError,KeyError,AttributeError) as e:
            raise ValueError("malformed clearing checkpoint") from e
