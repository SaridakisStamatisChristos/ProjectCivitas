"""D1 financial contract and executable independent journal reference.

This is an accounting oracle, NOT the production banking engine. It defines
allowed accounts, double-entry and counterparty identities for later D2-D4.
Every amount is signed Python integer minor units; postings use debit-positive
and credit-negative convention. Base currency is fixed in the selected model.
"""
from __future__ import annotations
from dataclasses import dataclass
from collections import defaultdict
from copy import deepcopy

ASSET={"cash","savings_cash","reserves","inventory","capital","principal_asset",
       "interest_asset","deposit_asset","bond_asset"}
LIABILITY={"principal_liability","interest_liability","deposit_liability","bond_liability"}
PAIRS={"principal_asset":"principal_liability","interest_asset":"interest_liability",
       "deposit_asset":"deposit_liability","bond_asset":"bond_liability"}
MEMO={"equity","result"}
BASE={"cash","savings_cash","reserves"}

@dataclass(frozen=True,order=True)
class Party:
    sector:str
    id:int
    def __post_init__(self):
        if self.sector not in {"household","firm","government","bank"} or type(self.id) is not int or self.id<0:
            raise ValueError("invalid financial party")

@dataclass(frozen=True)
class Account:
    owner:Party
    kind:str
    counterparty:Party|None=None
    instrument:str|None=None
    def __post_init__(self):
        if self.kind not in ASSET|LIABILITY|MEMO:
            raise ValueError("unknown financial account kind")
        paired=self.kind in set(PAIRS)|set(PAIRS.values())
        if paired:
            if self.counterparty is None or self.counterparty==self.owner or type(self.instrument) is not str or not self.instrument:
                raise ValueError("financial claim requires distinct counterparty and instrument ID")
            asset_owner=self.owner if self.kind in PAIRS else self.counterparty
            liable=self.counterparty if self.kind in PAIRS else self.owner
            family=self.kind.removesuffix("_asset").removesuffix("_liability")
            if family in {"principal","interest"} and (asset_owner.sector not in {"household","bank"} or liable.sector!="firm"):
                raise ValueError("invalid direct or intermediated loan counterparties")
            if family=="deposit" and (asset_owner.sector not in {"household","firm"} or liable.sector!="bank"):
                raise ValueError("invalid deposit counterparties")
            if family=="bond" and (asset_owner.sector not in {"household","bank"} or liable.sector!="government"):
                raise ValueError("invalid government bond counterparties")
        elif self.counterparty is not None or self.instrument is not None:
            raise ValueError("nonclaim account cannot carry a counterparty")
        if self.kind=="reserves" and self.owner.sector!="bank":
            raise ValueError("reserve account is bank cash only")
        if self.kind=="cash" and self.owner.sector=="bank":
            raise ValueError("bank currency held in reserves")
        if self.kind=="savings_cash" and self.owner.sector!="household":
            raise ValueError("legacy savings are household cash")
        if self.kind in {"inventory","capital"} and self.owner.sector!="firm":
            raise ValueError("only productive firms carry physical book assets")

@dataclass(frozen=True)
class Posting:
    account:Account
    delta:int
    def __post_init__(self):
        if type(self.delta) is not int or not self.delta:
            raise ValueError("posting must be nonzero integer cents")

class ReferenceLedger:
    """Atomic worked-example ledger, independent of State.transfer."""
    def __init__(self,opening:dict[Account,int]):
        self.balances=dict(opening)
        self._validate(self.balances)
        self.initial_base=self.base_money()
        self.journal=[]
    @staticmethod
    def _validate(accounts):
        net=defaultdict(int)
        reverse={v:k for k,v in PAIRS.items()}
        for a,v in accounts.items():
            if not isinstance(a,Account) or type(v) is not int:
                raise ValueError("invalid journal balance")
            if (a.kind in ASSET and v<0) or (a.kind in LIABILITY and v>0):
                raise ValueError("negative financial asset or liability")
            net[a.owner]+=v
            if a.kind in PAIRS or a.kind in reverse:
                other=PAIRS[a.kind] if a.kind in PAIRS else reverse[a.kind]
                counterpart=Account(a.counterparty,other,a.owner,a.instrument)
                if accounts.get(counterpart,0)!=-v:
                    raise ValueError("unmatched instrument counterparty")
        if any(net.values()):raise ValueError("unbalanced party book")
    def base_money(self,accounts=None):
        data=self.balances if accounts is None else accounts
        return sum(v for a,v in data.items() if a.kind in BASE)
    def broad_money(self):
        return sum(v for a,v in self.balances.items()
                   if a.owner.sector in {"household","firm"} and a.kind in {"cash","savings_cash","deposit_asset"})
    def equity(self,party):
        return sum(v for a,v in self.balances.items() if a.owner==party and a.kind in ASSET|LIABILITY)
    def reserves(self,bank):
        return self.balances.get(Account(bank,"reserves"),0)
    def deposits(self,bank):
        return -sum(v for a,v in self.balances.items() if a.owner==bank and a.kind=="deposit_liability")
    def consolidated_real_and_base(self):
        """Claims cancel; return system assets excluding internal financial claims."""
        return sum(v for a,v in self.balances.items() if a.kind in BASE|{"inventory","capital"})
    def post(self,reason:str,*postings:Posting):
        if type(reason) is not str or not reason or not postings:
            raise ValueError("journal entry requires reason and postings")
        candidate=dict(self.balances)
        for p in postings:candidate[p.account]=candidate.get(p.account,0)+p.delta
        self._validate(candidate)
        if self.base_money(candidate)!=self.initial_base:
            raise ValueError("selected financial modes cannot issue base currency")
        self.balances=candidate
        self.journal.append((reason,tuple(postings)))

