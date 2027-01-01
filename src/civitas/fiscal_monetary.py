"""M7.4 explicit fiscal financing and independent issuer regime boundaries.

Only market-financed primary issuance is implemented. Secondary issuer
purchases can be permitted or prohibited; secured facilities require a
separate explicit authorization. Sweeps use Treasury's existing own cash.
Ratios use observed model-period flows, not annualized empirical GDP.
"""
from civitas.monetary_ledger import bounded


def validate(c):
    p=c.fiscal_monetary_regime
    if p is None:return
    if c.public_budget is None or not c.central_bank_enabled or type(p) is not dict or set(p)!={'schema_version','mode','primary_financing','facilities_permitted'}:raise ValueError('explicit fiscal-monetary regime requires public budget and issuer')
    bounded(p['schema_version'],'fiscal monetary regime version',1,1)
    if p['mode'] not in ('independent_market_finance','secondary_market_support') or p['primary_financing']!='market_only' or type(p['facilities_permitted']) is not bool:raise ValueError('unsupported fiscal financing or monetary authority')
    if not p['facilities_permitted'] and c.central_bank_facility is not None:raise ValueError('issuer facilities forbidden by fiscal-monetary regime')


def blocked(regime,kind):
    return regime is not None and regime['mode']=='independent_market_finance' and kind=='omo_buy'


def observations(c,p):
    m=p.metrics;regime=c.fiscal_monetary_regime;statement=m['public_cash_statement'];macro=m['macro_accounts'];chron=m['macro_chronology']
    op={};cl={}
    for key,output in [('opening',op),('closing',cl)]:
        treasury=macro[key]['treasury'];issuer=macro[key]['central_bank'];book=chron[key]['book'];issuer_claim=book.get('market_issuer_bill_assets_cents',0);issuer_cash=book['issuer_treasury_deposit_cents']
        assets=treasury['assets_cents']+issuer['assets_minor']-issuer_claim-issuer_cash
        liabilities=treasury['liabilities_cents']+issuer['liabilities_minor']-issuer_claim-issuer_cash
        equity=treasury['equity_cents']+issuer['equity_minor']
        if assets!=liabilities+equity:raise AssertionError('consolidated public-sector accounting differs')
        # Independent constituent-stock decomposition; reserves and currency
        # outside the public sector remain liabilities, never netted twice.
        if assets!=book['government_cash_cents']+book.get('government_public_capital_basis_cents',0)+book.get('central_bank_facility_liabilities_cents',0) or liabilities!=treasury['liabilities_cents']-issuer_claim+issuer['base_minor']:
            raise AssertionError('Treasury/issuer consolidation elimination differs')
        output.update(assets=assets,liabilities=liabilities,equity=equity,gross_treasury_debt=treasury['liabilities_cents'],treasury_debt_outside_public_sector=treasury['liabilities_cents']-issuer_claim,issuer_internal_treasury_account=issuer_cash,issuer_internal_treasury_claim=issuer_claim,external_base_liabilities=issuer['base_minor'])
    rows=m['central_bank_operations'];purchases=sum(r['cash'] for r in rows if r['kind']=='omo_buy' and r['status']=='settled');rejected=sum(1 for r in rows if r.get('regime_blocked',False))
    if blocked(regime,'omo_buy') and purchases:raise AssertionError('issuer purchase violates regime')
    if not regime['facilities_permitted'] and any(r['kind'].startswith('cb_facility_') and r['status']=='settled' for r in rows):raise AssertionError('issuer facility violates regime')
    receipts=sum(statement['receipts'].values());output=m['macro_reference_net_output_cents'];interest=statement['interest_paid'];debt=cl['gross_treasury_debt']
    def ratio(a,b):return [a,b] if b>0 else None
    overdue=m.get('sovereign_market',{});return dict(regime=dict(regime),opening=op,closing=cl,secondary_issuer_purchases=purchases,blocked_secondary_requests=rejected,
        indicators=dict(gross_debt=debt,primary_cash_balance=statement['primary_cash_balance'],overall_cash_balance=statement['primary_cash_balance']-interest,interest_paid=interest,reference_output=output,primary_receipts=receipts,debt_to_period_reference_output=ratio(debt,output),debt_to_period_primary_receipts=ratio(debt,receipts),interest_to_period_primary_receipts=ratio(interest,receipts),overdue_principal=overdue.get('overdue_principal',0),overdue_coupon=overdue.get('overdue_coupon',0)))
