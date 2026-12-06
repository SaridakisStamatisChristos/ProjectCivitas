"""Synthetic seniority/pro-rata settlement and distinct distress states.

No insolvency law is asserted. The model's only recognized creditors are
bilateral savings-backed principal lenders. Earlier origination periods rank
first. Equal-age contracts share pro rata in integer cents, largest remainder
first, with lender ID then stable contract order as deterministic tie breaks.
Owners receive only cash residual after all recognized claims.
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from civitas.state import LoanContract, State

@dataclass(frozen=True)
class Distress:
    cash_cents: int
    book_assets_cents: int
    principal_cents: int
    matured_principal_cents: int
    maturity_liquidity_gap_cents: int
    book_equity_cents: int
    exhausted: bool

    @property
    def book_insolvent(self)->bool:
        return self.book_equity_cents<0

def classify_firm(state: State, firm: int, term: int, *, cost_basis_enabled: bool=True) -> Distress:
    if type(firm) is not int or not 0<=firm<len(state.firm_cash) or type(term) is not int or term<1:
        raise ValueError("invalid firm or maturity term")
    cash=int(state.firm_cash[firm])
    assets=cash
    if cost_basis_enabled:
        assets+=int(state.firm_inventory_basis_cents[firm])+int(state.firm_capital_basis_cents[firm])+state.input_basis(firm)
    principal=int(state.firm_loan_liabilities_cents[firm])
    due=sum(l.outstanding_cents for l in state.loans if l.borrower_firm==firm and state.step-l.opened_step>=term)
    return Distress(cash,assets,principal,due,max(0,due-cash),assets-principal-state.firm_interest(firm),
                    not(cash or int(state.inventory[firm]) or int(state.firm_capital[firm]) or state.input_basis(firm)))

def settlement_plan(contracts: list[LoanContract], available_cents: int, *, rule: str) -> list[int]:
    """Pure integer allocation, indexed in the original stable contract order."""
    if type(available_cents) is not int or available_cents<0:
        raise ValueError("settlement budget must be nonnegative integer cents")
    if rule not in {"legacy_fifo","seniority_pro_rata_v1"}:
        raise ValueError("unknown creditor priority rule")
    for loan in contracts:
        if (type(loan.outstanding_cents) is not int or loan.outstanding_cents<=0 or
                type(loan.opened_step) is not int or loan.opened_step<0 or
                type(loan.lender_household) is not int or loan.lender_household< -1):
            raise ValueError("invalid principal claim")
    result=[0]*len(contracts)
    cash=available_cents
    if rule=="legacy_fifo":
        for i,loan in enumerate(contracts):
            paid=min(cash,loan.outstanding_cents)
            result[i]=paid
            cash-=paid
        return result
    tiers={}
    for i,loan in enumerate(contracts):
        tiers.setdefault(loan.opened_step,[]).append(i)
    for age in sorted(tiers):
        ix=tiers[age]
        total=sum(contracts[i].outstanding_cents for i in ix)
        budget=min(cash,total)
        residual=budget
        remainders=[]
        for i in ix:
            amount,rem=divmod(budget*contracts[i].outstanding_cents,total)
            result[i]=amount
            residual-=amount
            remainders.append((-rem,contracts[i].lender_household,i))
        for _,_,i in sorted(remainders)[:residual]:
            result[i]+=1
        cash-=budget
        if not cash:
            break
    if sum(result)!=min(available_cents,sum(c.outstanding_cents for c in contracts)):
        raise AssertionError("creditor allocation failed to exhaust payable cash")
    return result
