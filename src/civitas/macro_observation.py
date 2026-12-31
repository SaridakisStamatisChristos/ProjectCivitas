"""Version 1 fixed-base macro observations. No empirical GDP/CPI claims.

Current-price cash flows, noncash capital conversion, book residuals, and
fixed-reference-price quantities are separate. All monetary sums use Python
integers; only the explicitly labeled turnover ratio is floating point.
"""


from civitas.ledger_audit import NONCASH_WRITE_OFF


def transaction_flows(cash_events, physical_events):
    reasons = {}
    gross = 0
    for event in cash_events:
        cents = int(event["cents"])
        if cents < 0:
            raise AssertionError("negative cash event")
        gross += cents
        reason = event["reason"]
        reasons[reason] = reasons.get(reason, 0) + cents
    own, external = 0, 0
    for event in physical_events:
        if event["kind"] == "convert_capital":
            if event["supplier"] == event["buyer"]:
                own += int(event["price_cents"])
            else:
                external += int(event["price_cents"])
    if external != reasons.get("capital_purchase", 0):
        raise AssertionError("capital conversion cash mismatch")
    consumer = reasons.get("sale", 0)
    intermediate = reasons.get("intermediate_purchase", 0)
    savings_in = reasons.get("savings_deposit", 0)
    savings_out = reasons.get("savings_withdrawal", 0)
    return {
        "macro_nominal_consumption_cents": consumer,
        "macro_external_capital_purchase_cents": external,
        "macro_own_capital_conversion_quote_cents": own,
        "macro_nominal_final_use_ex_inventory_cents": consumer + external + own,
        "macro_intermediate_purchase_cents": intermediate,
        "macro_market_purchase_cash_cents": consumer + intermediate + external,
        "macro_gross_cash_transfer_cents": gross,
        "macro_savings_internal_transfer_cents": savings_in + savings_out,
        "macro_savings_deposit_less_withdrawal_cents": savings_in - savings_out,
    }


def sector_accounts(book):
    """Standalone institutional sectors; ownership residuals may be signed."""
    def value(key):
        return book.get(key, 0)
    def row(assets, liabilities, equity):
        if assets != liabilities + equity:
            raise AssertionError("sector balance sheet mismatch")
        return {"assets_cents": assets, "liabilities_cents": liabilities, "equity_cents": equity}
    h = value("household_cash_cents") + value("household_savings_cents") + value("household_currency_cents")
    h += value("household_loan_assets_cents") + value("household_interest_assets_cents")
    h += (0 if book.get("deposit_mode") else value("household_deposit_assets_cents")) + value("household_bond_assets_cents")
    h += value("household_book_equity_cents")+value("market_household_bill_assets_cents")
    f = value("firm_cash_cents") + value("firm_inventory_basis_cents") + value("firm_capital_basis_cents")
    fd = value("firm_loan_liabilities_cents") + value("firm_interest_liabilities_cents")
    bank = value("bank_reserves_cents") + value("bank_loan_assets_cents") + value("bank_interest_assets_cents") - value("bank_loan_loss_allowance_cents")
    bank += value("market_bank_bill_assets_cents")
    deposits = value("bank_deposit_liabilities_cents")
    facility_debt = value("central_bank_facility_liabilities_cents")
    treasury_debt = value("government_bond_principal_cents") + value("government_coupon_payable_cents") + value("market_treasury_bill_debt_cents")
    government = value("government_cash_cents") + value("issuer_treasury_deposit_cents") + value("government_public_capital_basis_cents")
    financial_assets = (value("household_loan_assets_cents") + value("household_interest_assets_cents")
                        + value("household_deposit_assets_cents") + value("household_bond_assets_cents")
                        + value("bank_loan_assets_cents") + value("bank_interest_assets_cents"))
    if book.get("deposit_mode"):
        financial_assets += value("firm_deposit_assets_cents")+value("treasury_deposit_assets_cents")+value("foreign_deposit_assets_cents")
    financial_assets += value("market_bank_bill_assets_cents") + value("market_issuer_bill_assets_cents")+value("market_household_bill_assets_cents")
    financial_liabilities = fd + deposits + treasury_debt
    if financial_assets != financial_liabilities:
        raise AssertionError("consolidated financial claims do not cancel")
    unowned = value("unowned_firm_equity_cents")
    consolidated = h + government - treasury_debt + unowned
    if consolidated != value("national_book_net_worth_cents"):
        raise AssertionError("consolidated book net worth mismatch")
    return {
        "households": row(h, 0, value("household_book_net_worth_cents")),
        "nonfinancial_firms": row(f, fd, value("firm_total_book_equity_cents")),
        "commercial_bank": row(bank, deposits+facility_debt, value("bank_book_equity_cents")),
        "treasury": row(government, treasury_debt, government - treasury_debt),
        "financial_claims_cents": financial_assets+facility_debt,
        **({"loan_valuation_adjustment_cents":-value("bank_loan_loss_allowance_cents")} if book.get("deposit_mode") else {}),
        "unassigned_ownership_residual_cents": unowned,
        "consolidated_book_net_worth_cents": consolidated,
        "base_money_cents": value("total_money_cents"),
        "broad_money_cents": (deposits-value("government_cash_cents")-value("foreign_deposit_assets_cents")+value("household_currency_cents") if book.get("deposit_mode") else
            value("total_money_cents") - government - value("bank_reserves_cents") + deposits),
    }


