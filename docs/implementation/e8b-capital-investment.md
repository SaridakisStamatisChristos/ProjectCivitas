# E8b — Funded physical capital investment (predeclared UCS-Pro R7)

E8a verified that payroll credit alone fails: all six positive-saving
payroll runs fail, adaptive defaults substantial, fixed loans fully repaid
but zero late employment. E8b isolates physical capital investment credit
within a new capital-enabled comparator, not a direct one-factor change
from the capital-free E7/E8a economy. Reuse existing investment, historical
cost and funded bilateral credit engine. No bank, interest, money issuance,
payroll credit or emergency withdrawals. Existing cash-only treasury modes
unchanged. Version 3 requires historical-cost capital accounting and reserves
all principal, original cash floor or three periods of observed operating
costs (whichever larger), plus a book-equity floor equal to opening cash
and historical contributed capital. Dividend <= min(liquidity surplus,
book-equity surplus) * payout fraction. This additional capital maintenance
constraint is deliberate, conservative and a potential demand drag.

Matched grid: fixed/adaptive x zero saving/10% locked/10% funded capital
credit x seeds 42/101/102 x 1,000 periods. 18 cells. Same 6x resource
endowment, original owner/labor/RNG state; explicitly provide 2,500
capital units per firm (15,000 total), capacity two output per unit,
4% depreciation (integer floor), investment budget 40% of cash, 20%
capital target buffer, goods input sector. Endowment is synthetic and
identical across all arms; monetary stock unchanged. No tuning. Existing
investment allocates from actual unsold goods after household consumption;
loan only for external supplier purchase shortfall, no artificial goods.
Lending 25% of existing savings per period, principal cap 6M cents/firm,
zero interest, 12-period term, repayment 25% of cash above 100k cents,
same legacy FIFO and maturity writeoff as E8a. Repay into savings.
These are experimental design choices, not calibrated policy.

Prediction: investment can add productive capacity but does not itself
guarantee consumption demand; the locked savings loop and capital-maintenance
floor may still contract even with credit. Credit may be inactive when
no surplus goods or no desired investment. Zero-saving capital control
may fail due to depreciation/stock availability; if so, do not claim a
qualified capital reference. Compare within price regimes, report all cells.
Original economic and ecological screen; financial gate requires positive
originations and no defaults; do not claim productivity or real-world
banking viability from mere positive investment. Record capital additions,
depreciation, conversion and book-equity balances, loan and savings
rollforwards, real-income quote proxy, money, resource, restart.
A positive economic outcome with shrinking capital is not long-run
capital sustainability; report late100 net formation, no gate retrofitting.

R7 ledger: R1 matched capital controls and no historical changes; R2
genuine physical conversion and independently audited monetary/physical
ledger; R3 debt/equity protected dividends and unsupported config tests;
R4 version18 restores loan and historical-cost bases, exact 500–520 replay;
R5 complete 18 cells, economic/resource/financial verdicts; R6 preservation
and scoped branch. OPEN before execution. Auth/deploy/API/full release N/A,
local scoped research. Existing capital purchase priority and coarse
depreciation remain limitations. Run:
`python -m research.run_e8b_capital_investment --seed 42 --arm adaptive_investment --output results/e8b-42.json`.

## R7 repair F1: incremental sales historical cost

Initial run 47772522467 rejected periods with "zero inventory cannot carry historical cost" in State.validate. The incremental extra-unit sale path recorded zero basis and decremented physical inventory without transferring its proportional historical basis to consumption COGS. Cash-only controls did not exercise this branch. Repair adds the same per-unit allocated_basis and COGS transfer as the first-unit sale, including the actual basis in the independent physical-event stream. No change to prices, quantities, funding, dividend limits or qualification criteria. Earliest invalidated phase: INTEGRATE (consumption and historical-cost accounting). Add a traced incremental-sales regression, rerun the full scoped suite and all 18 cells. Original failed run retained.
