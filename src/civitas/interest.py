"""Versioned bilateral amortizing contracts; exact cents and fixed terms."""
from dataclasses import dataclass
from fractions import Fraction
from civitas.numeric import checked_i64, I64_MAX
from civitas.claims import settlement_plan
from civitas.finance import pay_principal, writeoff_principal

@dataclass(frozen=True)
class Claim:
    lender_household:int
    opened_step:int
    outstanding_cents:int

def record(state,loan,kind,**extra):
    if state.trace_enabled:
        state.financial_events.append(dict(kind=kind,contract_id=loan.instrument_id,
            lender_household=loan.lender_household,borrower_firm=loan.borrower_firm,
            borrower_legal_id=loan.borrower_legal_id,**extra))

def due_principal(loan,step):
    age=max(0,min(step-loan.opened_step,loan.term_periods))
    return max(0,loan.original_cents*age//loan.term_periods-
               (loan.original_cents-loan.outstanding_cents))

def settle(state,loans,budget,flows,*,extinguish,stage,scheduled=False):
    """Interest first within each pro-rata award. Return principal loss."""
    principal_loss=0
    eligible=[];claims=[]
    for loan in loans:
        amount=loan.interest_cents+(due_principal(loan,state.step) if scheduled else loan.outstanding_cents)
        if amount:
            eligible.append(loan)
            claims.append(Claim(loan.lender_household,loan.opened_step,amount))
    bridge=state.deposit_bridge
    if eligible and bridge is not None and bridge.cross_bank_credit:
        feasible=bridge.loan_service_bound(state,eligible[0].borrower_firm,min(budget,sum(x.outstanding_cents for x in claims)))
        if extinguish and feasible<min(budget,sum(x.outstanding_cents for x in claims)):
            raise ValueError('cannot extinguish claims while a funded payment is blocked by reserves')
        budget=feasible
    for loan,paid in zip(eligible,settlement_plan(claims,budget,rule="seniority_pro_rata_v1"),strict=True):
        f,h=loan.borrower_firm,loan.lender_household
        interest=min(paid,loan.interest_cents)
        principal=paid-interest
        if interest:
            if state.deposit_bridge is not None:
                state.deposit_bridge.pay_interest(state,loan,interest)
            else:
                state.transfer("firm",f,"bank" if h==-1 else "savings",0 if h==-1 else h,interest,"bank_interest_payment" if h==-1 else "loan_interest_payment")
            loan.interest_cents-=interest
            flows.interest_paid_firm[f]+=interest
            if h>=0:flows.interest_paid_household[h]+=interest
            record(state,loan,"interest_payment",cents=interest,stage=stage)
        if principal:
            pay_principal(state,loan,principal,flows)
            record(state,loan,"principal_payment",cents=principal,stage=stage)
        if extinguish:
            if loan.interest_cents:
                if state.deposit_bridge is not None:
                    state.deposit_bridge.write_off(state,loan,0,loan.interest_cents)
                flows.interest_defaulted_firm[f]+=loan.interest_cents
                if h>=0:flows.interest_defaulted_household[h]+=loan.interest_cents
                record(state,loan,"interest_default",cents=loan.interest_cents,stage=stage)
                loan.interest_cents=0
            loss=writeoff_principal(state,loan,flows)
            principal_loss+=loss
            if loss:record(state,loan,"principal_default",cents=loss,stage=stage)
        if loan.outstanding_cents==0:
            if loan.interest_cents:raise AssertionError("principal extinguished before interest")
            flows.discarded_interest_remainder+=loan.interest_remainder
            record(state,loan,"close",remainder=loan.interest_remainder,stage=stage)
            loan.interest_remainder=0
    return principal_loss

def service_interest(state,flows,repayment_fraction,reserve_cents,scenario=None,bank_config=None,quotes=None):
    for loan in state.loans:
        if state.step<=loan.opened_step:continue
        if loan.last_accrual_step!=state.step-1:
            raise ValueError("interest accrual must advance exactly one period")
        cents,remainder=divmod(loan.outstanding_cents*loan.rate_bps+loan.interest_remainder,10000)
        next_interest=checked_i64(loan.interest_cents+cents,nonnegative=True)
        if state.deposit_bridge is not None and cents:
            state.deposit_bridge.accrue(state,loan,cents)
        loan.interest_cents=next_interest
        loan.interest_remainder=remainder;loan.last_accrual_step=state.step
        f,h=loan.borrower_firm,loan.lender_household
        flows.interest_accrued_firm[f]+=cents
        if h>=0:flows.interest_accrued_household[h]+=cents
        record(state,loan,"interest_accrual",cents=cents,remainder=remainder)
    groups={}
    for loan in state.loans:groups.setdefault(loan.borrower_firm,[]).append(loan)
    rate=Fraction(str(repayment_fraction))
    orders={r['legal_id']:r for r in (scenario.refinancing_orders or []) if r['step']==state.step} if scenario is not None else {}
    for f,group in sorted(groups.items()):
        mature=[l for l in group if state.step-l.opened_step>=l.term_periods]
        current=[l for l in group if l not in mature]
        principal=sum(l.outstanding_cents for l in mature)
        total=principal+sum(l.interest_cents for l in mature)
        cash=int(state.firm_cash[f])
        order=orders.pop(group[0].borrower_legal_id,None)
        if order is not None:
            from civitas.refinancing import execute
            execute(state,flows,scenario,bank_config,quotes,f,mature,order)
            cash=int(state.firm_cash[f])
        flows.maturity_due_cents+=principal
        flows.maturity_total_due_cents+=total
        flows.maturity_total_gap_cents+=max(0,total-cash)
        payable=min(cash,total)
        feasible=state.deposit_bridge.loan_service_bound(state,f,payable) if mature and state.deposit_bridge is not None else payable
        blocked=payable-feasible
        if blocked:
            # Deposits remain assets; a settlement failure is not a credit loss.
            # Retain original maturity and claims in arrears, ahead of junior service.
            settle(state,mature,feasible,flows,extinguish=False,stage="maturity")
            flows.maturity_settlement_blocked_cents+=blocked
            flows.maturity_arrears_cents+=total-feasible
            continue
        loss=settle(state,mature,cash,flows,extinguish=True,stage="maturity")
        flows.maturity_default_cents+=loss
        # Principal-specific shortfall after contractual interest priority.
        flows.maturity_liquidity_gap_cents+=loss
        budget=max(0,int(state.firm_cash[f])-reserve_cents)*rate.numerator//rate.denominator
        # Scheduled dues rank before voluntary prepayment of principal.
        before=int(state.firm_cash[f])
        settle(state,current,budget,flows,extinguish=False,stage="scheduled",scheduled=True)
        from civitas.macro_closure import get as closure_rule
        remaining=0 if closure_rule(scenario,'no_prepayment') else budget-(before-int(state.firm_cash[f]))
        settle(state,[l for l in current if l.outstanding_cents],remaining,flows,
               extinguish=False,stage="prepayment")
    for legal in sorted(orders):
        flows.refinancing_decisions.append(dict(legal_id=legal,status="no_live_claim",principal_cents=0))
    state.loans=[l for l in state.loans if l.outstanding_cents]

def delinquent_principal(state,step):
    return sum(due_principal(l,step) for l in state.loans)
