"""Exact book-value balance sheets and transaction-derived equity roll-forwards.

These statements use *historical cost* when enabled, not market valuations.
Natural resources have physical quantities but no monetary carrying value.
Savings are segregated household cash (not bank deposits); bilateral principal
is simultaneously a household receivable and a firm payable. Equity is the
residual of firm book assets minus loans, attributed exactly to registered
owners, including signed deficits (not a legal owner-liability claim).
"""
from __future__ import annotations

from dataclasses import dataclass
from collections import Counter
from typing import TYPE_CHECKING

from civitas.ledger_audit import OpeningLedger, audit_period
from civitas.physical_audit import PhysicalOpening, audit_physical_period

if TYPE_CHECKING:
    from civitas.model import Scenario
    from civitas.state import State
    from civitas.engine import Period

I64_MAX = (1 << 63) - 1


class BalanceSheetError(AssertionError):
    """Book balance, residual equity, or equity flow fails independent audit."""


@dataclass(frozen=True)
class BookSnapshot:
    step: int
    household_cash: tuple[int, ...]
    household_savings: tuple[int, ...]
    household_loan_assets: tuple[int, ...]
    household_equity: tuple[int, ...]
    firm_cash: tuple[int, ...]
    firm_inventory_basis: tuple[int, ...]
    firm_capital_basis: tuple[int, ...]
    firm_debt: tuple[int, ...]
    firm_equity: tuple[int, ...]
    owners: tuple[tuple[int, ...], ...]
    government_cash: int
    unowned_equity: int
    prices: tuple[int, ...]
    resource: int
    inventory_units: tuple[int, ...]
    capital_units: tuple[int, ...]
    input_basis: tuple[int,...] = ()
    logistics: dict | None = None
    environment: dict | None = None
    household_interest: tuple[int,...] = ()
    firm_interest: tuple[int,...] = ()
    next_loan_id: int | None = None
    bank: dict | None = None
    bank_principal: int = 0
    bank_interest: int = 0
    bank_equity: int = 0
    deposit_mode: bool = False
    loan_allowances: tuple[tuple[int,int],...] = ()
    deposit_banks: dict | None = None
    deposit_queue: tuple[dict,...] = ()
    deposit_funding_book: dict | None = None
    cross_bank_savings: bool = False
    cross_bank_credit: bool = False
    fiscal: dict | None = None
    bond_assets: tuple[int,...] = ()
    public_slots: tuple[int,...] | None = None
    household_notes: tuple[int,...] = ()
    issuer_treasury: int = 0
    issuer_facilities: dict | None = None
    market_bills: dict | None = None
    policy_history: tuple = ()
    public_capital_basis: int | None = None
    public_capital_units: int | None = None
    foreign: tuple[int,...] = ()  # external sector's deposit at resident banks

    def bill_assets(self,holder=None):
        return sum(r["face"]+r.get("interest",0) for r in (self.market_bills or {}).values() if holder is None or r["holder"]==holder)

    def household_bill_assets(self,h=None):
        return sum(r['face'] for r in (self.market_bills or {}).values() if r['holder'].startswith('h:') and (h is None or r['holder']==f'h:{h}'))

    def facility_debt(self):
        return sum(r["principal"]+r["interest"] for r in (self.issuer_facilities or {}).values())

    def totals(self) -> dict[str, int]:
        household_money = sum(self.household_cash) + sum(self.household_savings)
        claim = sum(self.household_loan_assets)
        firm_money = sum(self.firm_cash)
        debt = sum(self.firm_debt)
        inventory = sum(self.firm_inventory_basis)+sum(self.input_basis)
        capital = sum(self.firm_capital_basis)
        equity = sum(self.firm_equity)
        attributed = sum(self.household_equity)
        reserve=self.bank['reserves'] if self.bank is not None else 0
        deposits=sum(self.bank['deposits']) if self.bank is not None else 0
        national = household_money + firm_money + self.government_cash + inventory + capital+reserve
        deposit_liability=deposits
        household_deposits=deposits
        total_money=household_money+firm_money+self.government_cash+reserve
        if self.deposit_mode:
            deposit_liability=household_money+firm_money+self.government_cash+sum(self.foreign)
            household_deposits=household_money
            total_money=reserve+sum(self.household_notes)
            national=total_money+self.issuer_treasury+inventory+capital-sum(v for _,v in self.loan_allowances)-self.facility_debt()-self.bill_assets("issuer")-sum(self.foreign)
        national+=self.public_capital_basis or 0
        extra=({"household_interest_assets_cents":sum(self.household_interest),
                "firm_interest_liabilities_cents":sum(self.firm_interest)} if self.next_loan_id is not None else {})
        if self.public_capital_basis is not None:extra["government_public_capital_basis_cents"]=self.public_capital_basis
        if self.bank is not None:extra.update({'bank_reserves_cents':reserve,'bank_loan_assets_cents':self.bank_principal,'bank_interest_assets_cents':self.bank_interest,'bank_deposit_liabilities_cents':deposit_liability,'bank_book_equity_cents':self.bank_equity,'household_deposit_assets_cents':household_deposits})
        if self.deposit_mode:extra.update({"deposit_mode":True,"firm_deposit_assets_cents":firm_money,
                                           "treasury_deposit_assets_cents":self.government_cash,
                                           "bank_loan_loss_allowance_cents":sum(v for _,v in self.loan_allowances)})
        if self.foreign:extra["foreign_deposit_assets_cents"]=sum(self.foreign)
        if self.household_notes:
            extra.update(household_currency_cents=sum(self.household_notes),issuer_treasury_deposit_cents=self.issuer_treasury)
        if self.issuer_facilities:extra["central_bank_facility_liabilities_cents"]=self.facility_debt()
        if self.market_bills:extra.update(market_treasury_bill_debt_cents=self.bill_assets(),market_issuer_bill_assets_cents=self.bill_assets("issuer"),market_bank_bill_assets_cents=self.bill_assets()-self.bill_assets("issuer")-self.household_bill_assets())
        if self.market_bills and any(r.get("coupon_bps") for r in self.market_bills.values()):
            extra.update(market_treasury_bond_principal_cents=sum(r["face"] for r in self.market_bills.values()),market_treasury_coupon_payable_cents=sum(r.get("interest",0) for r in self.market_bills.values()))
        if self.household_bill_assets():extra["market_household_bill_assets_cents"]=self.household_bill_assets()
        if self.deposit_banks is not None:extra["commercial_bank_books"]=self.deposit_banks
        if self.deposit_funding_book is not None:extra["interbank_funding_book"]=self.deposit_funding_book
        if self.cross_bank_savings:
            extra.update(bank_pending_payment_count=len(self.deposit_queue),
                         bank_pending_payment_cents=sum(o["amount"] for o in self.deposit_queue))
        bond_claims=sum(self.bond_assets)
        if self.fiscal is not None:extra.update({'household_bond_assets_cents':bond_claims,
            'government_bond_principal_cents':sum(b['principal'] for b in self.fiscal['bonds']),
            'government_coupon_payable_cents':sum(b['coupon'] for b in self.fiscal['bonds']),
            'government_book_net_worth_cents':self.government_cash-bond_claims})
        if self.public_slots is not None:
            public_equity=sum(self.firm_equity[f] for f in self.public_slots)
            extra.update(government_public_enterprise_equity_cents=public_equity,government_book_net_worth_including_public_equity_cents=self.government_cash-bond_claims+public_equity)
        return {
            **extra,
            "step": self.step,
            "household_cash_cents": sum(self.household_cash),
            "household_savings_cents": sum(self.household_savings),
            "household_loan_assets_cents": claim,
            "household_book_equity_cents": attributed,
            "household_book_net_worth_cents": household_money + sum(self.household_notes) + claim + attributed + sum(self.household_interest)+deposits+bond_claims+self.household_bill_assets(),
            "firm_cash_cents": firm_money,
            "firm_inventory_basis_cents": inventory,
            "firm_capital_basis_cents": capital,
            "firm_loan_liabilities_cents": debt,
            "firm_total_book_equity_cents": equity,
            "government_cash_cents": self.government_cash,
            "unowned_firm_equity_cents": self.unowned_equity,
            "total_money_cents": total_money,
            "national_book_net_worth_cents": national,
            "natural_resource_units_unvalued": self.resource,
        }

    def as_dict(self, *, details: bool = False) -> dict:
        result: dict = {"method": "historical-cost book residual, not market value",
                        "totals": self.totals()}
        if details:
            result["households"] = [
                {"id": h, "cash_cents": cash, "savings_cents": savings,
                 "loan_claim_cents": claims, "attributed_equity_cents": equity,
                 **({"interest_claim_cents":self.household_interest[h]} if self.next_loan_id is not None else {}),
                 **({"deposit_claim_cents":self.bank["deposits"][h]} if self.bank is not None else {}),
                 **({"bond_claim_cents":self.bond_assets[h]} if self.fiscal is not None else {}),
                 **({"currency_cents":self.household_notes[h]} if self.household_notes else {}),
                 **({"market_bill_assets_cents":self.household_bill_assets(h)} if self.household_bill_assets(h) else {}),
                 "book_net_worth_cents": cash + savings + claims + equity+(self.household_notes[h] if self.household_notes else 0)+(self.bond_assets[h] if self.fiscal is not None else 0)+(self.household_interest[h] if self.next_loan_id is not None else 0)+(self.bank["deposits"][h] if self.bank is not None else 0)+self.household_bill_assets(h)}
                for h, (cash, savings, claims, equity) in enumerate(zip(
                    self.household_cash, self.household_savings,
                    self.household_loan_assets, self.household_equity, strict=True))]
            result["firms"] = [
                {"id": f, "cash_cents": cash, "inventory_basis_cents": inv,
                 "capital_basis_cents": cap, "loan_liability_cents": debt,
                 **({"input_basis_cents":self.input_basis[f]} if self.logistics is not None else {}),
                 **({"interest_liability_cents":self.firm_interest[f]} if self.next_loan_id is not None else {}),
                 "book_equity_cents": equity,**({"asset_title":"treasury" if f in self.public_slots else "registered_households" if self.owners[f] else "unassigned"} if self.public_slots is not None else {})}
                for f, (cash, inv, cap, debt, equity) in enumerate(zip(
                    self.firm_cash, self.firm_inventory_basis, self.firm_capital_basis,
                    self.firm_debt, self.firm_equity, strict=True))]
        return result