def cash(p):
    return Account(p,"reserves" if p.sector=="bank" else "cash")

def pair(lender,borrower,kind,instrument):
    return Account(lender,kind+"_asset",borrower,instrument),Account(borrower,kind+"_liability",lender,instrument)

def claim_origination(lender,borrower,kind,instrument,amount,*,funding=None):
    """Debit receivable and credit funding cash; borrower debit cash/credit debt."""
    a,b=pair(lender,borrower,kind,instrument)
    return (Posting(a,amount),Posting(funding or cash(lender),-amount),
            Posting(cash(borrower),amount),Posting(b,-amount))

def claim_payment(lender,borrower,kind,instrument,amount,*,destination=None):
    a,b=pair(lender,borrower,kind,instrument)
    return (Posting(destination or cash(lender),amount),Posting(a,-amount),
            Posting(b,amount),Posting(cash(borrower),-amount))

def claim_accrual(lender,borrower,instrument,amount):
    a,b=pair(lender,borrower,"interest",instrument)
    return (Posting(a,amount),Posting(Account(lender,"result"),-amount),
            Posting(Account(borrower,"result"),amount),Posting(b,-amount))

def claim_writeoff(lender,borrower,kind,instrument,amount):
    a,b=pair(lender,borrower,kind,instrument)
    return (Posting(Account(lender,"result"),amount),Posting(a,-amount),
            Posting(b,amount),Posting(Account(borrower,"result"),-amount))

def deposit(customer,bank,instrument,amount):
    a,b=pair(customer,bank,"deposit",instrument)
    return (Posting(a,amount),Posting(cash(customer),-amount),
            Posting(cash(bank),amount),Posting(b,-amount))

def withdrawal(customer,bank,instrument,amount):
    return tuple(Posting(p.account,-p.delta) for p in deposit(customer,bank,instrument,amount))

def transfer(payer,payee,amount):
    return (Posting(cash(payer),-amount),Posting(Account(payer,"result"),amount),
            Posting(cash(payee),amount),Posting(Account(payee,"result"),-amount))

def accrual_cents(principal:int,rate_bps:int,remainder:int=0)->tuple[int,int]:
    """Noncompounding per-period interest, integer carry in 1/10000 cent."""
    if any(type(x) is not int for x in (principal,rate_bps,remainder)) or principal<0 or not 0<=rate_bps<=10000 or not 0<=remainder<10000:
        raise ValueError("invalid interest arithmetic")
    return divmod(principal*rate_bps+remainder,10000)

def scheduled_principal(original:int,term:int,age:int)->int:
    """Cumulative principal due, floor original*age/term; final period exact."""
    if any(type(x) is not int for x in (original,term,age)) or original<=0 or term<1 or age<0:
        raise ValueError("invalid amortization schedule")
    return original*min(age,term)//term

def bank_lending_capacity(*,reserves:int,deposits:int,equity:int,loan_assets:int,
                          reserve_bps:int,capital_bps:int)->int:
    """Reference cash-funded lending bound. Zero capital ratio disables ratio gate.

    Reserve minimum is ceil(deposits*reserve_bps/10000). Capital denominator
    is gross performing principal loans; no risk weights in the initial mode.
    """
    if any(type(x) is not int for x in (reserves,deposits,equity,loan_assets,reserve_bps,capital_bps)) or min(reserves,deposits,loan_assets)<0 or not 0<=reserve_bps<=10000 or not 0<=capital_bps<=10000:
        raise ValueError("invalid bank constraints")
    if equity<=0:return 0
    liquidity=max(0,reserves-(deposits*reserve_bps+9999)//10000)
    capital=max(0,equity*10000//capital_bps-loan_assets) if capital_bps else liquidity
    return min(liquidity,capital)
