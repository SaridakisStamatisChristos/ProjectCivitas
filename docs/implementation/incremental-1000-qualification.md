# Frozen incremental-cash economy: 1,000-period qualification

Predeclared before execution. No engine, parameters, defaults or survival
threshold changes from the successful full-cash arm of the fourth experiment.
10,000 people, broad ownership, treasury3, 2% adaptive prices, fixed wages,
100x physical endowment and capacity, version-2 incremental 100%/100% budget.
The original three seeds (42,101,102) are replication controls; three additional
seeds (201,202,203) are held out from previous experiments. Six independent
trajectories of 1,000 periods. No parameter tuning or early termination.

Gates: exact money/physical/accounting residuals every period; stock above
the conservative extraction bound; exact original 240-period summaries,
checkpoints and RNG for original seeds; exact checkpoint-resume suffix over
periods 501–520 and serialized state equality at 520; original survival
screen (final 30-period means >=80% of initial 30 means for employment,
production and consumption, and final mean employment >=30%); additionally,
every rolling 30-period mean employment after the first 30 periods >=30%.
Report all failed gates, no selective seeds. A failed economic gate is an
experimental outcome, not a workflow error. Integrity/replication failures
are workflow errors. This is a finite-horizon synthetic qualification;
not a claim of equilibrium, empirical validity, or indefinite sustainability.
Report rolling minima, post-240 volatility, resource balance, price range,
cash partition and full employment periods. Full cash is a diagnostic
upper-bound behavioral assumption, not calibrated policy.

Run: python -m research.qualify_incremental_1000 --seed 201 --output results/qualification-201.json

## Executed qualification

[Qualification run 47713472801](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47713472801); [scoped regression 47713472715](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47713472715): 554 passed in 54.77s. Source `31cd8db38ab2a845fff42c88748c90a47c259443`. Six of six trajectories pass every predeclared gate (three of three held-out seeds); 6,000 periods plus six exact 20-period restart probes, exact serialized state comparison at 520, and all three original 240-period prefixes reproduce at shared logged checkpoints, summaries and RNG. Zero reported accounting residuals.

| Seed | Last 30 employment | Production retention | Minimum rolling employment | Pass |
|---|---:|---:|---:|---|
| 42 | 98.42% | 108.84% | 67.74% | yes |
| 101 | 99.43% | 110.74% | 75.70% | yes |
| 102 | 99.58% | 111.64% | 65.99% | yes |
| 201 | 99.04% | 109.98% | 69.75% | yes |
| 202 | 99.04% | 110.98% | 52.56% | yes |
| 203 | 99.89% | 111.65% | 71.48% | yes |

Mean late employment 99.23%, production 9661.2 units; output retention 110.64%, consumption retention 110.58%. At t1000 mean resource stock 59216180.8, extraction 19286.7, regeneration 19340.5. Price mean at t1000 6843.94 cents. Corporate cash 41581333.5 cents, household cash 7918666.5 cents. Observed late resource balance near equilibrium, not proof of indefinite sustainability. Seed 202 exhibits longer transient and substantial post-240 volatility. High corporate cash share and full-cash spending remain limitations. The reference is qualified only under the frozen synthetic assumptions; no empirical validation, no guarantee under shocks or finite baseline resources. Preserve original collapsing default. Next proposed experiment: savings propensity and physical endowment sensitivity with held-out validation; no automatic merge. Full trajectories in CI artifacts subject to retention, all logged summaries/checkpoints retained in incremental-1000-results.json.

## Interpretation addendum before E5

The 100x treatment deliberately removes physical scarcity; near-balanced late
regrowth is expected in a bounded logistic stock approaching an equilibrium,
not independent evidence of realistic resource sufficiency. At baseline,
maximum regeneration is 3,750 units/period; maintaining about 19,300 units
of extraction requires a multiplier >=5.15 even at optimal stock. This is
not a general lower bound for survival at lower production. Mean posted
quotes rose from 2,720 to 6,844 cents (~2.52x), with nominal wages unchanged.
The inverse quote ratio (~39.7%) is an indicative wage purchasing-power
proxy, not a transaction-weighted CPI or proof that inflation caused recovery.
At t1000 firms hold ~84% of money; gross cash location does not measure
circulation. Roughly 2,012 unaffordable household-sector attempts remain;
these are distinct from ~115 stock-unmet units and cannot all be called
supply shortages. Full-cash policy permits but does not force spending all
cash. E5 isolates resource endowments; E6 and E7 test spending and pricing.
