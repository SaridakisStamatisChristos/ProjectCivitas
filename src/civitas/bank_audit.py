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
