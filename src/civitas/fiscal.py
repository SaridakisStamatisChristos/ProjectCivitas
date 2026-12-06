"""Fixed-base-currency treasury with dated household-held bonds."""
from __future__ import annotations
from dataclasses import dataclass
from copy import deepcopy
from civitas.numeric import checked_i64,I64_MAX

@dataclass(frozen=True)
class Issue:
    step:int
    cents:int
    term:int
    rate_bps:int

@dataclass(frozen=True)
class FiscalConfig:
    issues:tuple[Issue,...]
    savings_share_bps:int
    transfer_budget_cents:int
    recipient_fraction_bps:int
    @classmethod
    def from_dict(cls,raw):
        if type(raw) is not dict or set(raw)!=set(cls.__dataclass_fields__) or type(raw['issues']) is not list:
            raise ValueError("invalid fiscal schema")
        issues=[]
        for item in raw['issues']:
            if type(item) is not dict or set(item)!=set(Issue.__dataclass_fields__):
                raise ValueError("invalid bond issue")
            if any(type(x) is not int or not 0<=x<=I64_MAX for x in item.values()):
                raise ValueError("invalid issue quantity")
            i=Issue(**item)
            if not i.cents or not i.term or i.rate_bps>10000 or i.step+i.term>I64_MAX:
                raise ValueError("invalid bond maturity or rate")
            issues.append(i)
        if [i.step for i in issues]!=sorted({i.step for i in issues}):
            raise ValueError("issues must be unique and ordered by period")
        for key in ("savings_share_bps","recipient_fraction_bps"):
            if type(raw[key]) is not int or not 0<=raw[key]<=10000:raise ValueError("invalid fiscal fraction")
        b=raw["transfer_budget_cents"]
        if type(b) is not int or not 0<=b<=I64_MAX or (b and not raw["recipient_fraction_bps"]):
            raise ValueError("invalid fiscal transfer budget")
        return cls(tuple(issues),raw["savings_share_bps"],b,raw["recipient_fraction_bps"])

@dataclass
class Bond:
    id:int
    holder:int
    principal:int
    opened:int
    term:int
    rate_bps:int
    coupon:int=0
    remainder:int=0
    last_accrual:int=0

@dataclass
class FiscalState:
    next_id:int
    bonds:list[Bond]
    @classmethod
    def empty(cls):return cls(0,[])
    def to_dict(self):return {"next_id":self.next_id,"bonds":[dict(vars(b)) for b in self.bonds]}
    @classmethod
    def from_dict(cls,raw):
        if type(raw) is not dict or set(raw)!={"next_id","bonds"} or type(raw["bonds"]) is not list:
            raise ValueError("invalid fiscal state schema")
        if any(type(b) is not dict or set(b)!=set(Bond.__dataclass_fields__) for b in raw["bonds"]):
            raise ValueError("invalid bond state")
        return cls(raw["next_id"],[Bond(**b) for b in raw["bonds"]])
    def claims(self,n):
        values=[0]*n
        for b in self.bonds:values[b.holder]+=b.principal+b.coupon
        return values
    def principal(self):return sum(b.principal for b in self.bonds)
    def coupon(self):return sum(b.coupon for b in self.bonds)
    def validate(self,state,cfg):
        checked_i64(self.next_id,nonnegative=True,label="bond counter")
        if type(self.bonds) is not list:raise ValueError("invalid bond list")
        ids=[]
        for b in self.bonds:
            if not isinstance(b,Bond) or any(type(v) is not int for v in vars(b).values()):
                raise ValueError("invalid bond record")
            if not (0<=b.id<self.next_id and 0<=b.holder<len(state.household_cash) and
                0<b.principal<=I64_MAX and 0<=b.coupon<=I64_MAX and 0<=b.remainder<10000 and
                0<=b.opened<=state.step and 1<=b.term<=I64_MAX and 0<=b.rate_bps<=10000 and
                state.step-b.opened<=b.term and b.last_accrual==max(b.opened,state.step-1)):
                raise ValueError("invalid dated bond")
            matching=[i for i in cfg.issues if i.step==b.opened]
            if not matching or b.term!=matching[0].term or b.rate_bps!=matching[0].rate_bps or b.principal>matching[0].cents:
                raise ValueError("bond terms differ from authorized issue")
            ids.append(b.id)
        if ids!=sorted(set(ids)):raise ValueError("duplicate or unordered bond ID")
        for n in self.claims(len(state.household_cash)):checked_i64(n,nonnegative=True,label="bond claims")
        checked_i64(self.principal(),nonnegative=True,label="government principal")
        checked_i64(self.coupon(),nonnegative=True,label="government coupon liability")

@dataclass
class FiscalFlows:
    cash_delta:list[int]
    issued:int=0
    unfunded_issue:int=0
    coupon_accrued:int=0
    coupon_paid:int=0
    principal_paid:int=0
    principal_defaulted:int=0
    coupon_defaulted:int=0
    transfer_paid:int=0
    discarded_remainder:int=0
    @classmethod
    def empty(cls,n):return cls([0]*n)

def record(state,b,kind,**extra):
    if state.trace_enabled:state.fiscal_events.append(dict(kind=kind,bond_id=b.id,holder=b.holder,**extra))
