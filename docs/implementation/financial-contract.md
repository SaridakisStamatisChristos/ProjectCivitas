# D1 — Financial domain and journal contract v1

This is a stock-flow contract for the next implementation gates, not a claim
that banking, interest-bearing loans or fiscal debt are already running in
Simulation. The existing zero-interest direct-credit kernel remains the
default. financial_contract.py is an independent executable reference ledger
and integer arithmetic oracle; the new transition implementations must be
checked against it rather than replacing the actual economic kernel.

## Parties, stocks and monetary aggregates

Stable household, legal firm, government and optional bank IDs address
accounts. Every financial receivable and payable has an instrument ID and
opposite counterparty. Firms hold cash, tangible historical-cost assets
(finished, input, transit and productive capital), and financial liabilities.
Households hold spendable currency, segregated savings currency, direct loan
claims, and in the new mode deposit/bond claims. Bank reserve currency is
physical base currency held by the bank. Deposits are the bank's redeemable
liabilities and customer's financial assets, not the bank's cash stock.
Government holds treasury currency and may have explicit bond liabilities.
Natural resources and pollutant reservoirs are unvalued physical accounts.

Selected modes:
1. Legacy: fixed currency, no bank, principal-only direct loans funded by
   existing household savings. Keep exact old paths and metric schema.
2. Interest direct: fixed currency, matched principal and interest claims;
   no intermediary. Direct lenders fund principal from segregated savings.
3. Bank: initially a single synthetic deposit-taking, cash-funded bank.
   Existing household currency funds equity capitalization and deposits.
   Lending transfers existing reserve currency to firm cash; there is no
   central-bank issuance or direct deposit creation on origination. A
   deposit remains a customer claim while a cash-funded loan circulates.
   Reserve and capital constraints explicitly bound loan origination.
   Multi-bank settlement is outside initial D3 scope; never simulate it by
   silently pooling reserves.

Base money = all household/firm/treasury currency + segregated household
savings currency + bank reserves, counted once. Fixed across all selected
modes. Broad money = non-government household/firm cash + household savings
currency + their deposit claims; exclude bank reserves and government cash.
Legacy total_money_cents remains the historical base stock; no new model
reinterprets it as broad money. A cash-funded loan by a bank can expand broad
money while base stays fixed. A deposit/withdrawal alone exchanges one form
of broad money for another. Fiscal transfers between government and private
holders can change broad money without issuing base. No central bank required
for the selected settlement model; do not introduce implicit issuance.

## Interest and maturity (D2 contract)

Fixed interest basis points per abstract period, not annualized. Noncompound
simple interest accrues on opening principal at each age >=1. Exact cents
and subcent carry: divmod(principal * rate_bps + carry, 10000). Carry is
a rounding remainder, not a redeemable monetary claim; discarded and
explicitly reported at final closure. Accrued whole cents create equal
noncash receivable/payable. The contract stores original principal, remaining
principal, due interest, carry, maturity and stable ID. At age a, cumulative
scheduled principal due = floor(original * min(a,term) / term). Principal
paid to date subtracts from that due; missed installments become delinquent.
Voluntary early repayment reduces later due, never pays principal twice.
At maturity all remaining principal and due interest are demanded. Prioritize
seniority by origination period; equal age shares pro rata in integer cents
with stable lender/contract tie order; within each award settle due interest
then principal. Unpaid matured/closed claims are explicitly written off on
both sides. New lending terms are fixed at origination; rate shocks affect
new contracts unless a later version explicitly supports floating rates.
Zero rate with the new amortization contract is not claimed to reproduce
the different legacy discretionary-principal scheduler.

## Bank constraints and resolution (D3 contract)

Assets = reserves + principal receivables + accrued interest receivables +
any permitted bonds. Liabilities = customer deposits; book equity = assets
minus liabilities. Equity contributions are real cash paid by household
investors for equal registered shares, never a new money source. Bank
shareholdings are residual memorandum ownership attribution, not an extra
debt claim or extra consolidated asset. Minimum reserve requirement =
ceil(deposits * reserve_bps / 10000). Lending <= max(0, reserves - reserve
minimum), also <= max(0, floor(equity*10000/capital_bps) - gross principal
loans) for a positive capital ratio. A zero ratio explicitly disables the
capital ratio gate; nonpositive equity always prevents new lending.
Withdrawal uses actually available reserves; insufficient reserve yields
a deterministic partial payment and outstanding redeemable claim, not
fabricated cash. Stop new lending when required reserves or capital are
breached. Negative equity triggers explicit resolution: equity residual
absorbs losses first; if needed matched deposit haircut, pro rata with
integer residual ties, eliminates the deficit subject to outstanding deposits.
Resolution/withdrawal queue and claim priority must be independently replayed.
No guaranteed deposits or external bailout unless funded by later fiscal
authority contract. A bank with no loans/deposits can wind down and
distribute actual reserve residual to its registered owners.