def _exact_ints(values) -> tuple[int, ...]:
    return tuple(int(x) for x in values)


def _owner_residual(firm_equity: tuple[int, ...], owners, household_count: int):
    attributed = [0] * household_count
    unowned = 0
    if len(firm_equity) != len(owners):
        raise BalanceSheetError("owner map does not match firm count")
    for f, ids in enumerate(owners):
        registered = [int(h) for h in ids]
        if len(registered) != len(set(registered)) or any(
            type(h) is not int or h < 0 or h >= household_count for h in registered
        ):
            raise BalanceSheetError("invalid firm owner IDs")
        if not registered:
            unowned += firm_equity[f]
            continue
        # A signed deficit is allocated as a *book residual* only. This does not
        # impose personal legal liability on shareholders.
        base, remainder = divmod(firm_equity[f], len(registered))
        for h in registered:
            attributed[h] += base
        for h in registered[:remainder]:
            attributed[h] += 1
    return tuple(attributed), unowned


def capture_book_snapshot(state: State, scenario: Scenario) -> BookSnapshot:
    """Capture a fully detached, integer-exact sector balance sheet."""
    if state.deposit_bridge is not None and scenario.monetary_regime!="endogenous_deposit_v1":
        raise ValueError("legacy book snapshot cannot value experimental deposit projections")
    cash, inventory, capital, debts = (_exact_ints(state.firm_cash),
                                      _exact_ints(state.firm_inventory_basis_cents),
                                      _exact_ints(state.firm_capital_basis_cents),
                                      _exact_ints(state.firm_loan_liabilities_cents))
    if not all(len(v) == len(cash) for v in (inventory, capital, debts)):
        raise BalanceSheetError("invalid firm balance-sheet dimensions")
    hc, hs, claims = (_exact_ints(state.household_cash),
                      _exact_ints(state.household_savings),
                      _exact_ints(state.household_loan_assets_cents))
    if len(hc) != len(hs) or len(hc) != len(claims):
        raise BalanceSheetError("invalid household balance-sheet dimensions")
    if not scenario.cost_basis_accounting_enabled and (any(inventory) or any(capital)):
        raise BalanceSheetError("non-cost-accounting mode cannot carry book asset basis")
    all_assets = hc + hs + claims + cash + inventory + capital + debts
    if any(x < 0 or x > I64_MAX for x in all_assets) or state.gov_cash < 0:
        raise BalanceSheetError("negative or overflowing balance-sheet stock")
    bank_principal=state.bank.principal(state) if state.bank is not None else 0
    bank_interest=state.bank.interest(state) if state.bank is not None else 0
    bank_equity=state.bank.equity(state) if state.bank is not None else 0
    if sum(claims)+bank_principal != sum(debts):
        raise BalanceSheetError("bilateral loans do not balance")
    input_basis=tuple(state.input_basis(f) for f in range(len(cash)))
    hi,fi=state.interest_balances()
    equity = tuple(cash[i] + inventory[i] + capital[i] + input_basis[i] - debts[i]-fi[i] for i in range(len(cash)))
    allocated, unowned = _owner_residual(equity, state.firm_owner_households, len(hc))
    from civitas.organizations import public_slots
    public=public_slots(state,scenario)
    if public is not None:unowned-=sum(equity[f] for f in public)
    if state.bank is not None:allocated=tuple(a+b for a,b in zip(allocated,state.bank.owner_equity(state),strict=True))
    snapshot = BookSnapshot(
        step=int(state.step), household_cash=hc, household_savings=hs,
        household_loan_assets=claims, household_equity=allocated,
        firm_cash=cash, firm_inventory_basis=inventory, firm_capital_basis=capital,
        firm_debt=debts, firm_equity=equity,
        owners=tuple(tuple(int(h) for h in owner) for owner in state.firm_owner_households),
        government_cash=int(state.gov_cash),
        unowned_equity=unowned, prices=_exact_ints(state.prices),
        resource=int(state.resource), inventory_units=_exact_ints(state.inventory),
        capital_units=_exact_ints(state.firm_capital),input_basis=input_basis,
        logistics=state.logistics.to_dict() if state.logistics is not None else None,
        environment=state.environment.to_dict() if state.environment is not None else None,
        household_interest=tuple(hi) if state.next_loan_id is not None else (),
        firm_interest=tuple(fi) if state.next_loan_id is not None else (),next_loan_id=state.next_loan_id,
        bank=state.bank.to_dict() if state.bank is not None else None,bank_principal=bank_principal,bank_interest=bank_interest,bank_equity=bank_equity,deposit_mode=state.deposit_bridge is not None,
        loan_allowances=tuple(sorted(state.deposit_bridge.allowances().items())) if state.deposit_bridge is not None else (),
        deposit_banks=state.deposit_bridge.bank_books() if state.deposit_bridge is not None else None,
        deposit_queue=state.deposit_bridge.pending_orders() if state.deposit_bridge is not None else (),
        deposit_funding_book=state.deposit_bridge.funding_book() if state.deposit_bridge is not None else None,
        cross_bank_savings=state.deposit_bridge.cross_bank_savings if state.deposit_bridge is not None else False,
        cross_bank_credit=state.deposit_bridge.cross_bank_credit if state.deposit_bridge is not None else False,
        fiscal=state.fiscal.to_dict() if state.fiscal is not None else None,
        bond_assets=tuple(state.fiscal.claims(len(hc))) if state.fiscal is not None else (),public_slots=public,
        household_notes=state.deposit_bridge.household_notes(len(hc)) if state.deposit_bridge is not None else (),
        issuer_treasury=state.deposit_bridge.treasury_balance() if state.deposit_bridge is not None else 0,
        issuer_facilities=state.deposit_bridge.facility_book() if state.deposit_bridge is not None and state.deposit_bridge.central_bank_enabled else None,
        market_bills=state.deposit_bridge.market_book() if state.deposit_bridge is not None and state.deposit_bridge.central_bank_enabled else None,
        policy_history=tuple(state.deposit_bridge.policy_history or ()) if state.deposit_bridge is not None else (),
        public_capital_basis=state.public_assets["capital_basis_cents"] if state.public_assets is not None else None,
        public_capital_units=state.public_assets["capital_units"] if state.public_assets is not None else None,
        foreign=() if state.foreign_cash is None else (int(state.foreign_cash),))
    check_book_snapshot(snapshot)
    return snapshot