def reference_quantities(scenario, metrics, opening, closing):
    """Exact commodity stock/flow bridge at fixed scenario reference quotes.

    Reference prices are per storage quantum. Output net of intermediate use
    equals final consumption + capital conversion + inventory change + loss.
    This is a synthetic production-volume proxy, not calibrated GDP.
    """
    refs = {}
    catalog = scenario.commodity_catalog
    nf = scenario.firms_per_sector
    for k, sector in enumerate(scenario.sectors):
        cid = catalog["sector_outputs"][k] if catalog is not None else sector.name
        if catalog is None:
            op = sum(opening["firm_inventory_units"][k*nf:(k+1)*nf])
            cl = sum(closing["firm_inventory_units"][k*nf:(k+1)*nf])
        else:
            op = metrics["commodity_opening_balances"][cid]
            cl = metrics["commodity_closing_balances"][cid]
        produced = metrics["production_by_sector"][sector.name]
        consumed = metrics["consumption_by_sector"][sector.name]
        government = metrics.get("government_final_consumption_by_sector",{}).get(sector.name,0)
        intermediate = metrics.get("intermediate_inputs_used", {}).get(cid, 0)
        conversion = closing["cumulative_goods_converted"][k] - opening["cumulative_goods_converted"][k]
        if scenario.public_budget is not None and sector.name==scenario.capital_input_sector:
            conversion+=metrics["government_public_capital_added_units"]
        scrap = closing["cumulative_inventory_scrapped"][k] - opening["cumulative_inventory_scrapped"][k]
        waste = closing["cumulative_input_waste"][k] - opening["cumulative_input_waste"][k]
        if min(produced, consumed, intermediate, conversion, scrap, waste, op, cl) < 0:
            raise AssertionError("negative physical flow or stock")
        exports = metrics.get("export_units", 0) if k == len(scenario.sectors) - 1 else 0
        if produced - intermediate - consumed - government - exports - conversion - scrap - waste != cl - op:
            raise AssertionError("reference quantity bridge mismatch: " + cid)
        refs[cid] = dict(reference_price_cents=sector.price_cents, production=produced,
                         intermediate_use=intermediate, consumption=consumed, conversion=conversion,
                         inventory_change=cl-op, losses=scrap+waste)
        if scenario.public_budget is not None:refs[cid]["government_consumption"]=government
        if "export_units" in metrics:refs[cid]["exports"]=exports
    def priced(key):
        return sum(row[key]*row["reference_price_cents"] for row in refs.values())
    gross = priced("production")
    inputs = priced("intermediate_use")
    net = gross - inputs
    return refs, {
        "macro_reference_gross_output_cents": gross,
        "macro_reference_intermediate_use_cents": inputs,
        "macro_reference_net_output_cents": net,
        "macro_reference_consumption_cents": priced("consumption"),
        "macro_reference_capital_formation_cents": priced("conversion"),
        "macro_reference_inventory_change_cents": priced("inventory_change"),
        "macro_reference_goods_losses_cents": priced("losses"),
        "macro_reference_net_after_goods_losses_cents": net - priced("losses"),
    }


