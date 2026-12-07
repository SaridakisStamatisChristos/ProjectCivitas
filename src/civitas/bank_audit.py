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
        self.deposits=sum(book.household_cash)+sum(book.household_savings)+sum(book.firm_cash)+book.government_cash
        self.households=sum(book.household_cash)+sum(book.household_savings)
        self.allowances=dict(book.loan_allowances)
        self.provision_bps=scenario.loan_loss_provision_bps

    def start(self,expect):
        require(self.data["capitalized"] and not self.data["closed"],"invalid opening deposit bank")

    def apply(self,tx):
        n=tx["cents"];reason=tx["reason"]
        if reason=="bank_loan_origination":self.deposits+=n
        elif reason in ("bank_loan_repayment","bank_interest_payment"):self.deposits-=n
        else:require("bank" not in (tx["source"],tx["destination"]),"unexpected reserve transfer")
        if tx["source"] in ("household","savings"):self.households-=n
        if tx["destination"] in ("household","savings"):self.households+=n
        require(self.deposits>=0 and self.households>=0,"negative deposit aggregate")

    def principal(self,contracts):return sum(x[2] for x in contracts if x[0]==-1)
    def interest(self,contracts):return sum(x[9] for x in contracts if x[0]==-1)
    def equity(self,contracts):return self.data["reserves"]+self.principal(contracts)+self.interest(contracts)-self.deposits-sum(self.allowances.values())

    def raw_cross_savings(self):return False

    def principal_reduced(self,contract,paid,default=False):
        ident=contract[5]
        prior=self.allowances.get(ident,0)
        # contract already holds the remaining principal.
        self.allowances[ident]=prior-min(prior,paid) if default else min(prior,contract[2])
        if not contract[2]:self.allowances.pop(ident,None)

    def capacity(self,contracts):
        eq=self.equity(contracts)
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
        require(self.data==closing.bank.to_dict(),"deposit bank reserve/owner state changed")
        expected_events=[]
        targets={}
        for x in contracts:
            ident=x[5];prior=self.allowances.get(ident,0);target=x[2]*self.provision_bps//10000
            if prior!=target:expected_events.append(dict(kind="loan_provision",contract_id=ident,previous_minor=prior,target_minor=target))
            targets[ident]=target
        actual=([e for e in period.bank_transactions if e["kind"]=="loan_provision"]
                if self.raw_cross_savings() else period.bank_transactions)
        require(actual==expected_events,"loan loss provision trace differs")
        self.allowances=targets
        require(self.allowances==closing.deposit_bridge.allowances(),"loan loss allowance differs from independent replay")
        eq=self.equity(contracts);principal=self.principal(contracts);interest=self.interest(contracts)
        dep=self.deposits;c=self.raw
        expected=dict(bank_reserves_cents=self.data["reserves"],bank_deposit_liabilities_cents=dep,
            household_deposit_assets_cents=self.households,bank_loan_assets_cents=principal,
            bank_interest_assets_cents=interest,bank_book_equity_cents=eq,
            bank_capital_contributions_cents=0,bank_deposits_cents=0,bank_withdrawals_cents=0,
            bank_withdrawal_requests_cents=0,bank_pending_withdrawals_cents=0,
            bank_deposit_haircuts_cents=0,bank_distributions_cents=0,bank_closed=0,
            bank_reserve_shortfall_cents=max(0,(dep*c["reserve_bps"]+9999)//10000-self.data["reserves"]),
            bank_capital_shortfall_cents=max(0,(principal*c["capital_bps"]+9999)//10000-eq),
            bank_discrepancy_cents=0,bank_insolvent=int(eq<0),bank_loan_loss_allowance_cents=sum(self.allowances.values()))
        require(all(period.metrics.get(k)==v for k,v in expected.items()),"deposit bank metrics differ")
        require(dep==sum(map(int,closing.household_cash))+sum(map(int,closing.household_savings))+sum(map(int,closing.firm_cash))+closing.gov_cash,
                "deposit stock differs from independent bank replay")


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
        self.reserve={b:r["reserves"] for b,r in self.rows.items()}
        self.local={b:0 for b in self.rows}
        for kind,values in (("household",book.household_cash),("savings",book.household_savings),
                            ("firm",book.firm_cash),("government",(book.government_cash,))):
            for i,v in enumerate(values):self.local[self.bank_for(kind,i)]+=v
        require(all(self.local[b]==r["deposits"] for b,r in self.rows.items()),"opening local deposits differ")
        require(sum(self.reserve.values())==self.data["reserves"],"opening reserve aggregate differs")
        self.contract_bank={}

    def bank_for(self,kind,idx):
        require(kind in ("household","savings","firm","government"),"unknown account type")
        return f"bank:{0 if kind=='government' else (idx+int(kind=='savings' and self.scenario.deposit_cross_bank_savings))%self.count}"

    def apply(self,tx):
        n=tx["cents"];reason=tx["reason"]
        if reason=="bank_loan_origination":
            self.local[self.bank_for("firm",tx["destination_id"])]+=n
        elif reason in ("bank_loan_repayment","bank_interest_payment"):
            self.local[self.bank_for("firm",tx["source_id"]) ]-=n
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
        bank=self.bank_for("firm",firm)
        loans=[x for x in contracts if self.bank_for("firm",x[1])==bank]
        principal=sum(x[2] for x in loans)
        equity=self.reserve[bank]+principal+sum(x[9] for x in loans)-self.local[bank]-sum(self.allowances.get(x[5],0) for x in loans)
        if equity<=0:return 0
        capital=self.raw["capital_bps"];ratio=self.raw["reserve_bps"]
        bound=2**63-1
        if capital:bound=min(bound,equity*10000//capital-principal)
        if ratio:bound=min(bound,self.reserve[bank]*10000//ratio-self.local[bank])
        return max(0,bound)

    def raw_cross_savings(self):return self.scenario.deposit_cross_bank_savings

    def finish(self,contracts,expect,closing,period):
        if self.raw_cross_savings():
            from civitas.savings_queue_audit import audit_queue
            audit_queue(self.opening_book,self.scenario,closing,period)
        super().finish(contracts,expect,closing,period)
        expected={}
        for b,row in self.rows.items():
            loans=[x for x in contracts if self.bank_for("firm",x[1])==b]
            principal=sum(x[2] for x in loans);interest=sum(x[9] for x in loans)
            loss=sum(self.allowances.get(x[5],0) for x in loans)
            expected[b]={"reserves":self.reserve[b],"deposits":self.local[b],
                         "principal":principal,"interest":interest,"allowance":loss,
                         "equity":self.reserve[b]+principal+interest-loss-self.local[b],
                         "owners":row["owners"]}
        require(expected==closing.deposit_bridge.bank_books(),"individual bank books differ from independent replay")
        require(expected==period.metrics.get("commercial_bank_books"),"individual bank observation differs")
        require(sum(r["reserves"] for r in expected.values())==self.data["reserves"],"reserve stock changed")
        require(period.metrics.get("bank_insolvent_count")==sum(r["equity"]<0 for r in expected.values()),"individual insolvency count differs")
