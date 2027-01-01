"""Independent bank policy and balance replay using integer/rational entitlements."""
from copy import deepcopy
from fractions import Fraction

class BankAuditError(AssertionError):pass

def require(ok,msg):
    if not ok:raise BankAuditError(msg)

class Replay:
    def __init__(self,book,scenario,active=None):
        self.data=deepcopy(book.bank);self.raw=scenario.banking;self.step=book.step
        self.households=list(book.household_cash)
        self.active=list(range(len(self.households))) if active is None else list(map(int,active))
        self.events=[]
        self.flows=dict(capital=0,deposits=0,withdrawals=0,requests=0,haircuts=0,distributions=0)
    def record(self,kind,**kw):self.events.append(dict(kind=kind,**kw))
    def apply(self,tx):
        n=tx["cents"]
        if tx["source"]=="household":self.households[tx["source_id"]]-=n
        if tx["destination"]=="household":self.households[tx["destination_id"]]+=n
        if tx["source"]=="bank":self.data["reserves"]-=n
        if tx["destination"]=="bank":self.data["reserves"]+=n
        require(self.data["reserves"]>=0,"bank reserve overdraft")
    def principal(self,contracts):return sum(x[2] for x in contracts if x[0]==-1)
    def interest(self,contracts):return sum(x[9] for x in contracts if x[0]==-1)
    def equity(self,contracts):return self.data["reserves"]+self.principal(contracts)+self.interest(contracts)-sum(self.data["deposits"])
    def draining(self):return self.raw.get("wind_down_step") is not None and self.step>=self.raw["wind_down_step"]
    def capacity(self,contracts):
        d=self.data;c=self.raw
        if not d["capitalized"] or d["closed"] or self.draining():return 0
        eq=self.equity(contracts)
        if eq<=0:return 0
        need=Fraction(sum(d["deposits"])*c["reserve_bps"],10000)
        floor=-(-need.numerator//need.denominator)
        amount=max(0,d["reserves"]-floor)
        if c["capital_bps"]:amount=min(amount,max(0,int(Fraction(eq*10000,c["capital_bps"]))-self.principal(contracts)))
        return amount
    def start(self,expect):
        d=self.data;c=self.raw
        if d["closed"]:return
        if not d["capitalized"]:
            order=sorted(self.active,key=lambda h:(-self.households[h],h))
            owners=sorted(order[:c["owner_count"]])
            q,r=divmod(c["initial_capital_cents"],len(owners))
            for i,h in enumerate(owners):
                n=q+int(i<r)
                expect("household",h,"bank",0,n,"bank_capital_contribution")
                self.record("capital_contribution",household=h,cents=n);self.flows["capital"]+=n
            d["owners"]=owners;d["capitalized"]=True
        shock=self.step==c.get("withdrawal_shock_step")
        rate=10000 if self.draining() else c.get("withdrawal_shock_bps",10000) if shock else c["withdrawal_share_bps"]
        for h,n in enumerate(d["deposits"]):
            q=int(Fraction((n-d["requests"][h])*rate,10000))
            if q:
                d["requests"][h]+=q;self.flows["requests"]+=q;self.record("withdrawal_request",household=h,cents=q)
        requested=[bool(x) for x in d["requests"]]
        for h,r in enumerate(d["requests"]):
            q=min(r,d["reserves"],2**63-1-self.households[h])
            if q:
                expect("bank",0,"household",h,q,"bank_withdrawal")
                d["requests"][h]-=q;d["deposits"][h]-=q;self.flows["withdrawals"]+=q
                self.record("withdrawal",household=h,cents=q)
        if not(self.draining() or shock):
            total_deposits=sum(d['deposits'])
            for h in self.active:
                cash=self.households[h]
                if requested[h]:continue
                q=min(int(Fraction(cash*c["deposit_share_bps"],10000)),2**63-1-d["reserves"],2**63-1-total_deposits)
                if q:
                    expect("household",h,"bank",0,q,"bank_deposit");d["deposits"][h]+=q;total_deposits+=q
                    self.flows["deposits"]+=q;self.record("deposit",household=h,cents=q)
    def resolve(self,contracts,stage):
        d=self.data;loss=max(0,-self.equity(contracts))
        if not loss:return
        total=sum(d["deposits"])
        require(loss<=total,"insufficient deposit claims for resolution")
        exact=[Fraction(loss*n,total) for n in d["deposits"]]
        cut=[int(n) for n in exact]
        order=sorted(range(len(cut)),key=lambda h:(cut[h]-exact[h],h))
        for h in order[:loss-sum(cut)]:cut[h]+=1
        for h,n in enumerate(cut):
            if n:
                d["deposits"][h]-=n;d["requests"][h]=min(d["requests"][h],d["deposits"][h])
                self.flows["haircuts"]+=n;self.record("deposit_haircut",household=h,cents=n,stage=stage)
        require(self.equity(contracts)==0,"bank resolution did not reconcile")
    def finish(self,contracts,expect,closing,period):
        self.resolve(contracts,"closing")
        d=self.data;c=self.raw
        if self.draining() and not d["closed"] and not sum(d["deposits"]) and not self.principal(contracts) and not self.interest(contracts):
            q,r=divmod(d["reserves"],len(d["owners"]))
            for i,h in enumerate(d["owners"]):
                n=q+int(i<r)
                if n:
                    expect("bank",0,"household",h,n,"bank_distribution")
                    self.flows["distributions"]+=n;self.record("distribution",household=h,cents=n)
            d["closed"]=True;d["owners"]=[];self.record("close")
        require(d==closing.bank.to_dict(),"bank book differs from independent replay")
        require(self.events==period.bank_transactions,"bank event stream differs")
        principal=self.principal(contracts);interest=self.interest(contracts);equity=self.equity(contracts)
        dep=sum(d["deposits"])
        expected=dict(bank_reserves_cents=d["reserves"],bank_deposit_liabilities_cents=dep,
            household_deposit_assets_cents=dep,bank_loan_assets_cents=principal,bank_interest_assets_cents=interest,
            bank_book_equity_cents=equity,bank_capital_contributions_cents=self.flows["capital"],
            bank_deposits_cents=self.flows["deposits"],bank_withdrawals_cents=self.flows["withdrawals"],
            bank_withdrawal_requests_cents=self.flows["requests"],bank_pending_withdrawals_cents=sum(d["requests"]),
            bank_deposit_haircuts_cents=self.flows["haircuts"],bank_distributions_cents=self.flows["distributions"],
            bank_closed=int(d["closed"]),bank_reserve_shortfall_cents=max(0,(dep*c["reserve_bps"]+9999)//10000-d["reserves"]),
            bank_capital_shortfall_cents=max(0,(principal*c["capital_bps"]+9999)//10000-equity),bank_discrepancy_cents=0)
        require(all(period.metrics.get(k)==v for k,v in expected.items()),"bank metrics differ")


class DepositReplay:
    """Independent single-bank deposit stock, capital and liquidity oracle."""
    def __init__(self,book,scenario,active=None):
        self.data=deepcopy(book.bank)
        self.raw=scenario.banking
        self.deposits=sum(book.household_cash)+sum(book.household_savings)+sum(book.firm_cash)+book.government_cash+sum(book.foreign)
        self.households=sum(book.household_cash)+sum(book.household_savings)
        self.allowances=dict(book.loan_allowances)
        self.provision_bps=scenario.loan_loss_provision_bps
        self.haircuts=0
        self.scenario=scenario
        self.opening_book=book
        self.facilities=deepcopy(book.issuer_facilities or {})
        self.bills=deepcopy(book.market_bills or {})

    def bill_assets(self,bank=None):
        return sum(r["face"]+r.get("interest",0) for r in self.bills.values() if r["holder"].startswith("bank") and (bank is None or r["holder"]==bank))

    def facility_debt(self,bank=None):
        return sum(r["principal"]+r["interest"] for r in self.facilities.values() if bank is None or r["bank"]==bank)

    def start(self,expect):
        require(self.data["capitalized"] and not self.data["closed"],"invalid opening deposit bank")

    def apply(self,tx):
        n=tx["cents"];reason=tx["reason"]
        if reason in ("bank_loan_origination","bank_demand_interest","bank_savings_interest","bank_owner_dividend"):self.deposits+=n
        elif reason in ("bank_loan_repayment","bank_interest_payment"):self.deposits-=n
        else:require("bank" not in (tx["source"],tx["destination"]),"unexpected reserve transfer")
        if tx["source"] in ("household","savings"):self.households-=n
        if tx["destination"] in ("household","savings"):self.households+=n
        require(self.deposits>=0 and self.households>=0,"negative deposit aggregate")

    def principal(self,contracts):return sum(x[2] for x in contracts if x[0]==-1)
    def interest(self,contracts):return sum(x[9] for x in contracts if x[0]==-1)
    def equity(self,contracts):return self.data["reserves"]+self.principal(contracts)+self.interest(contracts)-self.deposits-sum(self.allowances.values())-self.facility_debt()+self.bill_assets()

    def raw_cross_savings(self):return False

    def principal_reduced(self,contract,paid,default=False):
        ident=contract[5]
        prior=self.allowances.get(ident,0)
        # contract already holds the remaining principal.
        self.allowances[ident]=prior-min(prior,paid) if default else min(prior,contract[2])
        if not contract[2]:self.allowances.pop(ident,None)

    def _weight(self,firm):
        raw=self.scenario.deposit_prudential
        return raw["sector_risk_weights_bps"][firm//self.scenario.firms_per_sector] if raw else 10000

    def _risk_capacity(self,contracts,firm,equity,reserves,deposits,interbank_assets=0):
        if equity<=0:return 0
        raw=self.scenario.deposit_prudential
        capital=self.raw["capital_bps"];ratio=self.raw["reserve_bps"]
        buffer=raw["reserve_buffer_minor"] if raw else 0
        concentration=raw["concentration_equity_bps"] if raw else None
        exposure=sum(x[2]*self._weight(x[1]) for x in contracts)+interbank_assets*10000
        own=sum(x[2] for x in contracts if x[1]==firm)
        bound=2**63-1
        if capital:
            # Independent rational oracle, with floor only after dividing by borrower risk.
            budget=Fraction(equity*100000000,capital)-exposure
            bound=min(bound,budget//self._weight(firm))
        if ratio:bound=min(bound,Fraction((reserves-buffer)*10000,ratio)//1-deposits)
        elif reserves<buffer:bound=0
        if concentration is not None:bound=min(bound,equity*concentration//10000-own)
        return max(0,bound)

    def capacity(self,contracts,firm=None):
        eq=self.equity(contracts)
        if self.scenario.deposit_prudential is not None:
            require(firm is not None,"risk policy needs borrower identity")
            return self._risk_capacity(contracts,firm,eq,self.data["reserves"],self.deposits)
        if eq<=0:return 0
        capital=self.raw["capital_bps"];reserve=self.raw["reserve_bps"]
        bound=2**63-1
        if capital:bound=min(bound,int(Fraction(eq*10000,capital))-self.principal(contracts))
        if reserve:bound=min(bound,int(Fraction(self.data["reserves"]*10000,reserve))-self.deposits)
        return max(0,bound)

    def resolve(self,contracts,stage):
        # Resolution is deferred; genuine negative equity is retained.
        pass

    def finish(self,contracts,expect,closing,period):
        expected_events=[]
        targets={}
        for x in contracts:
            ident=x[5];prior=self.allowances.get(ident,0)
            marks=[r for r in self.scenario.loan_valuation_marks or [] if r["loan_id"]==ident and r["step"]<=self.opening_book.step]
            haircut=max(marks,key=lambda r:r["step"])["haircut_bps"] if marks else self.provision_bps
            target=x[2]*haircut//10000
            if prior!=target:expected_events.append(dict(kind="loan_provision",contract_id=ident,previous_minor=prior,target_minor=target))
            targets[ident]=target
        actual=([e for e in period.bank_transactions if e["kind"]=="loan_provision"]
                if self.raw_cross_savings() or self.scenario.deposit_resolution is not None or self.scenario.deposit_funding is not None else period.bank_transactions)
        require(actual==expected_events,"loan loss provision trace differs")
        self.allowances=targets
        require(self.allowances==closing.deposit_bridge.allowances(),"loan loss allowance differs from independent replay")
        self.resolve_closing(contracts,period)
        if self.scenario.central_bank_enabled:
            from civitas.central_bank_period import audit_banks
            audit_banks(self,period,contracts)
            require(self.facilities==closing.deposit_bridge.facility_book(),"issuer facility book differs from replay")
            require(self.bills==closing.deposit_bridge.market_book(),"market security book differs from replay")
        require(self.data==closing.bank.to_dict(),"deposit bank reserve/owner state changed")
        eq=self.equity(contracts);principal=self.principal(contracts);interest=self.interest(contracts)
        dep=self.deposits;c=self.raw
        expected=dict(bank_reserves_cents=self.data["reserves"],bank_deposit_liabilities_cents=dep,
            household_deposit_assets_cents=self.households,bank_loan_assets_cents=principal,
            bank_interest_assets_cents=interest,bank_book_equity_cents=eq,
            bank_capital_contributions_cents=0,bank_deposits_cents=0,bank_withdrawals_cents=0,
            bank_withdrawal_requests_cents=0,bank_pending_withdrawals_cents=0,
            bank_deposit_haircuts_cents=self.haircuts,bank_distributions_cents=0,bank_closed=0,
            bank_reserve_shortfall_cents=max(0,(dep*c["reserve_bps"]+9999)//10000-self.data["reserves"]),
            bank_capital_shortfall_cents=max(0,(principal*c["capital_bps"]+9999)//10000-eq),
            bank_discrepancy_cents=0,bank_insolvent=int(eq<0),bank_loan_loss_allowance_cents=sum(self.allowances.values()))
        require(all(period.metrics.get(k)==v for k,v in expected.items()),"deposit bank metrics differ")
        require(dep==sum(map(int,closing.household_cash))+sum(map(int,closing.household_savings))+sum(map(int,closing.firm_cash))+closing.gov_cash+(closing.foreign_cash or 0),
                "deposit stock differs from independent bank replay")
        if self.scenario.deposit_prudential is not None and not isinstance(self,MultiDepositReplay):
            self._verify_risk({"bank":(contracts,self.data["reserves"],dep,eq)},period)

    def resolve_closing(self,contracts,period):pass

    def _verify_risk(self,banks,period):
        raw=self.scenario.deposit_prudential
        expected={}
        for b,(loans,reserves,deposits,eq) in banks.items():
            weighted=sum(x[2]*self._weight(x[1]) for x in loans)
            if getattr(self,"funding",None) is not None:
                weighted+=sum(x["principal"]*10000 for x in self.funding["contracts"].values() if x["lender"]==b)
            capital=-(-weighted*self.raw["capital_bps"]//100000000)
            liquid=-(-deposits*self.raw["reserve_bps"]//10000)+raw["reserve_buffer_minor"]
            borrower={}
            for x in loans:borrower[f"f:{x[4]}"]=borrower.get(f"f:{x[4]}",0)+x[2]
            if getattr(self,"funding",None) is not None:
                for x in self.funding["contracts"].values():
                    if x["lender"]==b:borrower[x["borrower"]]=borrower.get(x["borrower"],0)+x["principal"]
            limit=None if raw["concentration_equity_bps"] is None else max(0,eq)*raw["concentration_equity_bps"]//10000
            due=sum(max(0,x[6]*min(max(0,self.opening_book.step-x[3]),x[7])//x[7]-(x[6]-x[2])) for x in loans)
            expected[b]={"weighted_exposure_10000th_minor":weighted,"capital_required_minor":capital,
                "capital_shortfall_minor":max(0,capital-eq),"liquidity_required_minor":liquid,
                "liquidity_shortfall_minor":max(0,liquid-reserves),
                "largest_borrower_exposure_minor":max(borrower.values(),default=0),
                "concentration_limit_minor":limit,
                "concentration_excess_minor":sum(max(0,v-limit) for v in borrower.values()) if limit is not None else 0,
                "delinquent_principal_minor":due,"unpaid_interest_minor":sum(x[9] for x in loans)}
        require(expected==period.metrics.get("bank_prudential_books"),"prudential book differs from independent oracle")


class MultiDepositReplay(DepositReplay):
    """Independent per-bank reserve, deposit and credit replay.

    No production settlement calls or pooled capacity. Accounts are assigned by
    stable IDs, and current firm loans stay with the firm's assigned bank.
    """
    def __init__(self,book,scenario,active=None):
        super().__init__(book,scenario,active)
        self.count=scenario.deposit_bank_count
        self.scenario=scenario
        self.opening_book=book
        self.rows=deepcopy(book.deposit_banks)
        self.funding=deepcopy(book.deposit_funding_book)
        self.reserve={b:r["reserves"] for b,r in self.rows.items()}
        self.local={b:0 for b in self.rows}
        self.accounts={} if scenario.deposit_resolution is not None else None
        for kind,values in (("household",book.household_cash),("savings",book.household_savings),
                            ("firm",book.firm_cash),("government",(book.government_cash,)),("foreign",book.foreign)):
            for i,v in enumerate(values):
                self.local[self.bank_for(kind,i)]+=v
                if self.accounts is not None:self.accounts[f"{kind}:{i}"]=v
        require(all(self.local[b]==r["deposits"] for b,r in self.rows.items()),"opening local deposits differ")
        require(sum(self.reserve.values())==self.data["reserves"],"opening reserve aggregate differs")
        self.contract_bank={}
        self.firm_ids=tuple(range(len(book.firm_cash)))

    def bind_firm_ids(self,ids):
        self.firm_ids=tuple(ids)
        if self.accounts is not None:
            old={i:self.accounts.pop(f"firm:{i}") for i in range(len(ids))}
            for i,ident in enumerate(ids):
                if ident is not None:self.accounts[f"firm:{ident}"]=old[i]
                else:require(not old[i],"vacant slot has deposits")

    def bank_for_account(self,ident):
        k,i=ident.split(":");i=int(i)
        return self.bank_for(k,self.firm_ids.index(i) if k=='firm' else i)

    def bank_for(self,kind,idx):
        require(kind in ("household","savings","firm","government","foreign"),"unknown account type")
        if kind=="foreign":return f"bank:{self.count-1}"
        return f"bank:{0 if kind=='government' else (idx+int(kind=='savings' and self.scenario.deposit_cross_bank_savings))%self.count}"

    def lender_for(self,firm):
        return f"bank:{(firm+int(self.scenario.deposit_cross_bank_credit))%self.count}"

    def transfer_reserves(self,source,destination,n):
        if source!=destination:
            require(self.reserve[source]>=n,"cross-bank credit settlement exceeds reserves")
            self.reserve[source]-=n;self.reserve[destination]+=n

    def apply(self,tx):
        n=tx["cents"];reason=tx["reason"]
        if self.accounts is not None:
            for side,sign in (("source",-1),("destination",1)):
                k=tx[side]
                if k!="bank":
                    idx=tx[side+'_id'];ident=f"{k}:{self.firm_ids[idx] if k=='firm' else idx}"
                    self.accounts[ident]+=sign*n
                    require(self.accounts[ident]>=0,"negative deposit during resolution replay")
        if reason=="bank_loan_origination":
            f=tx["destination_id"];bank=self.bank_for("firm",f)
            self.transfer_reserves(self.lender_for(f),bank,n)
            self.local[bank]+=n
        elif reason in ("bank_demand_interest","bank_savings_interest","bank_owner_dividend"):
            self.local[self.bank_for(tx["destination"],tx["destination_id"])]+=n
        elif reason in ("bank_loan_repayment","bank_interest_payment"):
            f=tx["source_id"];bank=self.bank_for("firm",f)
            self.transfer_reserves(bank,self.lender_for(f),n)
            self.local[bank]-=n
        else:
            a=self.bank_for(tx["source"],tx["source_id"])
            b=self.bank_for(tx["destination"],tx["destination_id"])
            if a!=b:
                require(self.reserve[a]>=n,"cross-bank payment exceeds payer reserves")
                self.reserve[a]-=n;self.reserve[b]+=n
                self.local[a]-=n;self.local[b]+=n
        require(min(self.local.values())>=0,"negative bank deposit stock")
        super().apply(tx)

    def capacity(self,contracts,firm):
        bank=self.lender_for(firm)
        loans=[x for x in contracts if self.lender_for(x[1])==bank]
        principal=sum(x[2] for x in loans)
        from civitas.funding_audit import net_value,net_book
        equity=self.reserve[bank]+principal+sum(x[9] for x in loans)-self.local[bank]-sum(self.allowances.get(x[5],0) for x in loans)+net_value(self.funding,bank)-self.facility_debt(bank)+self.bill_assets(bank)
        inter=net_book(self.funding,bank)["interbank_assets"]
        if self.scenario.deposit_prudential is not None or self.funding is not None or self.scenario.deposit_cross_bank_credit:
            cap=self._risk_capacity(loans,firm,equity,self.reserve[bank],self.local[bank],inter)
            if self.scenario.deposit_cross_bank_credit:
                raw=self.scenario.deposit_prudential
                buffer=raw["reserve_buffer_minor"] if raw else 0
                surplus=self.reserve[bank]-(-(-self.local[bank]*self.raw["reserve_bps"]//10000))-buffer
                cap=max(0,min(cap,surplus))
            return cap
        if equity<=0:return 0
        capital=self.raw["capital_bps"];ratio=self.raw["reserve_bps"]
        bound=2**63-1
        if capital:bound=min(bound,equity*10000//capital-principal)
        if ratio:bound=min(bound,self.reserve[bank]*10000//ratio-self.local[bank])
        return max(0,bound)

    def raw_cross_savings(self):return self.scenario.deposit_cross_bank_savings

    def resolve_closing(self,contracts,period):
        from civitas.funding_audit import audit_funding
        from civitas.resolution_audit import audit_resolution
        audit_funding(self,contracts,period)
        audit_resolution(self,contracts,period)

    def finish(self,contracts,expect,closing,period):
        if self.raw_cross_savings():
            from civitas.savings_queue_audit import audit_queue
            audit_queue(self.opening_book,self.scenario,closing,period)
        super().finish(contracts,expect,closing,period)
        from civitas.funding_audit import net_book,net_value,audit_funding_close
        audit_funding_close(self,closing,period)
        expected={}
        for b,row in self.rows.items():
            loans=[x for x in contracts if self.lender_for(x[1])==b]
            principal=sum(x[2] for x in loans);interest=sum(x[9] for x in loans)
            loss=sum(self.allowances.get(x[5],0) for x in loans)
            expected[b]={"reserves":self.reserve[b],"deposits":self.local[b],
                         "principal":principal,"interest":interest,"allowance":loss,
                         "equity":self.reserve[b]+principal+interest-loss-self.local[b]+net_value(self.funding,b)-self.facility_debt(b)+self.bill_assets(b),
                         "owners":row["owners"],
                         **(net_book(self.funding,b) if self.funding is not None else {}),
                         **({"central_bank_debt":self.facility_debt(b)} if self.facility_debt(b) else {}),
                         **({"treasury_bill_assets":self.bill_assets(b)} if self.bill_assets(b) else {})}
        require(expected==closing.deposit_bridge.bank_books(),"individual bank books differ from independent replay")
        require(expected==period.metrics.get("commercial_bank_books"),"individual bank observation differs")
        require(sum(r["reserves"] for r in expected.values())==self.data["reserves"],"reserve stock changed")
        require(period.metrics.get("bank_insolvent_count")==sum(r["equity"]<0 for r in expected.values()),"individual insolvency count differs")
        if self.scenario.deposit_prudential is not None:
            self._verify_risk({b:([x for x in contracts if self.lender_for(x[1])==b],
                 r["reserves"],r["deposits"],r["equity"]) for b,r in expected.items()},period)
