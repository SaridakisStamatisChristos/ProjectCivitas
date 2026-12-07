# E8c — Capital-maintenance factorial (predeclared UCS-Pro R7)

E8b failed all 18 economic cells, including zero saving. Isolate causes
before reintroducing debt. Fixed quotes only (best E8b control), zero
saving, no credit, 6x resources, matched 15,000 opening physical capital,
historical cost, existing 40% investment budget and 20% target buffer.
Full 2^3 factorial: depreciation 0% or 4% per period; investment after all
household purchases or between the first-unit and extra-unit passes;
preserve opening contributed physical capital in book equity floor or
omit that component. Retain the opening cash floor, operating reserve,
book equity at least opening cash, exact accounting and all other policy.
Relaxing the physical capital equity floor is an experimental payout rule,
not a recommendation to distribute legal capital. No debt. No new money.
The early ordering preserves first-unit priority but changes the timing of
firm receipts available for investment; this joint timing effect is
intentional and cannot be interpreted as a pure goods reservation.
One investment implementation, called once per period; independent auditor
accepts one contiguous conversion phase before discretionary sales only
when explicitly configured. Legacy default omitted from serialized configs.

Three screening seeds 42/101/102, 1,000 periods, 24 cells. Baseline
d4_p0_e1 must replicate E8b fixed_zero summaries, logged economic and
capital checkpoints and RNG. No engine/default modifications beyond opt-in
policy and semantics-preserving scheduling refactor. Fixed prices, zero
savings, zero debt and exact resource, money and capital rollforwards
verified each period. Book-equity discrepancy zero; independent traced
ledger/physical audit tests. Exact checkpoint at 500, replay through 520.
Same economic and necessary resource screen. Additional predeclared
capital maintenance gate: late100 final aggregate capital >=99% of stock
at period900 and every firm has positive capital throughout late100.
This finite tolerance is a diagnostic design choice, not proof of
sustainability; zero-depreciation arms are mechanism ablations only,
never promote them as realistic capital references. Record all outcomes.

Hypothesis: disabling depreciation should remove physical decay, and
earlier investment may help replacement under positive depreciation.
Relaxing the contributed-capital floor may increase household payouts and
demand but reduce available investment finance. Interactions possible.
Even if none survives, no tuning or selective reporting. Capital-goods
sales currently do not feed firm last_sales hiring forecasts; this
structural demand-feedback omission is deliberately held fixed and
should be tested separately (E8d), rather than confounding this factorial.
Do not infer a general failure of capital or saving from these conditions.

R7 ledger (OPEN): R1 matched controls, original scenario omission and exact
baseline; R2 real physical and monetary flows, independent journal tests;
R3 opt-in strict policy and payout/scheduling semantics; R4 checkpoint replay
and scoped regressions; R5 complete 24 cells and preserved gates; R6 durable
evidence and branch-only authority. No auth/deploy/API/full release gates
(local research). No merge. Natural invocation:
`python -m research.run_e8c_capital_maintenance --seed 42 --arm d4_p1_e0 --output results/e8c-42.json`.

## R7 verification repair F1

Initial scoped regression 47775623281: 622 passed, one failed because the
positive-saving negative test also enabled the default emergency withdrawal
option, triggering the existing v3 validation before the E8c-specific guard.
Disable emergency withdrawal in that fixture so all pre-existing v3
conditions hold and the new zero-saving restriction is independently tested.
No production code, acceptance gate or economic parameters changed.
The first push showed only the regression workflow, with no E8c sweep run
visible. Add the E8c regression test path to the dedicated sweep trigger
and recheck both workflows on this revision. Preserve failed regression.
