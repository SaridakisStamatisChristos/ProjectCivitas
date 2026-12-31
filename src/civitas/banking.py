"""Single cash-funded bank, with explicit deposits, reserve cash and ownership.

The bank lends existing reserve currency. Deposits are matched redeemable
claims, not currency held a second time. No central bank or implicit bailout.
"""
from __future__ import annotations
from dataclasses import dataclass
from copy import deepcopy
from civitas.numeric import checked_i64,I64_MAX

@dataclass(frozen=True)
class BankConfig:
    initial_capital_cents:int
    owner_count:int
    deposit_share_bps:int
    withdrawal_share_bps:int
    reserve_bps:int
    capital_bps:int
    withdrawal_shock_step:int|None=None
    withdrawal_shock_bps:int=10000
    wind_down_step:int|None=None

    @classmethod
    def from_dict(cls,raw):
        if type(raw) is not dict or set(raw)-set(cls.__dataclass_fields__):
            raise ValueError("invalid bank configuration")
        try:c=cls(**raw)
        except TypeError as e:raise ValueError("missing bank configuration") from e
        for n in ("initial_capital_cents","owner_count","deposit_share_bps","withdrawal_share_bps","reserve_bps","capital_bps","withdrawal_shock_bps"):
            v=getattr(c,n)
            if type(v) is not int or v<0 or v>I64_MAX:raise ValueError("invalid bank parameter "+n)
        if not 1<=c.owner_count<=c.initial_capital_cents or any(getattr(c,n)>10000 for n in ("deposit_share_bps","withdrawal_share_bps","reserve_bps","capital_bps","withdrawal_shock_bps")):
            raise ValueError("invalid bank capital or ratio")
        for step in (c.withdrawal_shock_step,c.wind_down_step):
            if step is not None and (type(step) is not int or not 0<=step<=I64_MAX):raise ValueError("invalid bank schedule")
        return c

