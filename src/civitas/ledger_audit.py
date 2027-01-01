"""Independent, transaction-by-transaction monetary and credit ledger auditor.

This module intentionally does not call State.transfer, the engine's journal
accounting helpers, or its financial reconciliation equations. The opening
snapshot, immutable event evidence, final state, and period aggregates must
agree *per participant*, not only in their grand totals.

Scope: cash/savings/treasury transfers, bilateral principal and noncash loan
writeoffs. Physical stock and historical-cost valuations remain independently
validated by the simulation engine and are not claimed to be part of this
monetary journal. Do not confuse this with a general-purpose double-entry
financial accounting standard.
"""
from __future__ import annotations
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from civitas.state import State
    from civitas.engine import Period

I64_MAX = 2**63 - 1

# Reason -> (source-account kind, destination-account kind). Explicit rules
# prevent a mislabeled payment from passing an aggregate reconciliation.
TRANSFER_RULES = {
    "wages": ("firm", "household"),
    "wage_tax": ("household", "government"),
    "transfer": ("government", "household"),
    "sale": ("household", "firm"),
    "capital_purchase": ("firm", "firm"),
    "intermediate_purchase": ("firm","firm"),
    "resource_fee": ("firm", "government"),
    "import_payment": ("firm", "foreign"),
    "export_sale": ("foreign", "firm"),
    "dividend": ("firm", "household"),
    "firm_public_dividend": ("firm","government"),
    "firm_opening_distribution": ("firm","household"),
    "uninsured_loss": ("firm","household"),
    "bank_owner_dividend": ("bank","household"),
    "savings_deposit": ("household", "savings"),
    "savings_withdrawal": ("savings", "household"),
    "loan_origination": ("savings", "firm"),
    "loan_repayment": ("firm", "savings"),
    "loan_interest_payment": ("firm", "savings"),
    "bank_capital_contribution":("household","bank"),
    "bank_deposit":("household","bank"),
    "equity_primary_subscription":("household","firm"),
    "equity_secondary_trade":("household","household"),
    "bank_demand_interest":("bank","household"),
    "bank_savings_interest":("bank","savings"),
    "bank_withdrawal":("bank","household"),
    "bank_distribution":("bank","household"),
    "bank_loan_origination":("bank","firm"),
    "bank_loan_repayment":("firm","bank"),
    "bank_interest_payment":("firm","bank"),
    "fiscal_bond_issue":("savings","government"),
    "fiscal_coupon_payment":("government","savings"),
    "fiscal_principal_payment":("government","savings"),
    "fiscal_transfer":("government","household"),
    "fiscal_procurement":("government","firm"),
    "fiscal_capital_purchase":("government","firm"),
    "fiscal_public_wages":("government","household"),
    "fiscal_social_contribution":("household","government"),
    "fiscal_unemployment_benefit":("government","household"),
    "firm_capital_contribution": ("household", "firm"),
    "firm_liquidation_distribution": ("firm", "household"),
    "firm_liquidation_escheat": ("firm", "government"),
    "firm_salvage_inventory": ("firm","firm"),
    "firm_salvage_capital": ("firm","firm"),
}
NONCASH_WRITE_OFF = "loan_default_noncash"

# Only exact, integer metrics with an established one-to-one journal mapping.
REASON_METRICS = {
    "wages": "household_gross_wages_cents",
    "wage_tax": "government_tax_revenue_cents",
    "transfer": "government_transfer_cents",
    "sale": "sales_cents",
    "capital_purchase": "capital_interfirm_purchases_cents",
    "intermediate_purchase": "intermediate_purchases_cents",
    "resource_fee": "government_resource_fee_cents",
    "import_payment": "import_payments_cents",
    "export_sale": "export_sales_cents",
    "dividend": "dividends_cents",
    "firm_public_dividend": "firm_public_dividends_cents",
    "firm_opening_distribution": "firm_opening_distribution_cents",
    "uninsured_loss": "uninsured_loss_cents",
    "bank_owner_dividend": "bank_owner_dividends_cents",
    "savings_deposit": "household_savings_deposited_cents",
    "savings_withdrawal": "household_savings_withdrawn_cents",
    "loan_origination": "loan_origination_cents",
    "loan_repayment": "loan_repayment_cents",
    "loan_interest_payment": "interest_paid_cents",
    "bank_capital_contribution":"bank_capital_contributions_cents",
    "bank_deposit":"bank_deposits_cents",
    "equity_primary_subscription":"equity_primary_subscription_cents",
    "equity_secondary_trade":"equity_secondary_trade_cents",
    "bank_demand_interest":"bank_demand_interest_cents",
    "bank_savings_interest":"bank_savings_interest_cents",
    "bank_withdrawal":"bank_withdrawals_cents",
    "bank_distribution":"bank_distributions_cents",
    "bank_loan_origination":"bank_loan_origination_cents",
    "bank_loan_repayment":"bank_loan_repayment_cents",
    "bank_interest_payment":"bank_interest_paid_cents",
    "fiscal_bond_issue":"fiscal_bond_issuance_cents",
    "fiscal_coupon_payment":"fiscal_coupon_payment_cents",
    "fiscal_principal_payment":"fiscal_principal_payment_cents",
    "fiscal_transfer":"fiscal_transfer_cents",
    "fiscal_procurement":"fiscal_procurement_cents",
    "fiscal_capital_purchase":"fiscal_public_investment_cents",
    "fiscal_public_wages":"fiscal_public_wages_cents",
    "fiscal_social_contribution":"fiscal_social_contributions_cents",
    "fiscal_unemployment_benefit":"fiscal_unemployment_benefits_cents",
    "firm_capital_contribution": "firm_reentry_contributions_cents",
    "firm_liquidation_distribution": "firm_liquidation_distributions_cents",
    "firm_liquidation_escheat": "firm_liquidation_escheat_cents",
    "firm_salvage_inventory": "firm_salvage_inventory_sales_cents",
    "firm_salvage_capital": "firm_salvage_capital_sales_cents",
    NONCASH_WRITE_OFF: "loan_defaults_cents",
}


