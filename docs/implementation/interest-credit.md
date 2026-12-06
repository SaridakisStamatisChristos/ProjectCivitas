# D2 interest-bearing bilateral contracts
Opt in with credit_interest_bps (integer 0–10000 per abstract period), enabled
credit, legal identity and seniority priority. Existing credit metrics remain
principal-only. Each funded contract has a monotonic instrument ID, fixed
original principal, term, rate, interest receivable/payable and subcent carry.
Accrual begins one period after origination. Scheduled arrears use cumulative
floor amortization; interest precedes principal within a seniority/pro-rata
award. After due payments, the unused discretionary repayment budget permits
early principal settlement. Maturity overrides the operating reserve.
Liquidation includes interest in book liabilities and cash priority; interest
and principal defaults and discarded rounding residuals are distinguished.
No compound interest, negative rates, refinancing or new currency issuance.
Interest payment returns existing cash to household savings. Whole accrued
interest is an expense and creditor asset, not a monetary transfer. Format
11 retains exact fixed terms, accrued claims, carry and instrument counter,
while earlier configurations/checkpoints remain unchanged. Financial events
are exported with traced runs. Independent legal-claim replay reconstructs
interest arithmetic using rational entitlements and verifies cash/claim events,
book equity and household wealth, alongside the existing monetary audit.
