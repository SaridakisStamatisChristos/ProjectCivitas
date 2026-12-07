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