@dataclass
class BankState:
    reserves:int
    deposits:list[int]
    requests:list[int]
    owners:list[int]
    capitalized:bool=False
    closed:bool=False

    @classmethod
    def empty(cls,households):
        return cls(0,[0]*households,[0]*households,[])
    def to_dict(self):return deepcopy(vars(self))
    @classmethod
    def from_dict(cls,raw):
        if type(raw) is not dict or set(raw)!=set(cls.__dataclass_fields__):raise ValueError("invalid bank checkpoint")
        return cls(**deepcopy(raw))
    def principal(self,state):return sum(l.outstanding_cents for l in state.loans if l.lender_household==-1)
    def interest(self,state):return sum(l.interest_cents for l in state.loans if l.lender_household==-1)
    def equity(self,state):
        if state.deposit_bridge is not None:
            return state.deposit_bridge.bank_equity()
        return self.reserves+self.principal(state)+self.interest(state)-sum(self.deposits)
    def validate(self,state,cfg):
        n=len(state.household_cash)
        if type(self.capitalized) is not bool or type(self.closed) is not bool or type(self.owners) is not list:
            raise ValueError("invalid bank status")
        checked_i64(self.reserves,nonnegative=True,label="bank reserve")
        if type(self.deposits) is not list or type(self.requests) is not list or len(self.deposits)!=n or len(self.requests)!=n:
            raise ValueError("invalid deposit account dimensions")
        for d,r in zip(self.deposits,self.requests,strict=True):
            if type(d) is not int or type(r) is not int or not 0<=r<=d<=I64_MAX:raise ValueError("invalid deposit or redemption request")
        checked_i64(sum(self.deposits),nonnegative=True,label="deposit liability")
        if any(type(h) is not int or not 0<=h<n for h in self.owners) or self.owners!=sorted(set(self.owners)):
            raise ValueError("invalid bank share registry")
        if self.capitalized and not self.closed and len(self.owners)!=cfg.owner_count:raise ValueError("bank owner count differs")
        if (not self.capitalized or self.closed) and (self.reserves or any(self.deposits) or self.owners or self.principal(state) or self.interest(state)):
            raise ValueError("inactive bank retains financial assets")
        if self.closed and not self.capitalized:raise ValueError("closed bank not previously funded")
        if state.deposit_bridge is None and self.equity(state)<0:raise ValueError("unresolved bank insolvency")
    def capacity(self,state,cfg):
        if state.deposit_bridge is not None:
            raise ValueError("deposit bridge credit capacity requires borrower identity")
        if not self.capitalized or self.closed or cfg.wind_down_step is not None and state.step>=cfg.wind_down_step:return 0
        equity=self.equity(state)
        if equity<=0:return 0
        free=max(0,self.reserves-(sum(self.deposits)*cfg.reserve_bps+9999)//10000)
        if cfg.capital_bps:free=min(free,max(0,equity*10000//cfg.capital_bps-self.principal(state)))
        return free
    def owner_equity(self,state):
        if state.deposit_bridge is not None and state.deposit_bridge.network is not None:
            return state.deposit_bridge.owner_equity(state)
        values=[0]*len(self.deposits)
        if self.owners:
            q,r=divmod(self.equity(state),len(self.owners))
            for i,h in enumerate(self.owners):values[h]=q+int(i<r)
        return values

@dataclass
class BankFlows:
    household_cash_delta:list[int]
    capital:int=0
    deposits:int=0
    withdrawals:int=0
    requests:int=0
    haircuts:int=0
    distributions:int=0
    @classmethod
    def empty(cls,n):return cls([0]*n)

def trace(state,kind,**data):
    if state.trace_enabled:state.bank_events.append(dict(kind=kind,**data))

def start_period(state,cfg,flows):
    if state.deposit_bridge is not None:return
    b=state.bank;n=len(b.deposits)
    if b.closed:return
    if not b.capitalized:
        q,r=divmod(cfg.initial_capital_cents,cfg.owner_count)
        selected=sorted(map(int,state.active_households()),key=lambda h:(-int(state.household_cash[h]),h))[:cfg.owner_count]
        if len(selected)!=cfg.owner_count:raise ValueError("insufficient bank investors")
        owners=sorted(selected)
        costs=[q+int(i<r) for i in range(len(owners))]
        if any(int(state.household_cash[h])<v for h,v in zip(owners,costs,strict=True)):
            raise ValueError("bank capitalization is not funded")
        for h,v in zip(owners,costs,strict=True):
            state.transfer("household",h,"bank",0,v,"bank_capital_contribution")
            flows.household_cash_delta[h]-=v;flows.capital+=v
            trace(state,"capital_contribution",household=h,cents=v)
        b.owners=owners;b.capitalized=True
    draining=cfg.wind_down_step is not None and state.step>=cfg.wind_down_step
    shock=state.step==cfg.withdrawal_shock_step
    rate=10000 if draining else cfg.withdrawal_shock_bps if shock else cfg.withdrawal_share_bps
    for h in range(n):
        request=(b.deposits[h]-b.requests[h])*rate//10000
        if request:
            b.requests[h]+=request;flows.requests+=request;trace(state,"withdrawal_request",household=h,cents=request)
    requested=[r>0 for r in b.requests]
    for h in range(n):
        amount=min(b.requests[h],b.reserves,I64_MAX-int(state.household_cash[h]))
        if amount:
            state.transfer("bank",0,"household",h,amount,"bank_withdrawal")
            b.requests[h]-=amount;b.deposits[h]-=amount
            flows.withdrawals+=amount;flows.household_cash_delta[h]+=amount
            trace(state,"withdrawal",household=h,cents=amount)
    if not (draining or shock):
        total_deposits=sum(b.deposits)
        for h in map(int,state.active_households()):
            if requested[h]:continue
            amount=min(int(state.household_cash[h])*cfg.deposit_share_bps//10000,
                       I64_MAX-b.reserves,I64_MAX-total_deposits)
            if amount:
                state.transfer("household",h,"bank",0,amount,"bank_deposit")
                b.deposits[h]+=amount;total_deposits+=amount;flows.deposits+=amount;flows.household_cash_delta[h]-=amount
                trace(state,"deposit",household=h,cents=amount)

def resolve(state,flows,stage):
    if state.deposit_bridge is not None:return
    b=state.bank
    deficit=max(0,-b.equity(state))
    if not deficit:return
    total=sum(b.deposits)
    if deficit>total:raise AssertionError("bank haircut exceeds deposit claims")
    portions=[divmod(deficit*d,total) for d in b.deposits]
    cuts=[q for q,_ in portions]
    for h in sorted(range(len(cuts)),key=lambda h:(-portions[h][1],h))[:deficit-sum(cuts)]:cuts[h]+=1
    for h,loss in enumerate(cuts):
        if loss:
            b.deposits[h]-=loss;b.requests[h]=min(b.requests[h],b.deposits[h]);flows.haircuts+=loss
            trace(state,"deposit_haircut",household=h,cents=loss,stage=stage)
    if b.equity(state)!=0:raise AssertionError("bank resolution failed")

def finish_period(state,cfg,flows):
    if state.deposit_bridge is not None:return
    resolve(state,flows,"closing")
    b=state.bank
    if (cfg.wind_down_step is not None and state.step>=cfg.wind_down_step and not b.closed and
        not sum(b.deposits) and not b.principal(state) and not b.interest(state)):
        if not b.capitalized:raise AssertionError("unfunded bank cannot wind down")
        q,r=divmod(b.reserves,len(b.owners))
        for i,h in enumerate(b.owners):
            amount=q+int(i<r)
            if amount:
                state.transfer("bank",0,"household",h,amount,"bank_distribution")
                flows.household_cash_delta[h]+=amount;flows.distributions+=amount
                trace(state,"distribution",household=h,cents=amount)
        b.closed=True;b.owners=[];trace(state,"close")

def metrics(state,flows,cfg):
    b=state.bank;principal=b.principal(state);interest=b.interest(state);deposits=sum(b.deposits)
    household_deposits=deposits
    if state.deposit_bridge is not None:
        household_deposits=sum(map(int,state.household_cash))+sum(map(int,state.household_savings))
        deposits=household_deposits+sum(map(int,state.firm_cash))+state.gov_cash+(state.foreign_cash or 0)
    return dict(bank_reserves_cents=b.reserves,bank_deposit_liabilities_cents=deposits,
        household_deposit_assets_cents=household_deposits,bank_loan_assets_cents=principal,
        bank_interest_assets_cents=interest,bank_book_equity_cents=b.equity(state),
        bank_capital_contributions_cents=flows.capital,bank_deposits_cents=flows.deposits,
        bank_withdrawals_cents=flows.withdrawals,bank_withdrawal_requests_cents=flows.requests,
        bank_pending_withdrawals_cents=sum(b.requests),bank_deposit_haircuts_cents=flows.haircuts,
        bank_distributions_cents=flows.distributions,bank_closed=int(b.closed),
        bank_reserve_shortfall_cents=max(0,(deposits*cfg.reserve_bps+9999)//10000-b.reserves),
        bank_capital_shortfall_cents=max(0,(principal*cfg.capital_bps+9999)//10000-b.equity(state)),
        bank_discrepancy_cents=0)