def observe_macro(scenario, period, execution_quotes):
    m = period.metrics
    chronology = m["macro_chronology"]
    opening, closing = chronology["opening"], chronology["closing"]
    op, cl = sector_accounts(opening["book"]), sector_accounts(closing["book"])
    if scenario.central_bank_enabled:
        for sector, snapshot in ((op,opening),(cl,closing)):
            issuer=snapshot["central_bank"]
            if (issuer["reserve_liabilities_minor"]!=snapshot["book"]["bank_reserves_cents"] or issuer["base_minor"]!=sector["base_money_cents"]
                    or issuer["currency_liabilities_minor"]!=snapshot["book"]["household_currency_cents"]
                    or issuer["treasury_deposits_minor"]!=snapshot["book"]["issuer_treasury_deposit_cents"]):
                raise AssertionError("central bank reserve projection differs")
            if issuer["assets_minor"]!=snapshot["book"].get("central_bank_facility_liabilities_cents",0)+snapshot["book"].get("market_issuer_bill_assets_cents",0):
                raise AssertionError("issuer facility asset/liability bridge differs")
            sector["central_bank"]=issuer
            # Existing national measure is the non-issuer book wealth. The
            # opening issuer deficit cancels the endowed settlement assets.
            sector["consolidated_including_issuer_cents"]=sector["consolidated_book_net_worth_cents"]+issuer["equity_minor"]
    flows = transaction_flows(period.transactions, period.physical_transactions)
    if (flows["macro_nominal_consumption_cents"] != m["sales_cents"]
            or flows["macro_external_capital_purchase_cents"] != m["capital_interfirm_purchases_cents"]
            or flows["macro_external_capital_purchase_cents"] + flows["macro_own_capital_conversion_quote_cents"] != m["capital_investment_goods_value_cents"]
            or flows["macro_intermediate_purchase_cents"] != m.get("intermediate_purchases_cents", 0)):
        raise AssertionError("macro flows disagree with engine cash or conversion totals")
    cash_total = sum(v["cents"] for reason, v in period.journal.items()
                     if reason != NONCASH_WRITE_OFF)
    noncash_total = sum(e["cents"] for e in period.noncash_transactions)
    if noncash_total != period.journal.get(NONCASH_WRITE_OFF, {}).get("cents", 0):
        raise AssertionError("macro noncash writeoff disagrees with journal")
    if flows["macro_gross_cash_transfer_cents"] != cash_total:
        raise AssertionError("macro transfer volume disagrees with journal")
    if scenario.deposit_resolution is not None:
        # Specialized protection events are genuine treasury-funded transfers;
        # deposit haircuts are noncash revaluations, not purchase volume.
        paid=sum(e["paid"] for e in period.bank_transactions if e["kind"]=="funded_deposit_protection")
        if paid!=m["bank_protection_paid_cents"]:raise AssertionError("protection flow differs")
        flows["macro_gross_cash_transfer_cents"]+=paid
    refs, real = reference_quantities(scenario, m, opening, closing)
    if scenario.public_budget is not None:
        public=sum(r["government_consumption"]*r["reference_price_cents"] for r in refs.values())
        nominal_public=sum(e["cents"] for e in period.transactions if e["reason"]=="fiscal_procurement")
        real["macro_reference_government_consumption_cents"]=public
        flows["macro_nominal_government_consumption_cents"]=nominal_public
        investment=sum(e["cents"] for e in period.transactions if e["reason"]=="fiscal_capital_purchase")
        flows["macro_nominal_government_investment_cents"]=investment
        real["macro_reference_government_investment_cents"]=sum(q.price_cents for q in scenario.sectors if q.name==scenario.capital_input_sector)*m["government_public_capital_added_units"]
        flows["macro_nominal_final_use_ex_inventory_cents"]+=nominal_public+investment
        flows["macro_market_purchase_cash_cents"]+=nominal_public+investment
    if "export_units" in m:
        # Net output values goods at reference prices, imported inputs included; subtracting those
        # at their genesis price gives the volume measure comparable with real GDP.
        from civitas.foreign import policy as foreign_policy
        p = foreign_policy(scenario)
        made = sum(int(e["resource_units"]) for e in period.physical_transactions if e["kind"] == "manufacture")
        real["macro_reference_exports_cents"] = sum(r["exports"]*r["reference_price_cents"] for r in refs.values())
        real["macro_reference_imports_cents"] = made*(p["energy_cents_per_unit"]+p["other_cents_per_unit"])
        flows["macro_nominal_final_use_ex_inventory_cents"] += m["export_sales_cents"]-m["import_payments_cents"]
        flows["macro_market_purchase_cash_cents"] += m["export_sales_cents"]
    if scenario.portfolio_policy is not None or scenario.investment_policy is not None:
        # Fixed-reference production-account saving proxy. No government final
        # consumption or foreign sector is represented in this regime. Losses
        # of goods are a separate volume adjustment, not consumption.
        gross=real['macro_reference_net_output_cents']-real['macro_reference_consumption_cents']-real.get('macro_reference_government_consumption_cents',0)-real.get('macro_reference_exports_cents',0)
        expected=real['macro_reference_capital_formation_cents']+real['macro_reference_inventory_change_cents']+real['macro_reference_goods_losses_cents']
        if gross!=expected:raise AssertionError('gross reference saving allocation differs')
        ref=next(s.price_cents for s in scenario.sectors if s.name==scenario.capital_input_sector) if scenario.capital_enabled else 0
        depreciation=ref*m['capital_depreciated_units'];scrap=ref*m.get('firm_liquidation_capital_units',0)
        real.update(macro_reference_gross_saving_cents=gross,macro_reference_net_saving_cents=gross-depreciation,
                    macro_reference_capital_consumption_cents=depreciation,macro_reference_capital_scrap_cents=scrap,
                    macro_reference_net_capital_formation_cents=real['macro_reference_capital_formation_cents']-depreciation)
    denom = op["broad_money_cents"] + cl["broad_money_cents"]
    # Purchases only: excludes wages, taxes, asset resale, financial and internal transfers.
    turnover = 2*flows["macro_market_purchase_cash_cents"]/denom if denom else None
    nominal_output = sum(int(e["units"])*int(execution_quotes[e["firm"]])
                         for e in period.physical_transactions if e["kind"] == "manufacture")
    return {
        **flows, **real,
        "macro_nominal_gross_output_quote_cents": nominal_output,
        "macro_market_turnover_ratio": turnover,
        "macro_base_money_cents": cl["base_money_cents"],
        "macro_broad_money_cents": cl["broad_money_cents"],
        "macro_disposable_income_less_consumption_cents":
            m["disposable_income_total_cents"] - flows["macro_nominal_consumption_cents"],
        "macro_accounts": {
            "schema_version": 1, "opening": op, "closing": cl,
            "reference_quantities": refs,
            "turnover_undefined_reason": "zero mean broad money" if not denom else None,
            "measurement_boundary": ("endogenous deposit model; issuer reserves; synthetic reference quotes"
                if opening["book"].get("deposit_mode") else "fixed-base model; synthetic reference quotes; no currency issuer account"),
        },
    }
