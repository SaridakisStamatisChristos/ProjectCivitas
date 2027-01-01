"""Opt-in firm-slot exit and owner-funded re-entry; no money creation.

Production slots and bank assignments remain fixed. In legal-entity mode,
funded re-entry opens a fresh legal identity and, in deposit mode, a fresh
zero-balance account. Historical claims remain with their original debtor.

An insolvent firm is liquidated with zero salvage value for unsold goods and
productive capital. Loan creditors receive available cash in contract order;
remaining principal is symmetrically written off. Physical disposal is traced.
"""
from __future__ import annotations
from dataclasses import dataclass, field
import numpy as np
from civitas.state import State
from civitas.finance import CreditFlows, pay_principal, writeoff_principal
from civitas.claims import settlement_plan
from civitas.salvage import sell_assets
from civitas.model import Scenario
from civitas.incorporation import subscription_plan
from civitas.numeric import add_at, checked_i64, I64_MAX


@dataclass
class LifecycleFlows:
    firm_contributions: np.ndarray
    household_contributions: np.ndarray
    firm_distributions: np.ndarray
    household_distributions: np.ndarray
    firm_asset_writeoffs: np.ndarray
    salvage_cash_received: np.ndarray
    salvage_cash_paid: np.ndarray
    salvage_basis_sold: np.ndarray
    input_writeoffs: np.ndarray
    salvage_inventory_units: int = 0
    salvage_capital_units: int = 0
    salvage_inventory_cents: int = 0
    salvage_capital_cents: int = 0
    liquidations: int = 0
    entries: int = 0
    incorporations: int = 0
    inventory_scrapped: int = 0
    capital_scrapped: int = 0
    book_insolvencies: int = 0
    exhausted_closures: int = 0
    illiquid_closures: int = 0
    settlement_blocked: list = field(default_factory=list)

    @classmethod
    def empty(cls, state: State) -> 'LifecycleFlows':
        nf, h = len(state.firm_cash), len(state.household_cash)
        return cls(np.zeros(nf, dtype=np.int64), np.zeros(h, dtype=np.int64),
                   np.zeros(nf, dtype=np.int64), np.zeros(h, dtype=np.int64),
                   np.zeros(nf, dtype=np.int64),np.zeros(nf,dtype=np.int64),
                   np.zeros(nf,dtype=np.int64),np.zeros(nf,dtype=np.int64),np.zeros(nf,dtype=np.int64))


def reenter(state: State, *, contribution_cents: int, flows: LifecycleFlows,
            scenario: Scenario | None = None) -> None:
    """Recapitalize vacant slots only with owners' spendable cash.

    Deterministic, equal-sized owner contributions. Insufficient funds skip the
    slot; no partial entry and no RNG draw occurs.
    """
    if contribution_cents <= 0:
        return
    from civitas.macro_closure import entry_price,entry_room
    for f, active in enumerate(state.firm_active):
        if active or scenario is not None and not entry_room(scenario,state.business_cycle_history,f):
            continue
        incorporating=scenario is not None and scenario.firm_entry_mode=="incorporation_v1"
        if incorporating:
            if flows.incorporations>=scenario.incorporation_max_per_period:
                break
            contributions=subscription_plan(state.household_cash,total_cents=contribution_cents,
                owner_count=scenario.incorporation_owner_count,
                reserve_cents=scenario.incorporation_household_reserve_cents)
            if not contributions:
                continue
            owners=np.array([h for h,_ in contributions],dtype=np.int64)
        else:
            owners = state.firm_owner_households[f]
            if not len(owners):
                continue
            base, rest = divmod(contribution_cents, len(owners))
            contributions = [(int(h), base + int(i < rest)) for i, h in enumerate(owners)]
            if any(int(state.household_cash[h]) < amount for h, amount in contributions):
                continue
        if int(state.firm_cash[f]) != 0 or int(state.inventory[f]) or int(state.firm_capital[f]) or int(state.firm_loan_liabilities_cents[f]):
            raise AssertionError('closed slot must have zero cash, assets and liabilities')
        if state.deposit_bridge is not None and not state.deposit_bridge.entry_fundable(state,f,contributions):
            continue
        if state.firm_registry is not None:
            record = state.firm_registry.open(f,state.step,tuple(map(int,owners)),contribution_cents,
                subscriptions=tuple(amount for _,amount in contributions) if incorporating else None)
            if state.deposit_bridge is not None:state.deposit_bridge.enroll_firm(state,record)
            if state.trace_enabled:
                state.firm_identity_events.append({"kind":"identity_open","record":record.to_dict()})
        for h, amount in contributions:
            if amount:
                state.transfer('household', h, 'firm', f, amount, 'firm_capital_contribution')
                add_at(flows.household_contributions, h, amount)
                add_at(flows.firm_contributions, f, amount)
        if state.deposit_bridge is not None and scenario is not None:
            state.prices[f]=entry_price(scenario,state.prices,f)
            state.last_sales[f]=0
        if incorporating:
            updated=list(state.firm_owner_households)
            updated[f]=owners
            state.firm_owner_households=tuple(updated)
            # No stale operating history or quote from the dissolved legal person.
            state.prices[f]=entry_price(scenario,state.prices,f)
            state.last_sales[f]=0
            flows.incorporations+=1
        state.firm_active[f] = True
        if state.trace_enabled:
            state.lifecycle_events.append({'kind': 'firm_reentry', 'firm': int(f),
                                           'contribution_cents': int(flows.firm_contributions[f])})
        flows.entries += 1


