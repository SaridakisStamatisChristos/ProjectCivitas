"""Experimental engine-path binding for endogenous deposit settlement.

This is not yet a Scenario regime: the full period executor, legacy book
auditors and checkpoint loader must not consume this experimental state.
Existing monetary arrays are checked projections, not extra currency.
"""
from dataclasses import dataclass, replace, asdict
from civitas.banking import BankConfig
from civitas.deposit_settlement import CreditPolicy, SingleBankSettlement
from civitas.monetary_ledger import bounded, MonetaryLedger
from civitas.numeric import integer, I64_MAX

CURRENCY = "CIV"


@dataclass
class EngineDepositBridge:
    settlement: SingleBankSettlement
    firm_ids: tuple[int, ...]
    owners: tuple[int, ...]

    @property
    def ledger(self):
        return self.settlement.ledger

    def money(self):
        return self.ledger.money()[CURRENCY]

    def bank_equity(self):
        return self.ledger.sector_book("bank", CURRENCY)["equity_minor"]

    @classmethod
    def attach(cls, state, scenario):
        """Explicitly convert a fresh legacy genesis into a deposit opening book.

        Only the existing endowed monetary balances are converted. The paid
        capital comes from selected existing household deposits, and all
        operations on the candidate ledger succeed before attaching it.
        """
        scenario.validate()
        state.validate_dimensions(replace(scenario,monetary_regime='fixed_base'))
        state.validate()
        if (state.step != 0 or state.loans or state.next_loan_id != 0
                or state.bank is None or state.bank.capitalized or state.bank.closed
                or state.firm_registry is None or not state.trace_enabled):
            raise ValueError("fresh traced legal-firm bank genesis required")
        if scenario.fiscal is not None or any(getattr(state, name) is not None
                for name in ("demography","technology","governance","social")):
            raise ValueError("experimental bridge does not yet support outer institutions or fiscal debt")
        cfg = BankConfig.from_dict(scenario.banking)
        ids = tuple(state.firm_registry.active_id(i) for i in range(len(state.firm_cash)))
        h = len(state.household_cash)
        entities = {"issuer":"central_bank", "bank":"bank", "treasury":"treasury"}
        deposits = [("government:0","treasury",int(state.gov_cash))]
        for i in range(h):
            owner = f"h:{i}"
            entities[owner] = "household"
            deposits.extend([(f"household:{i}",owner,int(state.household_cash[i])),
                             (f"savings:{i}",owner,int(state.household_savings[i]))])
        for slot, legal in enumerate(ids):
            owner = f"f:{legal}"
            entities[owner] = "firm"
            deposits.append((f"firm:{legal}",owner,int(state.firm_cash[slot])))
        policy = CreditPolicy(cfg.capital_bps,cfg.reserve_bps,scenario.credit_max_principal_per_firm_cents)
        s = SingleBankSettlement.opening_book(entities=entities,bank="bank",issuer="issuer",
                     currency=CURRENCY,precision=2,deposits=deposits,policy=policy)
        owners = tuple(sorted(sorted(range(h),key=lambda i:(-int(state.household_cash[i]),i))[:cfg.owner_count]))
        q,r = divmod(cfg.initial_capital_cents,len(owners))
        costs = [q+int(i<r) for i in range(len(owners))]
        for i,cost in zip(owners,costs,strict=True):
            s.subscribe_capital(f"household:{i}",cost,step=0,reference="opening_capital")
        result = cls(s,ids,owners)
        if result.money()["base_minor"] != state.initial_total_money:
            raise AssertionError("opening deposit endowment differs")
        s.ledger.audit()
        # Commit checked genesis projections; do not make a reserve cash
        # transfer or count the deposits and reserve asset as two money stocks.
        for i,cost in zip(owners,costs,strict=True):
            state.household_cash[i] -= cost
        state.bank.reserves = result.money()["base_minor"]
        state.bank.owners = list(owners)
        state.bank.capitalized = True
        state.deposit_bridge = result
        return result

    def _deposit_id(self,state,kind,idx):
        idx = integer(idx,label="deposit account id")
        if idx < 0:
            raise ValueError("negative account id")
        if kind in ("household","savings"):
            if idx >= len(state.household_cash):
                raise ValueError("unknown household")
        elif kind == "firm":
            if idx >= len(self.firm_ids) or state.firm_registry.active_id(idx) != self.firm_ids[idx]:
                raise ValueError("stale or unknown firm identity")
            idx = self.firm_ids[idx]
        elif kind == "government":
            if idx != 0:
                raise ValueError("unknown treasury")
        else:
            raise ValueError("generic reserve transfers forbidden in deposit bridge")
        return f"{kind}:{idx}"

    @staticmethod
    def _projected(state,kind,idx):
        if kind == "government":
            return int(state.gov_cash)
        return int(getattr(state,{"household":"household_cash","savings":"household_savings","firm":"firm_cash"}[kind])[idx])

    @staticmethod
    def _set(state,kind,idx,value):
        if kind == "government":
            state.gov_cash = value
        else:
            getattr(state,{"household":"household_cash","savings":"household_savings","firm":"firm_cash"}[kind])[idx] = value

    def _checked_deposit(self,state,kind,idx):
        ident = self._deposit_id(state,kind,idx)
        if self.ledger.position(ident)["principal_minor"] != self._projected(state,kind,idx):
            raise ValueError("deposit projection disagrees before settlement")
        return ident

    def _sync(self,state,kind,idx,ident):
        self._set(state,kind,idx,self.ledger.position(ident)["principal_minor"])

    @staticmethod
    def _trace(state,source,sid,dest,did,amount,reason):
        item=state.journal.setdefault(reason,{"cents":0,"count":0})
        item["cents"]+=amount;item["count"]+=1
        if state.trace_enabled:
            state.transaction_events.append(dict(source=source,source_id=int(sid),destination=dest,
                   destination_id=int(did),cents=amount,reason=reason))

    def transfer(self,state,source,sid,dest,did,amount,reason):
        from civitas.ledger_audit import TRANSFER_RULES
        if TRANSFER_RULES.get(reason)!=(source,dest):
            raise ValueError("unrecognized deposit payment classification")
        if reason in ("savings_deposit","savings_withdrawal") and sid!=did:
            raise ValueError("cross-household savings reclassification")
        src=self._checked_deposit(state,source,sid)
        dst=self._checked_deposit(state,dest,did)
        bounded(amount,"deposit transfer")
        if not amount or src==dst:
            return
        self.settlement.pay(src,dst,amount,step=state.step,reference=reason)
        self._sync(state,source,sid,src);self._sync(state,dest,did,dst)
        self._trace(state,source,sid,dest,did,amount,reason)

    def headroom(self,state,firm):
        ident=self._checked_deposit(state,"firm",firm)
        owner=self.ledger.position(ident)["creditor"]
        return self.settlement.credit_headroom(owner)

    def originate(self,state,firm,amount,rate_bps,term):
        ident=self._checked_deposit(state,"firm",firm)
        self.settlement.originate(f"loan:{state.next_loan_id}",ident,amount,
            rate_bps=rate_bps,maturity_step=state.step+term,step=state.step,reference="bank_loan_origination")
        self._sync(state,"firm",firm,ident)
        self._trace(state,"bank",0,"firm",firm,amount,"bank_loan_origination")

    def _loan_id(self,state,loan):
        if loan.lender_household!=-1 or self.firm_ids[loan.borrower_firm]!=loan.borrower_legal_id:
            raise ValueError("invalid deposit-funded loan identity")
        self._deposit_id(state,"firm",loan.borrower_firm)
        ident=f"loan:{loan.instrument_id}"
        row=self.ledger.position(ident)
        if (row["creditor"]!="bank" or row["debtor"]!=f"f:{loan.borrower_legal_id}"
                or row["principal_minor"]!=loan.outstanding_cents or row["interest_minor"]!=loan.interest_cents
                or row["rate_bps"]!=loan.rate_bps or row["opened_step"]!=loan.opened_step
                or row["maturity_step"]!=loan.opened_step+loan.term_periods or row["status"]!="open"):
            raise ValueError("loan contract projection disagrees")
        return ident

    def repay(self,state,loan,amount):
        ident=self._loan_id(state,loan);firm=loan.borrower_firm
        deposit=self._checked_deposit(state,"firm",firm)
        self.settlement.repay(ident,deposit,amount,step=state.step,reference="bank_loan_repayment")
        self._sync(state,"firm",firm,deposit)
        self._trace(state,"firm",firm,"bank",0,amount,"bank_loan_repayment")

    def accrue(self,state,loan,amount):
        ident=self._loan_id(state,loan)
        self.settlement.accrue_interest(ident,amount,step=state.step,reference="interest_accrual")

    def pay_interest(self,state,loan,amount):
        ident=self._loan_id(state,loan);firm=loan.borrower_firm
        deposit=self._checked_deposit(state,"firm",firm)
        self.settlement.pay_interest(ident,deposit,amount,step=state.step,reference="bank_interest_payment")
        self._sync(state,"firm",firm,deposit)
        self._trace(state,"firm",firm,"bank",0,amount,"bank_interest_payment")

    def write_off(self,state,loan,principal,interest):
        ident=self._loan_id(state,loan)
        self.settlement.write_off(ident,principal,interest,step=state.step,reference="loan_default")

    def audit(self,state):
        """Compare every projected deposit, legal borrower, reserve and claim."""
        report=self.ledger.audit()
        if (len(self.firm_ids)!=len(state.firm_cash) or self.firm_ids!=tuple(range(len(state.firm_cash)))
                or len(state.firm_registry.records)!=len(self.firm_ids)
                or self.ledger.issuer(CURRENCY)!="issuer"):
            raise ValueError("deposit genesis identity or issuer mismatch")
        expected_deposits={"government:0":"treasury"}
        expected_deposits.update({f"{kind}:{i}":f"h:{i}" for kind in ("household","savings")
                                  for i in range(len(state.household_cash))})
        expected_deposits.update({f"firm:{i}":f"f:{i}" for i in self.firm_ids})
        positions=self.ledger.positions()
        actual_deposits={r["id"]:r["creditor"] for r in positions if r["kind"]=="deposit"
                         and r["debtor"]=="bank" and r["currency"]==CURRENCY and r["status"]=="open"}
        if actual_deposits!=expected_deposits:
            raise ValueError("deposit account registry mismatch")
        reserves=[r for r in positions if r["kind"]=="reserve"]
        if (len(reserves)!=1 or reserves[0]["id"]!="opening-reserve"
                or reserves[0]["creditor"]!="bank" or reserves[0]["debtor"]!="issuer"
                or reserves[0]["principal_minor"]!=state.bank.reserves
                or any(r["kind"] not in ("deposit","reserve","loan") or r["currency"]!=CURRENCY for r in positions)
                or len(positions)!=len(expected_deposits)+1+state.next_loan_id):
            raise ValueError("unexpected monetary instrument or reserve registry")
        for kind,n in (("household",len(state.household_cash)),("savings",len(state.household_savings)),
                       ("firm",len(state.firm_cash)),("government",1)):
            for idx in range(n):
                if kind=="firm" and not state.firm_active[idx]:
                    ident=f"firm:{self.firm_ids[idx]}"
                    if (state.firm_registry.active_ids[idx] is not None or state.firm_cash[idx]
                            or self.ledger.position(ident)["principal_minor"]):
                        raise ValueError("closed firm retains deposit projection")
                else:
                    self._checked_deposit(state,kind,idx)
        if (state.bank.reserves!=self.money()["base_minor"] or not state.bank.capitalized
                or state.bank.closed or tuple(state.bank.owners)!=self.owners
                or any(state.bank.deposits) or any(state.bank.requests)):
            raise ValueError("bank reserve or ownership projection disagrees")
        expected={self._loan_id(state,l) for l in state.loans}
        actual={p["id"] for p in self.ledger.positions() if p["kind"]=="loan" and p["status"]=="open"}
        if actual!=expected:
            raise ValueError("open loan registry projection disagrees")
        if self.money()["broad_minor"]!=sum(map(int,state.household_cash))+sum(map(int,state.household_savings))+sum(map(int,state.firm_cash)):
            raise ValueError("broad deposit stock differs from domestic accounts")
        return report

    def allowances(self):
        return {int(row["id"].split(":")[1]):row["allowance_minor"] for row in self.ledger.positions()
                if row["kind"]=="loan" and row["status"]=="open"}

    def provision_period(self,state,bps):
        bounded(bps,"loan loss provision bps",0,10000)
        for loan in state.loans:
            ident=self._loan_id(state,loan)
            before=self.ledger.position(ident)["allowance_minor"]
            target=loan.outstanding_cents*bps//10000
            if target!=before:
                self.settlement.provision(ident,target,step=state.step,reference="period_loss_provision")
                state.bank_events.append(dict(kind="loan_provision",contract_id=loan.instrument_id,
                                              previous_minor=before,target_minor=target))

    def to_dict(self):
        return {"schema_version":1,"firm_ids":list(self.firm_ids),"owners":list(self.owners),
                "ledger":self.ledger.to_dict()}

    @classmethod
    def from_dict(cls,raw,scenario):
        if type(raw) is not dict or set(raw)!={"schema_version","firm_ids","owners","ledger"} or type(raw["schema_version"]) is not int or raw["schema_version"]!=1:
            raise ValueError("invalid deposit bridge checkpoint")
        ids,owners=raw["firm_ids"],raw["owners"]
        for values in (ids,owners):
            if type(values) is not list or any(type(v) is not int or v<0 for v in values) or len(set(values))!=len(values):
                raise ValueError("invalid deposit identity registry")
        ledger=MonetaryLedger.from_dict(raw["ledger"])
        cfg=BankConfig.from_dict(scenario.banking)
        policy=CreditPolicy(cfg.capital_bps,cfg.reserve_bps,scenario.credit_max_principal_per_firm_cents)
        return cls(SingleBankSettlement(ledger,"bank",CURRENCY,policy),tuple(ids),tuple(owners))

    def event_slice(self,start):
        return [asdict(event) for event in self.ledger.events[start:]]