## Fiscal contract (D4)

Treasury spending, tax, debt interest and redemption are cash-constrained.
Government bond issuance: households (and bank if explicitly enabled)
buy a dated principal instrument with existing currency; treasury gets
cash and holder gets matching bond claim. Coupon uses the documented fixed
integer-period interest rule; payments from treasury only. Maturity pays
principal from available cash according to priority; delinquency/default
writeoff must be explicit and symmetric. No mandatory currency issuance
mechanism in the selected fixed-base bank mode. Government authority and
spending rules are scenario choices; no monetary policy asserted as law.

## Worked journals (debits / credits, integer cents)

Each row lists one operation; both sides of each party book balance.
Amounts below are illustrations, not observed simulation data. Financial
instrument accounts require opposite matching counterparty and instrument ID.

| Operation | Debits | Credits | Amount |
|---|---|---|---:|
| Household saves | H savings currency | H spendable cash | 200 |
| Household withdraws savings | H spendable cash | H savings currency | 50 |
| Firm pays wage | F wage expense; H cash | F cash; H wage income | 10 |
| Household consumption | H consumption expense; F cash | H cash; F sales income | 12 |
| Firm input purchase | Buyer inventory; seller cash | Buyer cash; seller revenue | 20 |
| Carrying-cost removal on sale | Seller COGS | Seller inventory | 8 |
| Input manufacture | Finished inventory | Input inventory and capitalized payroll/fees | 20 |
| Capital purchase/conversion | Buyer productive capital; seller cash | Buyer cash; seller revenue | 30 |
| Depreciation or spoilage | Firm expense | Productive capital/input asset | 5 |
| Paid salvage | Buyer asset; estate cash | Buyer cash; estate revenue | 25 |
| Liquidation scrapping | Estate loss | Estate physical asset basis | 10 |
| Firm subscription | F cash; H equity allocation expense | F contributed equity; H cash | 60 |
| Owner residual/dividend | F distribution; H cash | F cash; H income | 10 |
| Government tax/resource fee | Private expense; G cash | Private cash; G revenue | 10 |
| Government transfer | G expense; H cash | G cash; H income | 10 |
| Direct loan advances | H principal claim; F cash | H savings cash; F principal payable | 200 |
| Interest accrual | H interest claim; F interest expense | H interest income; F interest payable | 7 |
| Interest payment | H savings cash; F interest payable | H interest claim; F cash | 3 |
| Principal repayment | H savings cash; F principal payable | H principal claim; F cash | 50 |
| Principal/interest writeoff | H credit loss; F payable | H corresponding claim; F extinguishment gain | 4 |
| Bank capitalization | Bank reserves; H subscription expense | Bank contributed equity; H cash | 100 |
| Deposit | H deposit claim; bank reserves | H cash; bank deposit liability | 400 |
| Withdrawal | H cash; bank deposit liability | H deposit claim; bank reserves | 50 |
| Cash-funded bank loan | Bank principal claim; F cash | Bank reserves; F principal payable | 300 |
| Bank interest accrual/payment/default | Same direct entries with bank as creditor and reserves as payment destination | Matched opposite claim/expense/cash entries | 7/3/4 |
| Bank deposit haircut | H credit loss; bank deposit liability | H deposit claim; bank resolution gain | 100 |
| Bond issuance | H bond claim; G cash | H cash; G bond liability | 200 |
| Cash coupon | G interest expense; H cash | G cash; H coupon income | 10 |
| Bond redemption | H cash; G bond liability | H bond claim; G cash | 160 |
| Bond principal default | H loss; G bond liability | H bond claim; G extinguishment gain | 40 |

Production/payroll capitalizations are reclassifications of real costs,
not additional cash movements. With trace enabled the existing physical,
cash and book auditors remain authoritative for C's goods operations.
The reference oracle encodes direct and bank/fiscal financial examples
with explicit debit-positive/credit-negative postings, rejects unbalanced
entities, unmatched claims, negative assets and unauthorized base issuance,
and checks atomic rejection. Every later enabled reason needs a typed
transition, exact event evidence and independently reconstructed account
roll-forward, including closure and checkpoint recovery.

## Consolidation and acceptance

Within the whole modeled system, all bilateral principal, interest,
deposit and bond asset/liability pairs cancel exactly. Consolidated tangible
book assets plus base currency are national book net worth; unvalued
physical reservoirs are separate. Do not double-count bank reserve cash,
deposits, lender claims or memorandum ownership. Household net worth
includes direct claims and deposit/bond assets plus attributed residual
equity, less any explicit household liabilities. Negative equity is a
book residual, not personal shareholder liability.

D1 gate: source-bound contract, worked examples and independent reference
tests. D2-D4 still require actual integration, event schemas, versioned
checkpoint recovery and full accounting re-verification; no financial
release or banking availability is claimed by this document.