def _allocate(bonds,amount,mature):
    result=[0]*len(bonds)
    for age in sorted({b.opened for b in bonds}):
        ix=[i for i,b in enumerate(bonds) if b.opened==age]
        weights=[bonds[i].coupon+(bonds[i].principal if mature else 0) for i in ix]
        total=sum(weights);pot=min(amount,total)
        if not total:continue
        qr=[divmod(pot*w,total) for w in weights]
        for j,i in enumerate(ix):result[i]=qr[j][0]
        for j in sorted(range(len(ix)),key=lambda j:(-qr[j][1],bonds[ix[j]].holder,bonds[ix[j]].id))[:pot-sum(q for q,r in qr)]:
            result[ix[j]]+=1
        amount-=pot
    return result

def start_period(state,cfg,flows):
    fs=state.fiscal
    for b in fs.bonds:
        if state.step<=b.opened:continue
        if b.last_accrual!=state.step-1:raise ValueError("coupon accrual skipped")
        n,r=divmod(b.principal*b.rate_bps+b.remainder,10000)
        b.coupon=checked_i64(b.coupon+n,nonnegative=True)
        b.remainder=r;b.last_accrual=state.step;flows.coupon_accrued+=n
        record(state,b,"coupon_accrual",cents=n,remainder=r)
    mature=[b for b in fs.bonds if state.step-b.opened>=b.term]
    current=[b for b in fs.bonds if state.step-b.opened<b.term]
    for group,final in ((mature,True),(current,False)):
        for b,n in zip(group,_allocate(group,state.gov_cash,final),strict=True):
            cp=min(n,b.coupon);pp=n-cp
            for kind,amount in (("coupon_payment",cp),("principal_payment",pp)):
                if amount:
                    state.transfer("government",0,"savings",b.holder,amount,"fiscal_"+kind)
                    flows.cash_delta[b.holder]+=amount;record(state,b,kind,cents=amount)
            b.coupon-=cp;b.principal-=pp;flows.coupon_paid+=cp;flows.principal_paid+=pp
            if final:
                if b.coupon:flows.coupon_defaulted+=b.coupon;record(state,b,"coupon_default",cents=b.coupon)
                if b.principal:flows.principal_defaulted+=b.principal;record(state,b,"principal_default",cents=b.principal)
                flows.discarded_remainder+=b.remainder
                record(state,b,"close",remainder=b.remainder)
    fs.bonds=current
    issue=next((i for i in cfg.issues if i.step==state.step),None)
    if issue is not None:
        remaining=issue.cents
        for h in state.active_households():
            h=int(h);cash=state.household_savings[h]
            n=min(remaining,int(cash)*cfg.savings_share_bps//10000,I64_MAX-state.gov_cash)
            if n:
                state.transfer("savings",h,"government",0,n,"fiscal_bond_issue")
                b=Bond(fs.next_id,h,n,state.step,issue.term,issue.rate_bps,last_accrual=state.step)
                fs.next_id=checked_i64(fs.next_id+1,nonnegative=True);fs.bonds.append(b)
                remaining-=n;flows.issued+=n;flows.cash_delta[h]-=n
                record(state,b,"issue",cents=n,term=b.term,rate_bps=b.rate_bps,opened=b.opened)
            if not remaining:break
        flows.unfunded_issue=remaining

def distribute(state,cfg,flows,household_transfers,household_income):
    from civitas.numeric import add_at
    budget=min(state.gov_cash,cfg.transfer_budget_cents)
    active=list(map(int,state.active_households()))
    n=len(active)
    if not budget or not n:return
    count=(n*cfg.recipient_fraction_bps+9999)//10000
    selected=sorted(active,key=lambda h:(int(state.household_cash[h]),h))[:count]
    q,r=divmod(budget,len(selected))
    for j,h in enumerate(selected):
        amount=q+int(j<r)
        if amount:
            state.transfer("government",0,"household",h,amount,"fiscal_transfer")
            flows.transfer_paid+=amount;add_at(household_transfers,h,amount);add_at(household_income,h,amount)
            if state.trace_enabled:state.fiscal_events.append(dict(kind="transfer",holder=h,cents=amount))

def metrics(state,flows,cfg):
    fs=state.fiscal
    return dict(government_bond_principal_cents=fs.principal(),government_coupon_payable_cents=fs.coupon(),
        household_bond_assets_cents=fs.principal()+fs.coupon(),
        fiscal_bond_issuance_cents=flows.issued,fiscal_unfunded_issuance_cents=flows.unfunded_issue,
        fiscal_coupon_accrued_cents=flows.coupon_accrued,fiscal_coupon_payment_cents=flows.coupon_paid,
        fiscal_principal_payment_cents=flows.principal_paid,fiscal_coupon_default_cents=flows.coupon_defaulted,
        fiscal_principal_default_cents=flows.principal_defaulted,fiscal_transfer_cents=flows.transfer_paid,
        fiscal_rounding_discarded_10000th_cents=flows.discarded_remainder,
        fiscal_budget_shortfall_cents=cfg.transfer_budget_cents-flows.transfer_paid,
        government_book_net_worth_cents=state.gov_cash-fs.principal()-fs.coupon(),
        fiscal_discrepancy_cents=0)
