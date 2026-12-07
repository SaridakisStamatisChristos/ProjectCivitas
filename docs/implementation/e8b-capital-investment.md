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

## Executed results and closure

Repaired source `2ee09a938eb189f5e263b9e8c55539e3c6d0c25c`. [Sweep](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47772722284): 18/18 jobs, 18,000 periods and 360 exact restart-probe periods. [Scoped regression](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47772722253): 612 passed in 34.99s, including independent traced monetary and physical ledger tests. All reported accounting discrepancies zero, all 18 restart probes passed; matched initial fingerprints and final RNG digests within seeds. The historical-cost repair passed requalification. Main unchanged.

| Arm | Joint passes | Late employment | Output | Final capital | Late100 additions/period | Late100 depreciation/period | Cumulative originations | Defaults |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| fixed_zero | 0/3 | 29.16% | 2837.9 | 1743.3 | 66.26 | 66.51 | 0 | 0 |
| adaptive_zero | 0/3 | 5.25% | 508.7 | 499.7 | 15.80 | 15.55 | 0 | 0 |
| fixed_locked | 0/3 | 0.00% | 0.0 | 144.0 | 0.00 | 0.00 | 0 | 0 |
| adaptive_locked | 0/3 | 0.00% | 0.0 | 144.0 | 0.00 | 0.00 | 0 | 0 |
| fixed_investment | 0/3 | 0.00% | 0.0 | 144.0 | 0.00 | 0.00 | 0 | 0 |
| adaptive_investment | 0/3 | 3.23% | 322.1 | 515.7 | 16.99 | 16.02 | 11018250 | 10675485 |

Zero of 18 cells passes the joint qualification. Even zero-saving capital-enabled controls fail; therefore no qualified capital reference was established. Fixed-price credit never originates and reproduces the reported locked-saving results; adaptive credit originates 11.02M cents and writes off 10.68M on average. Neither arm passes the financial gate. Initial physical capital was 15,000 units; all arms end substantially lower. Fixed-zero late capital additions approximately match depreciation at a much smaller stock, and adaptive investment shows small positive late formation despite low employment. These outcomes do not establish that capital or investment credit generally causes collapse. The intervention jointly introduces physical capacity constraints, depreciation, end-of-period investment using residual goods and the conservative v3 treasury rule; each may contribute. Distinguish gross saving sequestration, financial defaults, capital replacement failure, investment goods availability and price-dependent demand. Do not select or qualify a failing E8b configuration as E9 reference. Recommended next research: isolate capital-stock maintenance under zero saving, ablate depreciation and treasury book-equity gate independently with matched controls, inspect goods supply and investment timing; only afterward test saving recycling with genuinely reversible household savings or other contracts. Preserve E8a/E8b negative results; no arbitrary monetary injection. R1–R6 VERIFIED for execution and accounting within the scoped contract; economic/financial qualification FAILED for all applicable investment candidates. No full platform release qualification. Full trajectories in expiring CI artifacts, durable logged summaries in e8b-evidence. No merge or release.