class LedgerAuditError(AssertionError):
    """A monetary transfer, credit claim or journal fails independent replay."""


@dataclass(frozen=True)
class OpeningLedger:
    household: tuple[int, ...]
    savings: tuple[int, ...]
    firm: tuple[int, ...]
    government: tuple[int, ...]
    household_claims: tuple[int, ...]
    firm_debts: tuple[int, ...]
    bank_reserves: int | None = None
    bank_principal: int = 0
    deposit_mode: bool = False
    household_notes: tuple[int,...] = ()
    issuer_treasury: int = 0
    foreign: tuple[int, ...] = ()


@dataclass(frozen=True)
class LedgerAuditReport:
    transfer_count: int
    transfer_cents: int
    noncash_writeoff_count: int
    noncash_writeoff_cents: int
    outstanding_claims_cents: int
    money_stock_cents: int


def capture_opening(state: State) -> OpeningLedger:
    """Make a disjoint initial snapshot; the engine may mutate State in place."""
    return OpeningLedger(
        household=tuple(int(v) for v in state.household_cash),
        savings=tuple(int(v) for v in state.household_savings),
        firm=tuple(int(v) for v in state.firm_cash),
        government=(int(state.gov_cash),),
        household_claims=tuple(int(v) for v in state.household_loan_assets_cents),
        firm_debts=tuple(int(v) for v in state.firm_loan_liabilities_cents),
        bank_reserves=state.bank.reserves if state.bank is not None else None,
        bank_principal=state.bank.principal(state) if state.bank is not None else 0,
        deposit_mode=state.deposit_bridge is not None,
        household_notes=state.deposit_bridge.household_notes(len(state.household_cash)) if state.deposit_bridge is not None else (),
        issuer_treasury=state.deposit_bridge.treasury_balance() if state.deposit_bridge is not None else 0,
        foreign=() if state.foreign_cash is None else (int(state.foreign_cash),),
    )


def _checked_amount(value: object) -> int:
    if type(value) is not int or not 0 < value <= I64_MAX:
        raise LedgerAuditError("ledger amount must be a positive signed-int64 integer")
    return value