def check_book_snapshot(snapshot: BookSnapshot) -> None:
    """Independent whole-system balance-sheet identities, without NumPy overflow."""
    t = snapshot.totals()
    if t["household_loan_assets_cents"]+snapshot.bank_principal != t["firm_loan_liabilities_cents"]:
        raise BalanceSheetError("aggregate financial principal differs")
    if sum(snapshot.household_interest)+snapshot.bank_interest!=sum(snapshot.firm_interest):raise BalanceSheetError('interest claims differ')
    for f,(cash, inv, cap, debt, equity) in enumerate(zip(snapshot.firm_cash,
             snapshot.firm_inventory_basis, snapshot.firm_capital_basis,
             snapshot.firm_debt, snapshot.firm_equity, strict=True)):
        if cash + inv + cap + (snapshot.input_basis[f] if snapshot.input_basis else 0) != debt + equity+(snapshot.firm_interest[f] if snapshot.next_loan_id is not None else 0):
            raise BalanceSheetError("firm assets != liabilities + book equity")
    owned, unowned = _owner_residual(snapshot.firm_equity, snapshot.owners,
                                    len(snapshot.household_cash))
    if snapshot.bank is not None:
        if snapshot.bank_equity!=snapshot.bank['reserves']+snapshot.bank_principal+snapshot.bank_interest-t['bank_deposit_liabilities_cents']-sum(v for _,v in snapshot.loan_allowances)-snapshot.facility_debt()+snapshot.bill_assets()-snapshot.bill_assets("issuer")-snapshot.household_bill_assets():
            raise BalanceSheetError("bank balance sheet differs")
        if snapshot.deposit_banks is None:
            be,_=_owner_residual((snapshot.bank_equity,),(snapshot.bank['owners'],),len(owned))
        else:
            rows=list(snapshot.deposit_banks.values())
            for row in rows:
                net=row.get("interbank_assets",0)+row.get("interbank_interest_assets",0)-row.get("interbank_liabilities",0)-row.get("interbank_interest_liabilities",0)
                if row["reserves"]+row["principal"]+row["interest"]-row["allowance"]-row["deposits"]+net-row.get("central_bank_debt",0)+row.get("treasury_bill_assets",0)!=row["equity"]:
                    raise BalanceSheetError("individual bank balance sheet differs")
            for a,l in (("interbank_assets","interbank_liabilities"),("interbank_interest_assets","interbank_interest_liabilities")):
                if sum(row.get(a,0) for row in rows)!=sum(row.get(l,0) for row in rows):
                    raise BalanceSheetError("interbank gross claims do not cancel")
            for field,expected in (("reserves",snapshot.bank["reserves"]),("principal",snapshot.bank_principal),
                    ("interest",snapshot.bank_interest),("allowance",sum(v for _,v in snapshot.loan_allowances)),
                    ("deposits",t["bank_deposit_liabilities_cents"]),("equity",snapshot.bank_equity)):
                if sum(row[field] for row in rows)!=expected:raise BalanceSheetError("bank sector aggregate mismatch")
            if sum(row.get("treasury_bill_assets",0) for row in rows)!=snapshot.bill_assets()-snapshot.bill_assets("issuer")-snapshot.household_bill_assets():raise BalanceSheetError("Treasury bill asset aggregate mismatch")
            if sum(row.get("central_bank_debt",0) for row in rows)!=snapshot.facility_debt():raise BalanceSheetError("issuer facility liability aggregate mismatch")
            if sorted(h for row in rows for h in row["owners"])!=snapshot.bank["owners"]:
                raise BalanceSheetError("individual bank owner allocation mismatch")
            be,_=_owner_residual(tuple(row["equity"] for row in rows),tuple(row["owners"] for row in rows),len(owned))
        owned=tuple(a+b for a,b in zip(owned,be,strict=True))
    public_equity=0
    if snapshot.public_slots is not None:
        if tuple(sorted(set(snapshot.public_slots)))!=snapshot.public_slots or any(type(f) is not int or not 0<=f<len(snapshot.firm_equity) or snapshot.owners[f] for f in snapshot.public_slots):raise BalanceSheetError("invalid public equity title")
        public_equity=sum(snapshot.firm_equity[f] for f in snapshot.public_slots);unowned-=public_equity
    if owned != snapshot.household_equity or unowned != snapshot.unowned_equity:
        raise BalanceSheetError("household equity allocation differs from owner registry")
    if (t["household_book_equity_cents"] + snapshot.unowned_equity + public_equity !=
            t["firm_total_book_equity_cents"]+snapshot.bank_equity):
        raise BalanceSheetError("household claims do not sum to firm equity")
    if snapshot.fiscal is not None:
        claims=[0]*len(snapshot.household_cash)
        for x in snapshot.fiscal["bonds"]:claims[x["holder"]]+=x["principal"]+x["coupon"]
        if tuple(claims)!=snapshot.bond_assets:raise BalanceSheetError("government debt and household bond assets differ")
    if (t["household_book_net_worth_cents"] + snapshot.government_cash + snapshot.issuer_treasury - sum(snapshot.bond_assets) - snapshot.bill_assets() +
            snapshot.unowned_equity + public_equity + (snapshot.public_capital_basis or 0) != t["national_book_net_worth_cents"]):
        raise BalanceSheetError("consolidated net worth double-counted assets or debts")
    if t["national_book_net_worth_cents"] != (t["total_money_cents"] + snapshot.issuer_treasury +
            t["firm_inventory_basis_cents"] + t["firm_capital_basis_cents"]+(snapshot.public_capital_basis or 0)-sum(v for _,v in snapshot.loan_allowances)-snapshot.facility_debt()-snapshot.bill_assets("issuer")-sum(snapshot.foreign)):
        raise BalanceSheetError("national assets do not reconcile")


