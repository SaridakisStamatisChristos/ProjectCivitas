"""Engine-path binding for endogenous deposit settlement.
Existing monetary arrays are checked projections, not extra currency.
"""
from dataclasses import dataclass, replace, asdict
from civitas.banking import BankConfig
from civitas.deposit_settlement import CreditPolicy, SingleBankSettlement
from civitas.monetary_ledger import bounded, MonetaryLedger, claim, event_record
from civitas.numeric import integer, I64_MAX

CURRENCY = "CIV"


@dataclass
class EngineDepositBridge:
    settlement: SingleBankSettlement
    firm_ids: tuple[int, ...]
    owners: tuple[int, ...]
    network: object | None = None
    bank_owners: dict | None = None
    cross_bank_savings: bool = False
    funding_state: dict | None = None
    cross_bank_credit: bool = False
    central_bank_enabled: bool = False
    policy_history: list | None = None

    def central_bank(self):
        if not self.central_bank_enabled:
            raise ValueError("central bank mode disabled")
        from civitas.central_bank import CentralBank
        return CentralBank(self.ledger,CURRENCY)

    def open_central_bank(self):
        if self.central_bank_enabled:
            self.central_bank().open_treasury("treasury:issuer", "treasury")

    def household_notes(self, count):
        if not self.central_bank_enabled:return ()
        wallets={r["creditor"]:r["principal_minor"] for r in self.ledger.positions() if r["kind"]=="currency"}
        return tuple(wallets.get(f"h:{h}",0) for h in range(count))

    def issuer_remuneration(self):
        if not self.central_bank_enabled: return 0
        return sum(d[1] for event in self.ledger.events if event.kind == "reserve_remuneration"
                   for d in event.money_delta if d[0] == CURRENCY)

    def issuer_net_issuance(self):
        if not self.central_bank_enabled: return 0
        from civitas.open_market import KINDS
        return sum(sum(d[1] for d in event.money_delta if d[0]==CURRENCY)+
                   (sum(p.delta for p in event.postings if p.account==claim("treasury:issuer","asset")) if event.kind in KINDS else 0)
                   for event in self.ledger.events if event.kind in
                   ("reserve_remuneration","cb_facility_advance","cb_facility_service","cb_facility_resolution")+KINDS)

    def market_book(self):
        if not self.central_bank_enabled:return {}
        from civitas.open_market_period import book
        return book(self)

    def bill_assets(self,bank):
        return sum(r["face"]+r.get("interest",0) for r in self.market_book().values() if r["holder"]==bank)

    def facility_book(self):
        if not self.central_bank_enabled:return {}
        from civitas.central_bank_facility_period import book
        return book(self)

    def facility_debt(self, bank=None):
        return sum(r["principal"]+r["interest"] for r in self.facility_book().values()
                   if bank is None or r["bank"]==bank)

    def treasury_balance(self):
        return self.ledger.position("treasury:issuer")["principal_minor"] if self.central_bank_enabled else 0

    @property
    def ledger(self):
        return self.settlement.ledger

    def money(self):
        return self.ledger.money()[CURRENCY]

    def bank_equity(self):
        if self.network is not None:
            return sum(self.ledger.sector_book(b,CURRENCY)["equity_minor"] for b in self.network.banks)
        return self.ledger.sector_book("bank", CURRENCY)["equity_minor"]

    def deposit_adapter(self,ident):
        if self.network is None:return self.settlement
        return self.network.banks[self.ledger.position(ident)["debtor"]]

    def loan_adapter(self,ident):
        if self.network is None:return self.settlement
        return self.network.banks[self.ledger.position(ident)["creditor"]]

    def funding_book(self):
        from civitas.engine_funding import book
        return book(self)

    def bank_books(self):
        if self.network is None:return None
        from civitas.engine_funding import net_book,net_value
        funding=self.funding_book()
        rows=self.ledger.positions()
        result={}
        for bank,reserves in self.network.reserve_balances().items():
            loans=[r for r in rows if r["kind"]=="loan" and r["creditor"]==bank and r["id"].startswith("loan:")]
            deposits=sum(r["principal_minor"] for r in rows if r["kind"]=="deposit" and r["debtor"]==bank)
            principal=sum(r["principal_minor"] for r in loans)
            interest=sum(r["interest_minor"] for r in loans)
            provisions=sum(r["allowance_minor"] for r in loans)
            book=self.ledger.sector_book(bank,CURRENCY)
            inter=net_book(funding["contracts"],bank) if funding is not None else {}
            bills=self.bill_assets(bank)
            assets=reserves+principal+interest-provisions+bills+inter.get("interbank_assets",0)+inter.get("interbank_interest_assets",0)
            issuer_debt=self.facility_debt(bank)
            liabilities=deposits+inter.get("interbank_liabilities",0)+inter.get("interbank_interest_liabilities",0)+issuer_debt
            if book!={"assets_minor":assets,"liabilities_minor":liabilities,"equity_minor":assets-liabilities}:
                raise ValueError("bank institutional book mismatch")
            result[bank]={"reserves":reserves,"deposits":deposits,"principal":principal,
                          "interest":interest,"allowance":provisions,"equity":book["equity_minor"],
                          "owners":list(self.bank_owners[bank]),**inter,
                          **({"central_bank_debt":issuer_debt} if issuer_debt else {}),
                          **({"treasury_bill_assets":bills} if bills else {})}
        return result

    def risk_observations(self,state,step):
        from civitas.interest import due_principal
        policies=self.network.banks if self.network is not None else {"bank":self.settlement}
        funding=self.funding_book()
        result={}
        for bank,adapter in sorted(policies.items()):
            positions=self.ledger.positions()
            loans=[l for l in state.loans if self.loan_adapter(f"loan:{l.instrument_id}").bank==bank]
            weighted=sum(l.outstanding_cents*adapter.risk_weight(f"f:{l.borrower_legal_id}") for l in loans)
            eq=self.ledger.sector_book(bank,CURRENCY)["equity_minor"]
            reserves=sum(r["principal_minor"] for r in positions if r["kind"]=="reserve" and r["creditor"]==bank)
            deposits=sum(r["principal_minor"] for r in positions if r["kind"]=="deposit" and r["debtor"]==bank)
            by_borrower={}
            for l in loans:by_borrower[f"f:{l.borrower_legal_id}"]=by_borrower.get(f"f:{l.borrower_legal_id}",0)+l.outstanding_cents
            if funding is not None:
                for r in funding["contracts"].values():
                    if r["lender"]==bank:
                        weighted+=r["principal"]*10000
                        by_borrower[r["borrower"]]=by_borrower.get(r["borrower"],0)+r["principal"]
            required=(weighted*adapter.policy.capital_bps+99999999)//100000000
            liquid=(deposits*adapter.policy.reserve_bps+9999)//10000+adapter.policy.reserve_buffer_minor
            exposure_limit=(max(0,eq)*adapter.policy.concentration_equity_bps//10000
                            if adapter.policy.concentration_equity_bps is not None else None)
            result[bank]={"weighted_exposure_10000th_minor":weighted,"capital_required_minor":required,
                "capital_shortfall_minor":max(0,required-eq),"liquidity_required_minor":liquid,
                "liquidity_shortfall_minor":max(0,liquid-reserves),
                "largest_borrower_exposure_minor":max(by_borrower.values(),default=0),
                "concentration_limit_minor":exposure_limit,
                "concentration_excess_minor":sum(max(0,x-exposure_limit) for x in by_borrower.values()) if exposure_limit is not None else 0,
                "delinquent_principal_minor":sum(due_principal(l,step) for l in loans),
                "unpaid_interest_minor":sum(l.interest_cents for l in loans)}
        return result

    def owner_equity(self,state):
        result=[0]*len(state.household_cash)
        for book in self.bank_books().values():
            q,r=divmod(book["equity"],len(book["owners"]))
            for i,h in enumerate(book["owners"]):result[h]+=q+int(i<r)
        return result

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
        if scenario.deposit_bank_count>1:
            return cls._attach_multiple(state,scenario)
        cfg = BankConfig.from_dict(scenario.banking)
        ids = tuple(state.firm_registry.active_id(i) for i in range(len(state.firm_cash)))
        h = len(state.household_cash)
        entities = {"issuer":"central_bank", "bank":"bank", "treasury":"treasury"}
        deposits = [("government:0","treasury",int(state.gov_cash))]
        if state.foreign_cash is not None:
            entities["abroad"]="external";deposits.append(("foreign:0","abroad",state.foreign_cash))
        for i in range(h):
            owner = f"h:{i}"
            entities[owner] = "household"
            deposits.extend([(f"household:{i}",owner,int(state.household_cash[i])),
                             (f"savings:{i}",owner,int(state.household_savings[i]))])
        for slot, legal in enumerate(ids):
            owner = f"f:{legal}"
            entities[owner] = "firm"
            deposits.append((f"firm:{legal}",owner,int(state.firm_cash[slot])))
        policy = CreditPolicy.from_scenario(scenario,cfg)
        s = SingleBankSettlement.opening_book(entities=entities,bank="bank",issuer="issuer",
                     currency=CURRENCY,precision=2,deposits=deposits,policy=policy,
                     schema_version=3 if scenario.firm_reentry_enabled else 2)
        owners = tuple(sorted(sorted(range(h),key=lambda i:(-int(state.household_cash[i]),i))[:cfg.owner_count]))
        q,r = divmod(cfg.initial_capital_cents,len(owners))
        costs = [q+int(i<r) for i in range(len(owners))]
        for i,cost in zip(owners,costs,strict=True):
            s.subscribe_capital(f"household:{i}",cost,step=0,reference="opening_capital")
        result = cls(s,ids,owners,central_bank_enabled=scenario.central_bank_enabled)
        if scenario.central_bank_rule is not None:result.policy_history=[]
        result.open_central_bank()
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

    @classmethod
    def _attach_multiple(cls,state,scenario):
        from civitas.interbank_clearing import ClearingNetwork
        cfg=BankConfig.from_dict(scenario.banking)
        count=scenario.deposit_bank_count
        banks=[f"bank:{i}" for i in range(count)]
        ids=tuple(state.firm_registry.active_id(i) for i in range(len(state.firm_cash)))
        entities={"issuer":"central_bank","treasury":"treasury",**{b:"bank" for b in banks}}
        deposits=[("government:0","treasury",banks[0],int(state.gov_cash))]
        if state.foreign_cash is not None:
            entities["abroad"]="external";deposits.append(("foreign:0","abroad",banks[-1],state.foreign_cash))
        for h in range(len(state.household_cash)):
            owner=f"h:{h}";entities[owner]="household"
            deposits.extend([(f"household:{h}",owner,banks[h%count],int(state.household_cash[h])),
                             (f"savings:{h}",owner,banks[(h+int(scenario.deposit_cross_bank_savings))%count],int(state.household_savings[h]))])
        for f,legal in enumerate(ids):
            owner=f"f:{legal}";entities[owner]="firm"
            deposits.append((f"firm:{legal}",owner,banks[legal%count],int(state.firm_cash[f])))
        policy=CreditPolicy.from_scenario(scenario,cfg)
        network=ClearingNetwork.opening_book(entities=entities,issuer="issuer",currency=CURRENCY,
                     precision=2,deposits=deposits,policies={b:policy for b in banks},
                     schema_version=3 if scenario.firm_reentry_enabled else 2)
        q,r=divmod(cfg.owner_count,count)
        local={}
        for i,b in enumerate(banks):
            eligible=sorted(range(i,len(state.household_cash),count),key=lambda h:(-int(state.household_cash[h]),h))
            n=q+int(i<r)
            if len(eligible)<n:raise ValueError("not enough local bank investors")
            local[b]=tuple(sorted(eligible[:n]))
        owners=tuple(sorted(h for group in local.values() for h in group))
        q,r=divmod(cfg.initial_capital_cents,len(owners))
        costs=[q+int(i<r) for i in range(len(owners))]
        for h,cost in zip(owners,costs,strict=True):
            network.banks[banks[h%count]].subscribe_capital(f"household:{h}",cost,step=0,reference="opening_capital")
        from civitas.engine_funding import initial_state
        result=cls(network.banks[banks[0]],ids,owners,network,local,scenario.deposit_cross_bank_savings,
                   initial_state() if scenario.deposit_funding is not None else None,scenario.deposit_cross_bank_credit,scenario.central_bank_enabled)
        if scenario.central_bank_rule is not None:result.policy_history=[]
        result.open_central_bank()
        network.audit()
        if result.money()["base_minor"]!=state.initial_total_money:raise ValueError("opening reserve endowment mismatch")
        for h,cost in zip(owners,costs,strict=True):state.household_cash[h]-=cost
        state.bank.reserves=state.initial_total_money;state.bank.owners=list(owners)
        state.bank.capitalized=True;state.deposit_bridge=result
        return result

    def configure_firm_slots(self,state):
        if self.ledger.schema_version==3:
            slots={r.firm_id:r.slot for r in state.firm_registry.records}
            for adapter in (self.network.banks.values() if self.network is not None else (self.settlement,)):
                adapter.firm_slots=slots

    def firm_bank(self,slot):
        return f"bank:{slot%len(self.network.banks)}" if self.network is not None else "bank"

    def entry_fundable(self,state,slot,contributions):
        """Detached preflight: all subscriptions, or no new identity/account."""
        if self.ledger.schema_version!=3:raise ValueError("dynamic firm registration requires ledger v3")
        bank=self.firm_bank(slot)
        reserves=self.network.reserve_balances() if self.network is not None else None
        total=0
        for h,n in contributions:
            src=self._checked_deposit(state,'household',h)
            if n>int(state.household_cash[h]) or total>I64_MAX-n:return False
            total+=n
            payer=self.deposit_adapter(src).bank
            if reserves is not None and payer!=bank:
                if reserves[payer]<n or reserves[bank]>I64_MAX-n:return False
                reserves[payer]-=n;reserves[bank]+=n
        return True

    def enroll_firm(self,state,record):
        self.ledger.enroll_firm(record.firm_id,self.firm_bank(record.slot),CURRENCY,step=state.step)
        ids=list(self.firm_ids);ids[record.slot]=record.firm_id;self.firm_ids=tuple(ids)
        self.configure_firm_slots(state)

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
        elif kind == "foreign" and state.foreign_cash is not None:
            if idx != 0:
                raise ValueError("unknown external account")
        else:
            raise ValueError("generic reserve transfers forbidden in deposit bridge")
        return f"{kind}:{idx}"

    @staticmethod
    def _projected(state,kind,idx):
        if kind == "government":
            return int(state.gov_cash)
        if kind == "foreign":
            return int(state.foreign_cash)
        return int(getattr(state,{"household":"household_cash","savings":"household_savings","firm":"firm_cash"}[kind])[idx])

    @staticmethod
    def _set(state,kind,idx,value):
        if kind == "government":
            state.gov_cash = value
        elif kind == "foreign":
            state.foreign_cash = value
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
        if self.network is None:self.settlement.pay(src,dst,amount,step=state.step,reference=reason)
        else:self.network.pay_now(src,dst,amount,step=state.step,reference=reason)
        self._sync(state,source,sid,src);self._sync(state,dest,did,dst)
        self._trace(state,source,sid,dest,did,amount,reason)

    def pending_orders(self):
        return tuple(asdict(o) for o in self.network.pending()) if self.network is not None else ()

    def queue_savings(self,state,requests,liquidity_floor):
        """Submit and clear deferrable own-account savings instructions."""
        from civitas.interbank_clearing import PaymentOrder
        if not self.cross_bank_savings or self.network is None:
            raise ValueError("cross-bank savings queue disabled")
        bounded(liquidity_floor,"liquidity floor")
        state.bank_events.append({"kind":"savings_queue_begin","transfer_offset":len(state.transaction_events)})
        pending={o.source for o in self.network.pending()}
        for h,amount in sorted(requests.items()):
            self._checked_deposit(state,"household",h);self._checked_deposit(state,"savings",h)
            bounded(amount,"saving request",1)
            if amount>max(0,int(state.household_cash[h])-liquidity_floor):
                raise ValueError("saving request exceeds spendable balance")
            source=f"household:{h}"
            if source in pending:continue
            o=PaymentOrder(f"saving:{state.step}:{h}",source,f"savings:{h}",amount,state.step,"savings_deposit")
            self.network.submit(o)
            state.bank_events.append({"kind":"payment_submitted","order":asdict(o)})
        for o in self.network.pending():
            h=int(o.source.split(":")[1])
            self._checked_deposit(state,"household",h);self._checked_deposit(state,"savings",h)
        results=self.network.clear(step=state.step,eligible=lambda o:
                    o.amount<=max(0,int(state.household_cash[int(o.source.split(":")[1])])-liquidity_floor))
        total=0
        for row in results:
            state.bank_events.append({"kind":"payment_attempt",**row})
            if row["status"]=="settled":
                o=self.network.order(row["id"]);h=int(o.source.split(":")[1])
                self._sync(state,"household",h,o.source);self._sync(state,"savings",h,o.destination)
                self._trace(state,"household",h,"savings",h,o.amount,"savings_deposit")
                total+=o.amount
        return total

    def payment_bound(self,state,source,sid,dest,did):
        src=self._checked_deposit(state,source,sid);dst=self._checked_deposit(state,dest,did)
        n=min(self.ledger.position(src)['principal_minor'],I64_MAX-self.ledger.position(dst)['principal_minor'])
        if self.network is not None:
            a,b=self.deposit_adapter(src).bank,self.deposit_adapter(dst).bank
            if a!=b:
                r=self.network.reserve_balances();n=min(n,r[a],I64_MAX-r[b])
        return n

    def loan_service_bound(self,state,firm,budget):
        if not self.cross_bank_credit:return budget
        ident=self._checked_deposit(state,'firm',firm)
        a,b=self.deposit_adapter(ident).bank,self.credit_bank(ident)
        r=self.network.reserve_balances()
        return min(budget,r[a],I64_MAX-r[b]) if a!=b else budget

    def credit_bank(self,ident):
        local=self.deposit_adapter(ident).bank
        if not self.cross_bank_credit:return local
        return f"bank:{(int(local.split(':')[1])+1)%len(self.network.banks)}"

    def headroom(self,state,firm):
        ident=self._checked_deposit(state,"firm",firm)
        owner=self.ledger.position(ident)["creditor"]
        if self.cross_bank_credit:
            return self.network.remote_credit_headroom(self.credit_bank(ident),ident)
        return self.deposit_adapter(ident).credit_headroom(owner)

    def originate(self,state,firm,amount,rate_bps,term):
        ident=self._checked_deposit(state,"firm",firm)
        if self.cross_bank_credit:
            self.network.originate_remote(self.credit_bank(ident),f"loan:{state.next_loan_id}",ident,amount,
                rate_bps=rate_bps,maturity_step=state.step+term,step=state.step,reference="bank_loan_origination")
        else:
            self.deposit_adapter(ident).originate(f"loan:{state.next_loan_id}",ident,amount,
                rate_bps=rate_bps,maturity_step=state.step+term,step=state.step,reference="bank_loan_origination")
        self._sync(state,"firm",firm,ident)
        self._trace(state,"bank",0,"firm",firm,amount,"bank_loan_origination")

    def _loan_id(self,state,loan):
        if loan.lender_household!=-1 or self.firm_ids[loan.borrower_firm]!=loan.borrower_legal_id:
            raise ValueError("invalid deposit-funded loan identity")
        self._deposit_id(state,"firm",loan.borrower_firm)
        ident=f"loan:{loan.instrument_id}"
        row=self.ledger.position(ident)
        lender=self.credit_bank(f"firm:{loan.borrower_legal_id}")
        if (row["creditor"]!=lender or row["debtor"]!=f"f:{loan.borrower_legal_id}"
                or row["principal_minor"]!=loan.outstanding_cents or row["interest_minor"]!=loan.interest_cents
                or row["rate_bps"]!=loan.rate_bps or row["opened_step"]!=loan.opened_step
                or row["maturity_step"]!=loan.opened_step+loan.term_periods or row["status"]!="open"):
            raise ValueError("loan contract projection disagrees")
        return ident

    def repay(self,state,loan,amount):
        ident=self._loan_id(state,loan);firm=loan.borrower_firm
        deposit=self._checked_deposit(state,"firm",firm)
        if self.cross_bank_credit:self.network.service(ident,deposit,amount,component="principal",step=state.step,reference="bank_loan_repayment")
        else:self.loan_adapter(ident).repay(ident,deposit,amount,step=state.step,reference="bank_loan_repayment")
        self._sync(state,"firm",firm,deposit)
        self._trace(state,"firm",firm,"bank",0,amount,"bank_loan_repayment")

    def accrue(self,state,loan,amount):
        ident=self._loan_id(state,loan)
        self.loan_adapter(ident).accrue_interest(ident,amount,step=state.step,reference="interest_accrual")

    def pay_interest(self,state,loan,amount):
        ident=self._loan_id(state,loan);firm=loan.borrower_firm
        deposit=self._checked_deposit(state,"firm",firm)
        if self.cross_bank_credit:self.network.service(ident,deposit,amount,component="interest",step=state.step,reference="bank_interest_payment")
        else:self.loan_adapter(ident).pay_interest(ident,deposit,amount,step=state.step,reference="bank_interest_payment")
        self._sync(state,"firm",firm,deposit)
        self._trace(state,"firm",firm,"bank",0,amount,"bank_interest_payment")

    def write_off(self,state,loan,principal,interest):
        ident=self._loan_id(state,loan)
        self.loan_adapter(ident).write_off(ident,principal,interest,step=state.step,reference="loan_default")

    def audit(self,state):
        """Compare every projected deposit, legal borrower, reserve and claim."""
        from civitas.engine_funding import validate
        report=self.ledger.audit()
        if self.network is not None:self.network.audit()
        funding_count=validate(self,state)
        records=state.firm_registry.records
        last={r.slot:r.firm_id for r in records}
        if (len(self.firm_ids)!=len(state.firm_cash) or self.firm_ids!=tuple(last[i] for i in range(len(state.firm_cash)))
                or self.ledger.issuer(CURRENCY)!="issuer"):
            raise ValueError("deposit legal identity or issuer mismatch")
        if self.ledger.schema_version==3:
            enrolled=[(e.step,e.reference,e.opened[0].debtor) for e in self.ledger.events if e.kind=='firm_entity_registration']
            expected=[(r.opened_step,f"f:{r.firm_id}",self.firm_bank(r.slot)) for r in records if r.origin!='genesis']
            if enrolled!=expected:raise ValueError("deposit enrollment differs from legal registry")
            for r in records:
                if r.closed_step is not None and self.ledger.position(f"firm:{r.firm_id}")["principal_minor"]:
                    raise ValueError("closed legal firm retains deposits")
            self.configure_firm_slots(state)
        elif len(records)!=len(self.firm_ids):raise ValueError("legacy deposit registry cannot contain reentry")
        expected_deposits={"government:0":"treasury"}
        if state.foreign_cash is not None:expected_deposits["foreign:0"]="abroad"
        expected_deposits.update({f"{kind}:{i}":f"h:{i}" for kind in ("household","savings")
                                  for i in range(len(state.household_cash))})
        expected_deposits.update({f"firm:{r.firm_id}":f"f:{r.firm_id}" for r in records})
        positions=self.ledger.positions()
        actual_deposits={r["id"]:r["creditor"] for r in positions if r["kind"]=="deposit"
                         and r["debtor"] in (self.network.banks if self.network is not None else ("bank",)) and r["currency"]==CURRENCY and r["status"]=="open"}
        if actual_deposits!=expected_deposits:
            raise ValueError("deposit account registry mismatch")
        reserves=[r for r in positions if r["kind"]=="reserve"]
        if self.network is None:
            if len(reserves)!=1 or reserves[0]["id"]!="opening-reserve" or reserves[0]["creditor"]!="bank" or reserves[0]["debtor"]!="issuer":
                raise ValueError("unexpected single-bank reserve registry")
        else:
            count=len(self.network.banks)
            if set(self.network.banks)!={f"bank:{i}" for i in range(count)} or set(self.bank_owners)!=set(self.network.banks):
                raise ValueError("invalid multibank registry")
            if sorted(h for hs in self.bank_owners.values() for h in hs)!=list(self.owners):
                raise ValueError("multibank owner registry mismatch")
            for bank,hs in self.bank_owners.items():
                if not hs or list(hs)!=sorted(set(hs)) or any(h%count!=int(bank.split(":")[1]) for h in hs):
                    raise ValueError("invalid local bank owners")
            for ident in expected_deposits:
                k,i=ident.split(":")
                index=records[int(i)].slot if k=='firm' else int(i)
                expected=f"bank:{(index+int(k=='savings' and self.cross_bank_savings))%count}" if k not in ("government","foreign") else "bank:0" if k=="government" else f"bank:{count-1}"
                if self.ledger.position(ident)["debtor"]!=expected:raise ValueError("deposit bank assignment mismatch")
            self.bank_books()
            pending_households=set()
            for order in self.network.orders():
                h=order.source.split(":")[-1]
                if (not self.cross_bank_savings or order.source!=f"household:{h}" or not h.isdecimal()
                        or str(int(h))!=h or int(h)>=len(state.household_cash) or order.destination!=f"savings:{h}"
                        or order.reference!="savings_deposit" or order.id!=f"saving:{order.submitted_step}:{h}"
                        or order.submitted_step>state.step):
                    raise ValueError("unexpected engine clearing instruction")
            for order in self.network.pending():
                if order.source in pending_households:raise ValueError("duplicate pending household instruction")
                pending_households.add(order.source)
        allowed={"deposit","reserve","loan"}
        wallets=[];facility_count=0;bill_count=0
        if self.central_bank_enabled:
            allowed.update(("treasury_deposit","currency","bond"))
            wallets=[r for r in positions if r["kind"]=="currency"]
            permitted={f"notes:{h}":f"h:{h}" for h in range(len(state.household_cash))}
            if any(permitted.get(r["id"])!=r["creditor"] or r["debtor"]!="issuer" or r["status"]!="open" for r in wallets):
                raise ValueError("unexpected household currency registry")
            treasury=[r for r in positions if r["kind"]=="treasury_deposit"]
            if (len(treasury)!=1 or treasury[0]["id"]!="treasury:issuer"
                    or treasury[0]["creditor"]!="treasury" or treasury[0]["debtor"]!="issuer"
                    or treasury[0]["status"]!="open"):
                raise ValueError("issuer treasury registry mismatch")
            from civitas.central_bank_facility_period import validate_registry
            facility_count=validate_registry(self)
            from civitas.open_market_period import validate_registry as market_registry
            bill_count=market_registry(self)
            self.central_bank().statement()
        if (sum(r["principal_minor"] for r in reserves)!=state.bank.reserves
                or any(r["kind"] not in allowed or r["currency"]!=CURRENCY for r in positions)
                or len(positions)!=len(expected_deposits)+len(reserves)+state.next_loan_id+funding_count+int(self.central_bank_enabled)+len(wallets)+facility_count+bill_count):
            raise ValueError("unexpected monetary instrument or reserve registry")
        for kind,n in (("household",len(state.household_cash)),("savings",len(state.household_savings)),
                       ("firm",len(state.firm_cash)),("government",1),("foreign",int(state.foreign_cash is not None))):
            for idx in range(n):
                if kind=="firm" and not state.firm_active[idx]:
                    ident=f"firm:{self.firm_ids[idx]}"
                    if (state.firm_registry.active_ids[idx] is not None or state.firm_cash[idx]
                            or self.ledger.position(ident)["principal_minor"]):
                        raise ValueError("closed firm retains deposit projection")
                else:
                    self._checked_deposit(state,kind,idx)
        if (state.bank.reserves+sum(r["principal_minor"] for r in wallets)!=self.money()["base_minor"] or not state.bank.capitalized
                or state.bank.closed or tuple(state.bank.owners)!=self.owners
                or any(state.bank.deposits) or any(state.bank.requests)):
            raise ValueError("bank reserve or ownership projection disagrees")
        expected={self._loan_id(state,l) for l in state.loans}
        actual={p["id"] for p in self.ledger.positions() if p["kind"]=="loan" and p["id"].startswith("loan:") and p["status"]=="open"}
        if actual!=expected:
            raise ValueError("open loan registry projection disagrees")
        if self.money()["broad_minor"]!=sum(map(int,state.household_cash))+sum(map(int,state.household_savings))+sum(map(int,state.firm_cash))+sum(r["principal_minor"] for r in wallets):
            raise ValueError("broad deposit stock differs from domestic accounts")
        return report

    def allowances(self):
        return {int(row["id"].split(":")[1]):row["allowance_minor"] for row in self.ledger.positions()
                if row["kind"]=="loan" and row["id"].startswith("loan:") and row["status"]=="open"}

    def resolve_period(self,state,policy,flows,rounds=None):
        """End-of-period loss allocation under explicit synthetic policy."""
        from civitas.bank_resolution import resolve_bank, funded_protection
        if self.network is None:raise ValueError("multibank resolution requires a network")
        firm=[0]*len(state.firm_cash);government=0
        remaining=policy["protection_budget_minor"]
        def adjust(ident,delta):
            nonlocal government
            kind,idx=ident.split(":");idx=int(idx)
            if kind=="firm":idx=state.firm_registry.resolve(idx)
            if kind not in ("household","savings","firm","government"):raise ValueError("invalid resolution account")
            if self._projected(state,kind,idx)+delta!=self.ledger.position(ident)["principal_minor"]:
                raise ValueError("resolution projection differs")
            self._sync(state,kind,idx,ident)
            if kind in ("household","savings"):flows.household_cash_delta[idx]+=delta
            elif kind=="firm":firm[idx]+=delta
            else:government+=delta
        for _ in range(rounds or 1):
            for bank in sorted(self.network.banks):
                prior=self.funding_book()
                facilities=self.facility_book()
                result=resolve_bank(self.network,bank,protected_cap=policy["protected_cap_minor"],step=state.step)
                if result is None:continue
                extra={}
                if prior is not None:
                    cuts={}
                    for ident,loss in sorted(result["junior_debt"].items()):
                        old=prior["contracts"][ident]
                        interest=min(loss,old["interest"]);principal=loss-interest
                        cuts[ident]={"principal":principal,"interest":interest}
                        if self.ledger.position(ident)["status"]=="closed":del self.funding_state["schedule"][ident]
                    extra["funding_writeoffs"]=cuts
                elif result["junior_debt"]:raise AssertionError("unexpected interbank liability")
                if "issuer_debt" in result:
                    extra["issuer_writeoffs"]={}
                    for ident,loss in sorted(result["issuer_debt"].items()):
                        old=facilities[ident];interest=min(loss,old["interest"])
                        extra["issuer_writeoffs"][ident]={"principal":loss-interest,"interest":interest}
                state.bank_events.append({"kind":"bank_resolution","bank":bank,**result,**extra})
                losses={i:result["unprotected"].get(i,0)+result["protected"].get(i,0)
                        for i in sorted(set(result["unprotected"])|set(result["protected"]))}
                for ident,n in losses.items():adjust(ident,-n)
                flows.haircuts+=sum(losses.values())
                payer=self.ledger.position("government:0")["debtor"]
                if remaining and result["protected"] and payer!=bank and self.ledger.sector_book(payer,CURRENCY)["equity_minor"]>0:
                    payout=funded_protection(self.network,result["sequence"],"government:0",
                                                authorized_limit=remaining,step=state.step)
                    if payout["paid"]:
                        state.bank_events.append({"kind":"funded_deposit_protection","bank":bank,
                            "resolution_sequence":result["sequence"],**payout})
                        adjust("government:0",-payout["paid"])
                        for ident,n in sorted(payout["payouts"].items()):adjust(ident,n)
                        remaining-=payout["paid"]
            if not any(r["equity"]<0 for r in self.bank_books().values()):break
        return firm,government

    def provision_period(self,state,bps,marks=None):
        bounded(bps,"loan loss provision bps",0,10000)
        for loan in state.loans:
            ident=self._loan_id(state,loan)
            before=self.ledger.position(ident)["allowance_minor"]
            if marks is not None:
                from civitas.financial_network import mark_at
                haircut=mark_at(marks,state.step,loan.instrument_id,bps)
            else:haircut=bps
            target=loan.outstanding_cents*haircut//10000
            if target!=before:
                self.loan_adapter(ident).provision(ident,target,step=state.step,reference="period_loss_provision")
                state.bank_events.append(dict(kind="loan_provision",contract_id=loan.instrument_id,
                                              previous_minor=before,target_minor=target))

    def to_dict(self):
        from copy import deepcopy
        if self.network is not None:
            row={"schema_version":2,"firm_ids":list(self.firm_ids),"owners":list(self.owners),
                 "network":self.network.to_dict(),"bank_owners":{b:list(hs) for b,hs in sorted(self.bank_owners.items())}}
            if self.funding_state is not None:
                from copy import deepcopy
                row.update(schema_version=3,funding_state=deepcopy(self.funding_state))
            if self.policy_history is not None:row["policy_history"]=deepcopy(self.policy_history)
            return row
        return {"schema_version":1,"firm_ids":list(self.firm_ids),"owners":list(self.owners),
                "ledger":self.ledger.to_dict(),**({"policy_history":deepcopy(self.policy_history)} if self.policy_history is not None else {})}

    @classmethod
    def from_dict(cls,raw,scenario):
        if scenario.deposit_bank_count>1:
            from civitas.interbank_clearing import ClearingNetwork
            keys={"schema_version","firm_ids","owners","network","bank_owners"}
            version=3 if scenario.deposit_funding is not None else 2
            if version==3:keys.add("funding_state")
            if scenario.central_bank_rule is not None:keys.add("policy_history")
            if type(raw) is not dict or set(raw)!=keys or type(raw["schema_version"]) is not int or raw["schema_version"]!=version:
                raise ValueError("invalid multibank bridge checkpoint")
            for values in (raw["firm_ids"],raw["owners"],*raw["bank_owners"].values()):
                if type(values) is not list or any(type(v) is not int or v<0 for v in values) or len(set(values))!=len(values):
                    raise ValueError("invalid multibank identity registry")
            net=ClearingNetwork.from_dict(raw["network"])
            cfg=BankConfig.from_dict(scenario.banking)
            policy=CreditPolicy.from_scenario(scenario,cfg)
            if net.currency!=CURRENCY or set(net.banks)!={f"bank:{i}" for i in range(scenario.deposit_bank_count)} or any(p!=policy for p in net.policies.values()):
                raise ValueError("multibank checkpoint scenario mismatch")
            return cls(net.banks["bank:0"],tuple(raw["firm_ids"]),tuple(raw["owners"]),net,
                       {b:tuple(hs) for b,hs in raw["bank_owners"].items()},scenario.deposit_cross_bank_savings,raw.get("funding_state"),scenario.deposit_cross_bank_credit,scenario.central_bank_enabled,raw.get("policy_history"))
        if type(raw) is not dict or set(raw)!=({"schema_version","firm_ids","owners","ledger"}|({"policy_history"} if scenario.central_bank_rule is not None else set())) or type(raw["schema_version"]) is not int or raw["schema_version"]!=1:
            raise ValueError("invalid deposit bridge checkpoint")
        ids,owners=raw["firm_ids"],raw["owners"]
        for values in (ids,owners):
            if type(values) is not list or any(type(v) is not int or v<0 for v in values) or len(set(values))!=len(values):
                raise ValueError("invalid deposit identity registry")
        ledger=MonetaryLedger.from_dict(raw["ledger"])
        cfg=BankConfig.from_dict(scenario.banking)
        policy=CreditPolicy.from_scenario(scenario,cfg)
        return cls(SingleBankSettlement(ledger,"bank",CURRENCY,policy),tuple(ids),tuple(owners),central_bank_enabled=scenario.central_bank_enabled,policy_history=raw.get("policy_history"))

    def event_slice(self,start):
        return [event_record(event) for event in self.ledger.events[start:]]

    def shared_event_slice(self,start):
        """Cached read-only records for history audits (never modify them)."""
        return self.ledger.shared_records(start)