def liquidation_blocker(state,firm,contracts):
    """Check the complete creditor-first estate payment plan on detached reserves.

    Asset sales may already have settled. A blocked estate remains a legal
    debtor, not a closed slot or a distribution to junior equity holders.
    """
    bridge=state.deposit_bridge
    if bridge is None or bridge.network is None:return None
    reserves=bridge.network.reserve_balances();local=bridge.firm_bank(firm)
    cash=int(state.firm_cash[firm]);debt=sum(l.outstanding_cents+l.interest_cents for l in contracts)
    payable=min(cash,debt);lender=bridge.credit_bank(bridge._checked_deposit(state,'firm',firm))
    if local!=lender:
        cap=min(reserves[local],I64_MAX-reserves[lender])
        if payable>cap:return dict(firm=firm,legal_id=state.firm_registry.active_id(firm),reason='creditor_reserves',required=payable,available=cap)
        reserves[local]-=payable;reserves[lender]+=payable
    residual=cash-payable
    owners=state.firm_owner_households[firm]
    q,r=divmod(residual,len(owners)) if len(owners) else (residual,0)
    recipients=[('household',int(h),q+int(i<r)) for i,h in enumerate(owners)] if len(owners) else [('government',0,residual)]
    for kind,idx,n in recipients:
        if not n:continue
        ident=bridge._checked_deposit(state,kind,idx);dst=bridge.deposit_adapter(ident).bank
        limit=I64_MAX-bridge.ledger.position(ident)['principal_minor']
        if dst!=local:limit=min(limit,reserves[local],I64_MAX-reserves[dst])
        if n>limit:return dict(firm=firm,legal_id=state.firm_registry.active_id(firm),reason='residual_settlement',required=n,available=limit)
        if dst!=local:reserves[local]-=n;reserves[dst]+=n
    return None


