# E8a — Funded payroll lending (UCS-Pro R7, predeclared)

Goal: test whether existing saved cash can finance real production labor
and prevent the E6 collapse, without adding money. This is the first
stage of E8; E8b physical capital investment remains separate because
legacy investment credit requires capital and historical-cost accounting,
incompatible with the frozen cash-only treasury/consumption assumptions.
Working capital is not a physical capital investment or a bank.

6x resources; fixed and adaptive pricing; each crossed with zero saving,
10% locked saving, 10% saving with funded payroll credit. Three matched
seeds 42/101/102, 1000 periods, 18 cells. 10% is a midpoint diagnostic,
not calibrated; wider rates and fresh seeds deferred. Keep original
cash consumption, resource, labor and dividend parameters. In the
payroll arm opt in to treasury version 2, cash-only principal credit.
At each period service existing loans using the existing legacy FIFO
principal-only contract, 12-period maturity, 25% repayment of cash
above 100,000 cents reserve; unpaid matured principal written off
symmetrically, explicitly measured. No interest, no bank, no issuance.
Up to 25% of each household's available savings may be lent per period,
firm principal cap 6,000,000 cents. Originate only the shortfall in actual
selected-worker wages, immediately pay payroll. No loan for dividends,
speculative cash or capital inventory. Preserve original treasury reserve
plus full outstanding principal before distributing cash surplus. Loans
are lender financial assets, not liquid cash. Repay into savings.
No emergency withdrawals. Restrict unsupported combinations; preserve
all v1 behavior, checkpoint version18 reads loan arrays for opt-in v2.
No new physical capital or productivity assumption.

Hypothesis: funded payroll can mitigate liquidity starvation, but if
sales/repayment do not return money to spendable circulation, saving
sequestration or defaults can still cause failure. Compare locked vs
payroll within each price arm. Directional expectation of improved
employment is falsifiable; no claim that lending alone suffices.
Preserve existing economic and necessary ecological gates; report
separate financial gate (positive originations, zero cumulative defaults)
for payroll arms. Financial pass requires all three gates. Zero and locked
controls have no applicable financial gate. Report borrowing, repayment,
defaults, outstanding claims, savings, real income, prices, demand and
resource balance. Failure is a valid outcome; never tune to pass.

R7 ledger: R1 frozen matched pricing controls (exact E7 zero and E6
adaptive locked replication); R2 funded actual payroll, no creation
(independent journal and stock/claim rollforwards); R3 debt-protected
treasury and rejected unsupported modes (unit boundaries); R4 checkpoint
restore and historical compatibility (exact 500–520 state and RNG,
regression); R5 18 complete cells, ecological/economic/financial
verdicts; R6 preservation of results and scoped branch only.
All OPEN before execution. Auth/deploy/API/full release gates N/A,
local scoped experiment. Existing legacy FIFO preference is a model
limitation; fair maturity priority, collateral, interest, banking and
physical investment are not introduced. Loan contracts may default.
Run from repository root:
`python -m research.run_e8a_payroll_credit --seed 42 --arm adaptive_payroll --output results/e8a-42.json`.
