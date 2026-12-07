# E6 — Household savings sensitivity (predeclared UCS-Pro R7 contract)

Frozen E5 6x economy. Only household savings behavior changes. Existing end-of-period
savings deposit = min(floor(nonnegative disposable income * rate), available
cash), with no emergency withdrawal, credit, interest or banking. The zero-rate
arm retains the exact prior configuration. Actual deposit rate can be lower
than the target because consumption precedes deposits. Opening protected savings
are excluded from discretionary spending; the saved part of dividends is not
counted again. The old budget v1 and limited version-2 modes still reject savings.
Savings are nonspendable cash, not bank deposits or aggregate national saving;
this is a deliberately severe circulation stress test, not a calibrated model.
The target rates 5–15% are illustrative, supplied for experimental coverage.

## Prediction before execution

H1: zero saving reproduces the E5 6x trajectory. H2: persistent positive saving
reduces active monetary stock M-S; without withdrawals, credit or investment
recycling, it is likely to reduce demand, revenues and employment. Predict
that some or all of 5–15% fail the 1,000-period survival screen; rates of 1% may
also fail. The relationship need not be monotone because prices, payroll and
payouts respond endogenously. Firm cash concentration alone does not establish
causation: households can accumulate savings at firms' expense. Measure actual
savings deposits, income, sales, wages, dividends, spendable balances and firm
balances; compare time order and magnitude. A failure establishes sensitivity
to this locked-cash rule, not that saving in a real banking economy is harmful.
No tuning after outcomes, no automatic changes to treasury or wages.

## Grid and verification

6x resources, seeds 42/101/102, 1,000 periods, saving propensity 0,1,5,10,15,20,30%.
21 cells, 21,000 periods. Same economic and rolling employment gates; add
necessary resource gate: positive final stock and final-100 extraction <=
100 * floor(K/160). Report late resource drift and final stock relative to
half-capacity separately. This gate is necessary for sustained observed
extraction, not sufficient for indefinite stability. Negative results valid.
Accounting checks every period, independent logistic oracle and savings-stock
reconciliation, exact 500–520 restart/state checks; 0% must match E5 6x
summaries, RNG and all shared checkpoints. Retain all cells, actual and target
deposit rates, total savings, spendable liquidity, cash partitions, output,
employment and prices. No fresh seeds until E9. No merge or release.

| R7 ID | Requirement | Evidence | State |
|---|---|---|---|
| R1 | Frozen 6x comparator | zero-rate replication, source diff and pairing | OPEN |
| R2 | Genuine conserved savings | independent journal tests and stock reconciliation | OPEN |
| R3 | No saved cash spent, no dividend double count | restricted modes, ledger tests and replay | OPEN |
| R4 | Complete predeclared grid | 21 jobs, logged outcomes and artifact inventory | OPEN |
| R5 | Economic plus ecological gates | boundary tests, original screen unchanged | OPEN |
| R6 | Preserve old modes and evidence | regression, exact reference and restart | OPEN |
| R7 | Scoped branch and report | source/commit and evidence closure | OPEN |

Assumptions: end-period cash-constrained savings is a diagnostic behavior;
no recycling is deliberate, not realistic bank saving; first/last 30 and
late100 windows are frozen before execution. No new service, deployment,
auth, API or cross-platform release qualification required for this scoped
research. Run from repository root:
`python -m research.run_e6_savings_sensitivity --seed 42 --rate-bps 500 --output results/e6-500-42.json`.

## R7 integration repair F1

Integration review detected that the first E6 source commit temporarily reused
an existing historical savings-study filename. Restore the original runner
byte-for-byte from `65e9aae13a7b0e15a90b5bb48731d5591f84f602` and place the E6 runner, without changing its
bytes or semantics, at research/run_e6_savings_sensitivity.py. Original
21-cell execution source remains `0f16c0767de8dfb58d9fa7cdd98f9614d7c716b1`; no duplicate sweep is needed
solely for the rename. The new workflow is manual-dispatch only; scoped CI
verifies the renamed module's invocation and historical path preservation.
No experimental or acceptance criteria changed. Earliest invalidated phase:
SCAFFOLD (filename collision); dependent integration/compatibility gates rerun.

## R7 verification repair F2

Initial scoped regression run 47763498547: 573 passed, one new ledger test
failed with KeyError 'dest'. The independent test used the wrong field names;
the authoritative ledger schema is destination/destination_id. Repair only
those test field accesses, leaving the oracle and its expected calculations
unchanged. No engine or economic semantics changed. Earliest invalidated
phase: VERIFY test integration. Reexecute scoped regression on corrected source.
