"""Conserved bilateral household-to-firm investment finance (no money issuance).

All contracts are zero-interest, principal-only, integer cents. Households lend
from their existing savings accounts; claims are separate noncash financial
assets. Repayment returns existing firm cash to lenders' savings; at maturity,
any remaining principal is written off symmetrically, without a cash transfer.
"""
from __future__ import annotations
from dataclasses import dataclass
from fractions import Fraction
import numpy as np

from civitas.state import LoanContract, State
from civitas.economy_costs import checked_add_i64
from civitas.numeric import add_at
from civitas.claims import settlement_plan


@dataclass
class CreditFlows:
    firm_principal_advanced: np.ndarray
    firm_principal_repaid: np.ndarray
    firm_principal_defaulted: np.ndarray
    household_principal_advanced: np.ndarray
    household_principal_repaid: np.ndarray
    household_principal_defaulted: np.ndarray
    maturity_due_cents: int = 0
    maturity_liquidity_gap_cents: int = 0
    maturity_default_cents: int = 0
    liquidation_default_cents: int = 0

    @classmethod
    def empty(cls, state: State) -> CreditFlows:
        return cls(*(np.zeros(n, dtype=np.int64) for n in (
            len(state.firm_cash), len(state.firm_cash), len(state.firm_cash),
            len(state.household_cash), len(state.household_cash), len(state.household_cash))))


def service_loans(state: State, *, repayment_fraction: float, term: int,
                  reserve_cents: int, flows: CreditFlows,
                  priority_rule: str = 'legacy_fifo') -> None:
    """Repay from current firm cash above reserve, then write off matured debt.

    Operates at beginning of a period, prior to labor expenditures. A contract
    is mature once step-opened_step >= term, with no grace period. Default is
    a balance-sheet loss to lender and a debt-extinguishment gain to borrower.
    """
    if priority_rule == "seniority_pro_rata_v1":
        _service_priority(state,repayment_fraction,term,reserve_cents,flows)
        return
    if priority_rule != "legacy_fifo":
        raise ValueError("unknown creditor priority")
    rate = Fraction(str(repayment_fraction))
    budgets = [(max(0, int(x) - reserve_cents) * rate.numerator) // rate.denominator
               for x in state.firm_cash]
    active: list[LoanContract] = []
    for loan in state.loans:
        f, h = loan.borrower_firm, loan.lender_household
        paid = min(loan.outstanding_cents, budgets[f])
        if paid:
            state.transfer("firm", f, "savings", h, paid, "loan_repayment")
            loan.outstanding_cents -= paid
            state.firm_loan_liabilities_cents[f] -= paid
            state.household_loan_assets_cents[h] -= paid
            add_at(flows.firm_principal_repaid, f, paid)
            add_at(flows.household_principal_repaid, h, paid)
            budgets[f] -= paid
        if loan.outstanding_cents and state.step - loan.opened_step >= term:
            amount = loan.outstanding_cents
            state.household_loan_assets_cents[h] -= amount
            state.firm_loan_liabilities_cents[f] -= amount
            add_at(flows.firm_principal_defaulted, f, amount)
            add_at(flows.household_principal_defaulted, h, amount)
            # Explicit noncash journal; never misreport as a monetary transfer.
            item = state.journal.setdefault("loan_default_noncash", {"cents": 0, "count": 0})
            item["cents"] += amount
            item["count"] += 1
            if state.trace_enabled:
                state.noncash_events.append({"reason": "loan_default_noncash",
                                             "lender_household": h,
                                             "borrower_firm": f,
                                             "cents": amount})
        elif loan.outstanding_cents:
            active.append(loan)
    state.loans = active


def pay_principal(state: State, loan: LoanContract, amount: int, flows: CreditFlows)->None:
    if not amount:
        return
    if type(amount) is not int or not 0<amount<=loan.outstanding_cents:
        raise ValueError("payment exceeds claim")
    f,h=loan.borrower_firm,loan.lender_household
    state.transfer("firm",f,"savings",h,amount,"loan_repayment")
    loan.outstanding_cents-=amount
    state.firm_loan_liabilities_cents[f]-=amount
    state.household_loan_assets_cents[h]-=amount
    add_at(flows.firm_principal_repaid,f,amount)
    add_at(flows.household_principal_repaid,h,amount)