def audit_period(opening: OpeningLedger, closing: State, period: Period) -> LedgerAuditReport:
    """Replay all traced transfers, then reconcile journal, credit and metrics.

    Requires a *complete* trace for the period. An absent trace is not a
    successful audit, even if no money moved: callers must explicitly enable
    tracing, and must provide matching journal totals for any events.
    """
    if not closing.trace_enabled:
        raise LedgerAuditError("transaction tracing must be enabled for independent audit")
    accounts = {
        "household": list(opening.household),
        "savings": list(opening.savings),
        "firm": list(opening.firm),
        "government": list(opening.government),
    }
    if opening.foreign:accounts["foreign"]=list(opening.foreign)
    if opening.bank_reserves is not None:accounts['bank']=[opening.bank_reserves]
    bank_principal=opening.bank_principal
    claims = list(opening.household_claims)
    debts = list(opening.firm_debts)
    if len(claims) != len(accounts["household"]) or len(debts) != len(accounts["firm"]):
        raise LedgerAuditError("opening credit dimensions differ from cash account dimensions")
    transfer_totals: Counter[str] = Counter()
    transfer_counts: Counter[str] = Counter()
    total_cents = 0
    for number, tx in enumerate(period.transactions):
        if type(tx) is not dict or set(tx) != {
            "source", "source_id", "destination", "destination_id", "cents", "reason"
        }:
            raise LedgerAuditError(f"transaction {number}: unexpected schema")
        reason = tx["reason"]
        rule = TRANSFER_RULES.get(reason)
        if rule is None or (tx["source"], tx["destination"]) != rule:
            raise LedgerAuditError(f"transaction {number}: incorrect payment classification")
        src, dst = rule
        if src not in accounts or dst not in accounts:raise LedgerAuditError("unavailable account kind")
        sid, did = tx["source_id"], tx["destination_id"]
        if (type(sid) is not int or type(did) is not int or
                not 0 <= sid < len(accounts[src]) or not 0 <= did < len(accounts[dst])):
            raise LedgerAuditError(f"transaction {number}: account ID out of bounds")
        if src == dst and sid == did:
            raise LedgerAuditError(f"transaction {number}: no-op transfer must not be recorded")
        if reason in ("savings_deposit", "savings_withdrawal") and sid != did:
            raise LedgerAuditError(f"transaction {number}: savings moved to a different household")
        cents = _checked_amount(tx["cents"])
        creation=opening.deposit_mode and reason in ("bank_loan_origination","bank_demand_interest","bank_savings_interest","bank_owner_dividend")
        destruction=opening.deposit_mode and reason in ("bank_loan_repayment","bank_interest_payment")
        if opening.deposit_mode and (src=="bank" or dst=="bank") and not (creation or destruction):
            raise LedgerAuditError("unexpected legacy reserve transfer in deposit regime")
        if not creation and accounts[src][sid] < cents:
            raise LedgerAuditError(f"transaction {number}: source cannot fund transfer")
        if not destruction and accounts[dst][did] > I64_MAX - cents:
            raise LedgerAuditError(f"transaction {number}: recipient would overflow")
        if not creation:accounts[src][sid] -= cents
        if not destruction:accounts[dst][did] += cents
        if reason == "loan_origination":
            if claims[sid] > I64_MAX - cents or debts[did] > I64_MAX - cents:
                raise LedgerAuditError("credit principal would exceed signed-int64 storage")
            claims[sid] += cents
            debts[did] += cents
        elif reason=="bank_loan_origination":
            bank_principal+=cents;debts[did]+=cents
        elif reason=="bank_loan_repayment":
            bank_principal-=cents;debts[sid]-=cents
            if bank_principal<0 or debts[sid]<0:raise LedgerAuditError("bank principal overpayment")
        elif reason == "loan_repayment":
            if claims[did] < cents or debts[sid] < cents:
                raise LedgerAuditError("principal repayment exceeds outstanding claims")
            claims[did] -= cents
            debts[sid] -= cents
        transfer_totals[reason] += cents
        transfer_counts[reason] += 1
        total_cents += cents

    if opening.deposit_mode:
        from civitas.resolution_audit import deltas
        for ident,delta in deltas(period.bank_transactions):
            kind,idx=ident.split(":");idx=int(idx)
            if kind=='firm':
                if idx not in period.firm_period_ids:raise LedgerAuditError("unknown legal resolution debtor")
                idx=period.firm_period_ids.index(idx)
            if kind not in ("household","savings","firm","government") or not 0<=idx<len(accounts[kind]):
                raise LedgerAuditError("invalid bank resolution account")
            accounts[kind][idx]+=delta
            if not 0<=accounts[kind][idx]<=I64_MAX:raise LedgerAuditError("resolution account out of bounds")
    notes=list(opening.household_notes);treasury=opening.issuer_treasury
    if notes:
        from civitas.central_bank_period import audit_cash
        treasury=audit_cash(accounts,notes,treasury,period)
        if tuple(notes)!=closing.deposit_bridge.household_notes(len(notes)) or treasury!=closing.deposit_bridge.treasury_balance():
            raise LedgerAuditError("issuer holdings differ from replay")
    elif "central_bank_operations" in period.metrics:raise LedgerAuditError("unexpected central bank operations")
    noncash = period.noncash_transactions
    if not isinstance(noncash, list):
        raise LedgerAuditError("noncash transaction evidence must be a list")
    noncash_total = 0
    for number, event in enumerate(noncash):
        if (type(event) is not dict or set(event) != {
            "reason", "lender_household", "borrower_firm", "cents"
        } or event["reason"] != NONCASH_WRITE_OFF):
            raise LedgerAuditError(f"noncash event {number}: unexpected schema or reason")
        h, f = event["lender_household"], event["borrower_firm"]
        if (type(h) is not int or type(f) is not int or
                not (h==-1 if opening.bank_reserves is not None else 0<=h<len(claims)) or not 0 <= f < len(debts)):
            raise LedgerAuditError(f"noncash event {number}: creditor/debtor out of bounds")
        cents = _checked_amount(event["cents"])
        if h==-1:bank_principal-=cents
        else:claims[h]-=cents
        debts[f] -= cents
        noncash_total += cents
    if any(x < 0 or x > I64_MAX for x in claims + debts):
        raise LedgerAuditError("negative or overflowing credit principal during replay")

    # Strongest check: one integer equality for *every* monetary account and
    # *every* lender claim / borrower debt; aggregate totals are not enough.
    expected = {
        **accounts,
        "household_claims": claims,
        "firm_debts": debts,
    }
    actual = {
        "household": [int(x) for x in closing.household_cash],
        "savings": [int(x) for x in closing.household_savings],
        "firm": [int(x) for x in closing.firm_cash],
        "government": [int(closing.gov_cash)],
        "household_claims": [int(x) for x in closing.household_loan_assets_cents],
        "firm_debts": [int(x) for x in closing.firm_loan_liabilities_cents],
    }
    if opening.foreign:actual['foreign']=[int(closing.foreign_cash)]
    if opening.bank_reserves is not None:
        actual['bank']=[closing.bank.reserves]
        if bank_principal!=closing.bank.principal(closing):raise LedgerAuditError('bank loan assets differ')
    for kind, calculated in expected.items():
        if calculated != actual[kind]:
            raise LedgerAuditError(f"{kind}: replay disagrees with closing state")

    if type(period.journal) is not dict:
        raise LedgerAuditError("journal must be a mapping")
    reconstructed = {reason: {"cents": transfer_totals[reason], "count": transfer_counts[reason]}
                     for reason in transfer_totals}
    if noncash:
        reconstructed[NONCASH_WRITE_OFF] = {"cents": noncash_total, "count": len(noncash)}
    for reason, item in period.journal.items():
        if (reason not in REASON_METRICS or type(item) is not dict or
                set(item) != {"cents", "count"} or
                type(item["cents"]) is not int or type(item["count"]) is not int or
                item["cents"] < 0 or item["count"] < 0):
            raise LedgerAuditError("journal contains an unrecognized or malformed entry")
    if reconstructed != period.journal:
        raise LedgerAuditError("journal count/reason/amount differs from underlying events")

    for reason, field in REASON_METRICS.items():
        measured = noncash_total if reason == NONCASH_WRITE_OFF else transfer_totals[reason]
        if reason=='wages':measured+=transfer_totals['fiscal_public_wages']
        if reason in ('loan_origination','loan_repayment'):measured+=transfer_totals['bank_'+reason]
        if reason=='loan_interest_payment':measured+=transfer_totals['bank_interest_payment']
        if (field not in period.metrics and measured == 0 and
                (reason.startswith('firm_') or reason.startswith('bank_') or reason.startswith('fiscal_') or reason.startswith('equity_') or reason in ('intermediate_purchase','loan_interest_payment','import_payment','export_sale','uninsured_loss'))):
            continue
        if type(period.metrics.get(field)) is not int or period.metrics[field] != measured:
            raise LedgerAuditError(f"metric {field} differs from underlying transactions")
    total_money = accounts["bank"][0]+sum(notes) if opening.deposit_mode else sum(sum(values) for values in accounts.values())
    if opening.deposit_mode:
        broad=sum(sum(accounts[k]) for k in ("household","savings","firm"))+sum(notes)
        if period.metrics.get("broad_money_cents")!=broad or period.metrics.get("base_money_cents")!=total_money:
            raise LedgerAuditError("deposit monetary aggregates differ from independent replay")
    if period.metrics.get("total_money_cents") != total_money:
        raise LedgerAuditError("reported monetary stock differs from replay")
    if period.metrics.get("household_loan_assets_cents") != sum(claims):
        raise LedgerAuditError("reported household loan claims differ from replay")
    if period.metrics.get("firm_loan_liabilities_cents") != sum(debts):
        raise LedgerAuditError("reported firm loan liabilities differ from replay")
    if sum(claims)+bank_principal != sum(debts):
        raise LedgerAuditError("lender assets and borrower debts differ")
    return LedgerAuditReport(
        transfer_count=len(period.transactions), transfer_cents=total_cents,
        noncash_writeoff_count=len(noncash), noncash_writeoff_cents=noncash_total,
        outstanding_claims_cents=sum(claims), money_stock_cents=total_money,
    )
