# B3 — Liquidation market v1

Opt-in firm_salvage_enabled requires legal identity and versioned creditor
priority. The estate offers finished inventory to active firms in the same
product sector, and productive capital to active firms across sectors.
The bid is a deliberately simplified posted-price mechanism, not a real
auction or calibrated asset market. Unit bid = floor(reference ×
salvage_price_bps / 10,000). Inventory reference is the period opening
seller quote; capital uses the configured capital-input sector quote.
Price zero means no sale. Active solvent buyers in ascending slot order
may buy up to salvage_max_units_per_buyer of each asset per estate subject
to available cash above salvage_buyer_cash_reserve_cents, remaining stock,
and representable account/stock/basis capacity. No credit funds salvage.
Inventory is offered first, capital second. No buyer acquires assets for
free. The buyer's historical basis increases by actual purchase cash;
seller basis is allocated proportionally, final withdrawal carries residual.
Cash proceeds enter the estate before priority creditor settlement.
Only unsold assets are physically scrapped. Existing protected dividend
rule is retained conservatively; salvage gains are separate from ordinary
operating earnings. No changes to legacy mode or its metric schema.

Independent physical replay ties every title transfer to the monetary
payment, validates asset type and exact carrying-basis removal, and
reconciles all closing physical stock/costs and sale metrics. Financial and
book-value replay reconciles estate/creditor/buyer transactions. A more
complete independent reconstruction of bid eligibility and creditor
priority across the lifecycle is B5 work.