def writeoff_principal(state: State, loan: LoanContract, flows: CreditFlows)->int:
    amount=loan.outstanding_cents
    if not amount:
        return 0
    f,h=loan.borrower_firm,loan.lender_household
    state.household_loan_assets_cents[h]-=amount
    state.firm_loan_liabilities_cents[f]-=amount
    add_at(flows.firm_principal_defaulted,f,amount)
    add_at(flows.household_principal_defaulted,h,amount)
    item=state.journal.setdefault("loan_default_noncash",{"cents":0,"count":0})
    item["cents"]+=amount
    item["count"]+=1
    if state.trace_enabled:
        state.noncash_events.append({"reason":"loan_default_noncash",
            "lender_household":h,"borrower_firm":f,"cents":amount})
    loan.outstanding_cents=0
    return amount

def _service_priority(state,repayment_fraction,term,reserve_cents,flows):
    if (type(term) is not int or term<1 or type(reserve_cents) is not int or reserve_cents<0
            or not 0<=repayment_fraction<=1):
        raise ValueError("invalid synthetic loan contract parameters")
    rate=Fraction(str(repayment_fraction))
    groups={}
    for loan in state.loans:
        groups.setdefault(loan.borrower_firm,[]).append(loan)
    for firm,contracts in sorted(groups.items()):
        matured=[loan for loan in contracts if state.step-loan.opened_step>=term]
        current=[loan for loan in contracts if state.step-loan.opened_step<term]
        due=sum(l.outstanding_cents for l in matured)
        cash=int(state.firm_cash[firm])
        flows.maturity_due_cents+=due
        flows.maturity_liquidity_gap_cents+=max(0,due-cash)
        # At contractual maturity the cash reserve does not outrank principal.
        plan=settlement_plan(matured,cash,rule="seniority_pro_rata_v1")
        for loan,paid in zip(matured,plan,strict=True):
            pay_principal(state,loan,paid,flows)
            flows.maturity_default_cents+=writeoff_principal(state,loan,flows)
        budget=max(0,int(state.firm_cash[firm])-reserve_cents)*rate.numerator//rate.denominator
        plan=settlement_plan(current,budget,rule="seniority_pro_rata_v1")
        for loan,paid in zip(current,plan,strict=True):
            pay_principal(state,loan,paid,flows)
    state.loans=[loan for loan in state.loans if loan.outstanding_cents]


def available_credit(state: State, firm: int, caps: np.ndarray,
                     max_outstanding_cents: int) -> int:
    headroom = max(0, max_outstanding_cents - int(state.firm_loan_liabilities_cents[firm]))
    return min(headroom, sum(int(x) for x in caps))


def originate(state: State, firm: int, cents: int, caps: np.ndarray,
              flows: CreditFlows) -> int:
    """Fund an exact capital-goods cash shortfall, or fail before any transfer.

    caps is a per-lender, per-period budget initialized by the caller. The
    transfer uses real savings; contracts + bilateral totals are recorded.
    """
    if type(firm) is not int or not 0 <= firm < len(state.firm_cash):
        raise ValueError("unknown borrower firm")
    if (type(cents) is not int or cents < 0 or not isinstance(caps, np.ndarray)
            or caps.dtype != np.int64 or caps.shape != state.household_savings.shape
            or not caps.flags.writeable or np.any(caps < 0)):
        raise ValueError("invalid requested principal or savings funding budget")
    legal_id = state.firm_registry.active_id(firm) if state.firm_registry is not None else None
    remaining = cents
    if not remaining:
        return 0
    # Plan and validate the whole loan before modifying any account. Direct
    # callers cannot create partial sets of loans with impossible funding.
    plan: list[tuple[int, int]] = []
    for i in range(len(caps)):
        h = (firm + state.step + i) % len(caps)
        amount = min(remaining, int(caps[h]), int(state.household_savings[h]))
        if amount > 0:
            plan.append((h, amount))
            remaining -= amount
        if remaining == 0:
            break
    if remaining:
        raise ValueError("loan amount exceeds genuinely available savings")
    checked_add_i64(int(state.firm_cash[firm]), cents)
    checked_add_i64(int(flows.firm_principal_advanced[firm]), cents)
    checked_add_i64(int(state.firm_loan_liabilities_cents[firm]), cents)
    for h, amount in plan:
        checked_add_i64(int(state.household_loan_assets_cents[h]), amount)
        checked_add_i64(int(flows.household_principal_advanced[h]), amount)
    for h, amount in plan:
        state.transfer("savings", h, "firm", firm, amount, "loan_origination")
        add_at(state.household_loan_assets_cents, h, amount)
        add_at(state.firm_loan_liabilities_cents, firm, amount)
        caps[h] -= amount
        add_at(flows.household_principal_advanced, h, amount)
        add_at(flows.firm_principal_advanced, firm, amount)
        state.loans.append(LoanContract(h, firm, amount, state.step, legal_id))
    return cents