def audit_book_period(opening: BookSnapshot, closing: State,
                      period: Period, scenario: Scenario) -> dict[str, int]:
    """Reconstruct financial and physical accounts, then verify equity change.

    Uses *only recorded transaction events* to compute historical-cost earnings;
    it does not read the engine's internal revenue, dividend, or COGS arrays.
    Supports legacy cash-only book values, but earnings roll-forward is only
    meaningful when the explicit historical-cost option is enabled.
    """
    if not closing.trace_enabled or closing.step != opening.step + 1:
        raise BalanceSheetError("requires consecutive fully traced periods")
    check_book_snapshot(opening)
    end_owners=tuple(tuple(int(h) for h in owners) for owners in closing.firm_owner_households)
    new_titles={event["record"]["slot"]:event["record"]
        for event in period.firm_identity_transactions
        if event["kind"]=="identity_open" and event["record"]["origin"]=="incorporation"}
    for f,(old,new) in enumerate(zip(opening.owners,end_owners,strict=True)):
        if old!=new:
            traded=any(e["status"]=="settled" and e["order"]["kind"]!="mark" and closing.firm_registry.records[e["order"]["firm_id"]].slot==f for e in period.metrics.get("equity_market_events",[]))
            if traded:continue
            if (scenario.firm_entry_mode!="incorporation_v1" or f not in new_titles or
                    tuple(new_titles[f]["owners"])!=new or
                    any(v[f] for v in (opening.firm_cash,opening.firm_inventory_basis,
                        opening.firm_capital_basis,opening.firm_debt,opening.inventory_units,opening.capital_units))):
                raise BalanceSheetError("firm ownership changed without funded new legal title")
    # Independently replay cash, loan principal, resource/finished-goods and
    # asset cost-basis movements before reading the closing balance sheet.
    audit_period(OpeningLedger(opening.household_cash, opening.household_savings,
                 opening.firm_cash, (opening.government_cash,),
                 opening.household_loan_assets, opening.firm_debt,
                 opening.bank['reserves'] if opening.bank is not None else None,opening.bank_principal,opening.deposit_mode,opening.household_notes,opening.issuer_treasury,opening.foreign), closing, period)
    audit_physical_period(PhysicalOpening(opening.inventory_units,
                 opening.firm_inventory_basis, opening.capital_units,
                 opening.firm_capital_basis, opening.prices, opening.resource,opening.logistics,opening.environment,
                 {"capital_units":opening.public_capital_units,"capital_basis_cents":opening.public_capital_basis} if opening.public_capital_basis is not None else None),
                 closing, period, scenario)
    if opening.fiscal is not None:
        from civitas.fiscal_audit import audit_fiscal
        audit_fiscal(opening,closing,period,scenario)
    elif period.fiscal_transactions:raise BalanceSheetError("unexpected fiscal event")
    end = capture_book_snapshot(closing, scenario)
    t = end.totals()
    remuneration=sum(r["cents"] for r in period.metrics.get("central_bank_operations",[])
                     if r["kind"]=="reserve_remuneration" and r["status"]=="settled")
    from civitas.central_bank_facility_period import net_issuance
    remuneration+=net_issuance(period.metrics.get("central_bank_operations",[]))
    from civitas.open_market_period import net_issuance as market_issuance
    remuneration+=market_issuance(period.metrics.get("central_bank_operations",[]))
    if t["total_money_cents"]+end.issuer_treasury != opening.totals()["total_money_cents"]+opening.issuer_treasury+remuneration:
        raise BalanceSheetError("period created or destroyed money")
    # Test each firm's net-worth identity using actual traced economic events.
    earnings = [0] * len(opening.firm_cash)
    dividend = [0] * len(earnings)
    defaults = [0] * len(earnings)
    wages = [0] * len(earnings)
    manufacturing_firms = set()
    if scenario.cost_basis_accounting_enabled:
        for event in period.physical_transactions:
            kind = event["kind"]
            if kind == "manufacture":
                manufacturing_firms.add(event["firm"])
            elif kind == "depreciate":
                earnings[event["firm"]] -= event["basis_cents"]
            elif kind == "firm_liquidation":
                earnings[event["firm"]] -= (event["inventory_basis_cents"] +
                                               event["capital_basis_cents"])
            elif kind in ("input_dispatch","intermediate_use"):
                earnings[event["supplier"]]-=event["seller_basis_cents"]
            elif kind in ("input_spoilage","input_disposal"):
                earnings[event["buyer"]]-=event["basis_cents"]
            elif kind=="shipment_disposal":
                earnings[event["buyer"]]-=event["cash_cents"]
            elif kind in ("salvage_inventory","salvage_capital"):
                earnings[event["seller"]]-=event["seller_basis_cents"]
            elif kind in ("consumer_sale","public_purchase","export_sale"):
                earnings[event["firm"]] -= event["basis_cents"]
            elif kind == "convert_capital" and event["supplier"] != event["buyer"]:
                earnings[event["supplier"]] -= event["basis_cents"]
    for event in period.transactions:
        reason, cents = event["reason"], event["cents"]
        if reason == "wages":
            wages[event["source_id"]] += cents
        elif reason in ("sale","fiscal_procurement","fiscal_capital_purchase","export_sale"):
            earnings[event["destination_id"]] += cents
        elif reason in ("capital_purchase","intermediate_purchase","firm_salvage_inventory","firm_salvage_capital"):
            earnings[event["destination_id"]] += cents
        elif reason in ("dividend", "firm_public_dividend", "uninsured_loss", "firm_opening_distribution", "firm_liquidation_distribution",
                        "firm_liquidation_escheat"):
            dividend[event["source_id"]] += cents
        elif reason in ("firm_capital_contribution","equity_primary_subscription"):
            earnings[event["destination_id"]] += cents
    for event in period.noncash_transactions:
        defaults[event["borrower_firm"]] += event["cents"]
    household_interest_net=[0]*len(opening.household_cash)
    for event in period.financial_transactions:
        if event["kind"]=="interest_accrual":
            earnings[event["borrower_firm"]]-=event["cents"]
            if event["lender_household"]>=0:household_interest_net[event["lender_household"]]+=event["cents"]
        elif event["kind"]=="interest_default":
            defaults[event["borrower_firm"]]+=event["cents"]
            if event["lender_household"]>=0:household_interest_net[event["lender_household"]]-=event["cents"]
    if scenario.deposit_resolution is not None:
        from civitas.resolution_audit import deltas
        for ident,delta in deltas(period.bank_transactions):
            k,i=ident.split(":")
            if k=="firm":earnings[int(i)]+=delta
    if scenario.cost_basis_accounting_enabled:
        for f in range(len(earnings)):
            if f not in manufacturing_firms:
                earnings[f] -= wages[f]
            expected = opening.firm_equity[f] + earnings[f] - dividend[f] + defaults[f]
            if expected != end.firm_equity[f]:
                raise BalanceSheetError(f"firm {f}: transaction-derived earnings do not reconcile equity")
    # Independent household cash+claim+ownership roll-forward. End-of-period
    # sale expenses consume household cash; savings moves and principal lending
    # are internal reallocations of a household's financial assets.
    net_household_flows = [0] * len(opening.household_cash)
    for event in period.transactions:
        reason, value = event["reason"], event["cents"]
        if reason in ("wages", "transfer", "dividend", "uninsured_loss", "firm_opening_distribution", "bank_owner_dividend",
                      "firm_liquidation_distribution","bank_distribution","fiscal_transfer","fiscal_public_wages","fiscal_unemployment_benefit","bank_demand_interest","bank_savings_interest"):
            net_household_flows[event["destination_id"]] += value
        elif reason=="equity_secondary_trade":
            net_household_flows[event["source_id"]]-=value
            net_household_flows[event["destination_id"]]+=value
        elif reason in ("wage_tax", "fiscal_social_contribution", "sale", "firm_capital_contribution","bank_capital_contribution","equity_primary_subscription"):
            net_household_flows[event["source_id"]] -= value
    losses: Counter[int] = Counter()
    for event in period.noncash_transactions:
        losses[event["lender_household"]] += event["cents"]
    if opening.bank is not None:
        for ev in period.bank_transactions:
            if ev["kind"]=="deposit_haircut":losses[ev["household"]]+=ev["cents"]
    if scenario.deposit_resolution is not None:
        from civitas.resolution_audit import deltas
        for ident,delta in deltas(period.bank_transactions):
            k,i=ident.split(":")
            if k in ("household","savings"):net_household_flows[int(i)]+=delta
    if opening.fiscal is not None:
        for ev in period.fiscal_transactions:
            if ev['kind']=='coupon_accrual':household_interest_net[ev['holder']]+=ev['cents']
            elif ev['kind'] in ('coupon_default','principal_default'):losses[ev['holder']]+=ev['cents']
    for row in period.metrics.get('central_bank_operations',[]):
        if row['kind']=='omo_household_trade' and row['status']=='settled':
            gain=row['cash']-row['face'];net_household_flows[row['seller']]+=gain;net_household_flows[row['buyer']]-=gain
        elif row['kind']=='omo_household_issue' and row['status']=='settled':
            net_household_flows[row['buyer']]+=row['face']-row['cash']  # bought at a discount, booked at face
    for h in range(len(opening.household_cash)):
        own_delta = end.household_equity[h] - opening.household_equity[h]
        expected = (opening.household_cash[h] + opening.household_savings[h] +(opening.household_notes[h] if opening.household_notes else 0)+
                    opening.household_loan_assets[h] + opening.household_equity[h] +
                    net_household_flows[h] + own_delta - losses[h]+household_interest_net[h]+
                    (opening.household_interest[h] if opening.next_loan_id is not None else 0)+
                    (opening.bank["deposits"][h] if opening.bank is not None else 0)+(opening.bond_assets[h] if opening.fiscal is not None else 0)+opening.household_bill_assets(h))
        actual = (end.household_cash[h] + end.household_savings[h] +(end.household_notes[h] if end.household_notes else 0)+
                  end.household_loan_assets[h] + end.household_equity[h]+(end.household_interest[h] if end.next_loan_id is not None else 0)+(end.bank["deposits"][h] if end.bank is not None else 0)+(end.bond_assets[h] if end.fiscal is not None else 0)+end.household_bill_assets(h))
        if expected != actual:
            raise BalanceSheetError(f"household {h}: financial/owner net-worth roll-forward differs")
    before = opening.totals()
    report = {"step": end.step, "households": len(end.household_cash),
            "firms": len(end.firm_cash),
            "book_equity_discrepancy_cents": 0,
            "household_book_net_worth_cents": t["household_book_net_worth_cents"],
            "national_book_net_worth_cents": t["national_book_net_worth_cents"],
            "national_book_net_worth_change_cents": (t["national_book_net_worth_cents"] -
                                                      before["national_book_net_worth_cents"]),
            "unowned_equity_cents": t["unowned_firm_equity_cents"],
            "credit_stock_cents": t["firm_loan_liabilities_cents"],
            "asset_basis_total_cents": t["firm_inventory_basis_cents"] +
                                        t["firm_capital_basis_cents"] + (end.public_capital_basis or 0)}
    if period.book_balance_report is not None and period.book_balance_report != report:
        raise BalanceSheetError("saved balance-sheet report disagrees with independent replay")
    return report
