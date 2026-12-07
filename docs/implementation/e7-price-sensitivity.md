# E7 — Pricing sensitivity (predeclared UCS-Pro R7 contract)

Goal: isolate price feedback in the qualified 6x resource, zero-saving,
broad ownership, treasury3, full-cash incremental economy. Existing
engine supports inventory-adaptive pricing and affordability guard;
no engine modifications. Fixed arm sets adjustment=0, adaptive .02,
guarded .02 with existing 25% end-period cash affordability threshold
for upward changes. The guard blocks some increases, not decreases;
it is not a wage indexation or general price-control policy. Its
end-period cash proxy can suppress increases even when next-period
income would fund them. All other mechanisms frozen.

Prediction before execution: fixed quotes may leave firms with insufficient
nominal margins to sustain the reference employment and payroll; the
guarded arm may achieve intermediate outcomes, though cheaper goods can
expand real demand and improve circulation. Adaptive must exactly replicate
E5/E6 zero-saving controls. A different outcome falsifies the directional
hypothesis; do not conclude inflation alone caused recovery because price
feedback changes affordability, sales, profits, dividends and hiring jointly.
Saving fixed at zero deliberately isolates pricing; this cannot establish
that pricing repairs the E6 locked-savings collapse.

Grid: fixed/adaptive/guarded x 42/101/102 x 1,000 periods = 9,000 periods.
Original final30 and rolling30 economic criteria plus necessary ecological
gate from E6. Preserve failures. Exact accounting, independent stock-flow
and quote transition checks, fixed quote invariance, guarded increases
require >=25% end-period households able to afford the new quote.
Checkpoint 500, compare 501–520 and serialized state. Adaptive exact
prior summaries/checkpoints/RNG, paired opening fingerprints across arms.
Measure sector quotes and fixed reference basket weighted by initial
sector demand probabilities, transaction-weighted average separately,
real aggregate wage bill and disposable income deflated by fixed-basket
quote index, cash partitions, actual sales, income, unmet budget attempts
and stock-unmet units. The basket is an illustrative Laspeyres-like
quote proxy, not a measured CPI. Fixed nominal wage schedules do not imply
fixed wage bill or unchanged occupational mix. No parameter tuning.

| R7 ID | Requirement | Evidence | State |
|---|---|---|---|
| R1 | Price-only intervention | matched config/state and source diff | OPEN |
| R2 | Complete 9-cell grid | job and artifact inventory | OPEN |
| R3 | Exact money and resource accounting | period residuals and separate oracle | OPEN |
| R4 | Price semantics | fixed/guard bounds and basket adversarial tests | OPEN |
| R5 | Economic and ecological gates | frozen screen, negative results | OPEN |
| R6 | Reference replay and restart | 3 control replicas, 9 restart probes | OPEN |
| R7 | Evidence preserved, main untouched | scoped commit and durable results | OPEN |

Auth/deployment/service controls N/A, local experiment, no new API.
Cross-platform release matrix N/A; scoped regression only.
Run from repo root:
`python -m research.run_e7_price_sensitivity --seed 42 --arm fixed --output results/e7-fixed-42.json`.
Follow-on: E8 combined sensitivity and savings recycling experiment;
a new intermediation policy is outside the isolated E7 contract.

## Executed results and R7 closure

Source `70d9286c2bb966739e984bf4693aa597c4e44fd3`. [Sweep run](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47765418628): 9/9 jobs completed, 9,000 periods and 180 exact restart-probe periods. [Scoped regression](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47765418361): 585 passed in 68.72s. All 9 cells pass economic and necessary ecological gates; all accounting checks and checkpoint comparisons pass. Three adaptive reference cells reproduce prior logged checkpoints, summaries and RNG exactly. Within each seed, opening fingerprints and end RNG digests match across pricing arms.

| Arm | Joint passes | Late30 employment | Production | Minimum rolling employment | Late100 basket quote index | Real wage bill | Real disposable income | Budget-unmet attempts | Stock-unmet units |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| fixed | 3/3 | 98.15% | 9530.5 | 97.05% | 1.000 | 12508334 | 16703810 | 188.4 | 4322.1 |
| adaptive | 3/3 | 99.15% | 9652.0 | 65.99% | 2.913 | 3803896 | 5888259 | 1899.9 | 83.9 |
| guarded | 3/3 | 90.33% | 8765.8 | 67.26% | 2.479 | 4328170 | 7629279 | 1208.5 | 964.1 |

The directional hypothesis that fixed prices would significantly restrict employment is not supported. Fixed quotes preserve near-full employment, with the highest worst-case rolling employment and substantially greater real wage bill and real disposable income under the declared fixed-basket quote proxy. This falsifies necessity of inflation in the frozen zero-saving model; it does not prove fixed pricing is generally optimal. Fixed prices have substantial affordable stock-unmet quantities, while adaptive prices shift more demand failure toward affordability. These measures have different denominators/units and must not be added as though homogeneous. Real income is a quote-deflated aggregate, not actual realized welfare: rationing can prevent purchasing the desired basket. Guarded pricing passes but has lower employment and larger late resource drift. All arms retain positive resources and extraction within the theoretical regeneration capacity; no indefinite stability claim. Fixed prices are a strong comparator for E8/E9 and savings-recycling research, not a mandate to replace adaptive prices. E7 has zero saving by design, so cannot establish that fixed prices rescue E6 collapse.

| R7 requirement | State | Evidence |
|---|---|---|
| R1 | VERIFIED | matched configurations and opening fingerprints; no engine change |
| R2 | VERIFIED | 9 distinct cells and 9 artifact records |
| R3 | VERIFIED | every-period monetary and independent stock-flow checks |
| R4 | VERIFIED | realized quote transitions and 585 regression tests including falsifiers |
| R5 | VERIFIED | 9 joint passes under frozen gates |
| R6 | VERIFIED | 3 exact adaptive replicas, 9 checkpoint probes |
| R7 | VERIFIED | scoped evidence preserved, main at 66a4ae2dddd3be35ffaa5982f44ed7aeffe38171 |

Scope: Ubuntu/Python 3.11 only; full release qualification not applicable. Full trajectories in expiring CI artifacts; durable logged summaries in e7-evidence/cells.json and e7-price-sensitivity-results.json. Next: savings recycling with explicitly conserved funds, compare fixed and adaptive pricing against locked-savings and zero-saving controls. No merge or new financial mechanism in E7.