def liquidate(state: State, firm: int, *, credit: CreditFlows,
              flows: LifecycleFlows, cost_basis_enabled: bool,
              firms_per_sector: int, priority_rule: str = 'legacy_fifo',
              scenario: Scenario | None = None) -> None:
    """Terminate one active firm, tracing loan settlement and tangible losses."""
    if not state.firm_active[firm]:
        raise ValueError('cannot liquidate an already inactive firm')
    if scenario is not None and scenario.firm_salvage_enabled:
        sell_assets(state,firm,scenario,flows)
    contracts=[loan for loan in state.loans if loan.borrower_firm==firm]
    blocker=liquidation_blocker(state,firm,contracts)
    if blocker is not None:
        flows.settlement_blocked.append(blocker)
        return False
    if state.logistics is not None:
        from civitas.logistics import dispose_firm
        flows.input_writeoffs[firm]=dispose_firm(state,firm)
    if state.next_loan_id is not None:
        from civitas.interest import settle
        credit.liquidation_default_cents+=settle(state,contracts,int(state.firm_cash[firm]),credit,
                                               extinguish=True,stage="liquidation")
    else:
        payments=settlement_plan(contracts,int(state.firm_cash[firm]),rule=priority_rule)
        for contract,payment in zip(contracts,payments,strict=True):
            pay_principal(state,contract,payment,credit)
            credit.liquidation_default_cents+=writeoff_principal(state,contract,credit)
    state.loans=[loan for loan in state.loans if loan.borrower_firm!=firm]
    inv, cap = int(state.inventory[firm]), int(state.firm_capital[firm])
    inv_basis, cap_basis = (int(state.firm_inventory_basis_cents[firm]),
                            int(state.firm_capital_basis_cents[firm]))
    if (inv or cap) and state.trace_enabled:
        state.physical_events.append({
            'kind': 'firm_liquidation', 'firm': int(firm),
            'inventory_units': inv, 'capital_units': cap,
            'inventory_basis_cents': inv_basis, 'capital_basis_cents': cap_basis,
        })
    state.inventory[firm] = 0
    state.firm_capital[firm] = 0
    state.firm_inventory_basis_cents[firm] = 0
    state.firm_capital_basis_cents[firm] = 0
    add_at(state.cumulative_inventory_liquidated, firm // firms_per_sector, inv)
    state.cumulative_capital_liquidated = checked_i64(state.cumulative_capital_liquidated + cap, nonnegative=True, label="cumulative capital liquidated")
    flows.firm_asset_writeoffs[firm] = checked_i64(inv_basis + cap_basis, nonnegative=True, label="liquidation writeoff")
    flows.inventory_scrapped += inv
    flows.capital_scrapped += cap
    # After repaying creditors, return only existing cash to registered owners.
    residue = int(state.firm_cash[firm])
    if residue:
        owners = state.firm_owner_households[firm]
        if len(owners):
            base, remainder_cents = divmod(residue, len(owners))
            for i, owner in enumerate(owners):
                paid = base + int(i < remainder_cents)
                if paid:
                    state.transfer('firm', firm, 'household', int(owner), paid,
                                   'firm_liquidation_distribution')
                    add_at(flows.firm_distributions, firm, paid)
                    add_at(flows.household_distributions, int(owner), paid)
        else:
            state.transfer('firm', firm, 'government', 0, residue,
                           'firm_liquidation_escheat')
            add_at(flows.firm_distributions, firm, residue)
    if state.firm_registry is not None:
        record = state.firm_registry.close(firm,state.step+1)
        if state.trace_enabled:
            state.firm_identity_events.append({'kind':'identity_close','record':record.to_dict()})
    state.firm_active[firm] = False
    if state.trace_enabled:
        state.lifecycle_events.append({'kind': 'firm_liquidation', 'firm': int(firm),
                                       'inventory_units': inv, 'capital_units': cap,
                                       'asset_writeoff_cents': inv_basis + cap_basis})
    state.last_sales[firm] = 0
    flows.liquidations += 1
    return True


def close_insolvent(state: State, *, credit: CreditFlows,
                    flows: LifecycleFlows, cost_basis_enabled: bool,
                    firms_per_sector: int, priority_rule: str = 'legacy_fifo',
                    credit_term: int = 1, scenario: Scenario | None = None, accidents=()) -> None:
    """Close negative-book-equity, completely exhausted or (if declared) illiquid firms."""
    from civitas.macro_closure import illiquid
    for firm, active in enumerate(state.firm_active):
        if not active:
            continue
        equity=int(state.firm_cash[firm])-int(state.firm_loan_liabilities_cents[firm])-state.firm_interest(firm)
        if cost_basis_enabled:
            equity+=int(state.firm_inventory_basis_cents[firm])+int(state.firm_capital_basis_cents[firm])+state.input_basis(firm)
        exhausted=not(int(state.firm_cash[firm]) or int(state.inventory[firm]) or int(state.firm_capital[firm]) or state.input_basis(firm))
        late=scenario is not None and illiquid(scenario,[(l.outstanding_cents,l.rate_bps,l.interest_cents) for l in state.loans if l.borrower_firm==firm])
        ruined=any(r['firm']==firm and r['ruined'] for r in accidents)
        if equity<0 or exhausted or late or ruined:
            if liquidate(state, firm, credit=credit, flows=flows,
                      cost_basis_enabled=cost_basis_enabled,
                      firms_per_sector=firms_per_sector,priority_rule=priority_rule,scenario=scenario):
                flows.book_insolvencies+=int(equity<0)
                flows.exhausted_closures+=int(exhausted and equity>=0)
                flows.illiquid_closures+=int((late or ruined) and equity>=0 and not exhausted)
