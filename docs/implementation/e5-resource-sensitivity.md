# E5 — Resource endowment sensitivity (UCS-Pro R7)

## Contract and frozen plan

Goal: determine the lowest tested resource multiplier passing the original
1,000-period economic screen for all three screening seeds. Not a proof
of a continuous threshold or universal stability. No engine, default,
treasury, ownership, consumption, pricing or wage changes.
Use the qualified incremental-cash reference, 10,000 agents, 1,000 periods,
seeds 42/101/102; initial stock and carrying capacity scaled together by
1, 3, 5, 6, 8, 10, 20, 100. Fixed regeneration rate 0.025. 24 cells.
Keep all negative outcomes, including resource exhaustion. Do not stop a
cell early. Hold new seeds for later E9. 100x must exactly replicate prior
logged metrics, summaries and RNG. No tuning or monotonicity assumption.

Acceptance: same final-30 and rolling-30 gates as the prior qualification.
Resource scarcity is now the treatment, so the former *nonbinding-resource*
assertion is deliberately inapplicable at low multipliers. Exact cash and
physical accounting, independent stock-flow and rational regeneration
oracle every period, checkpoint 500/replay through 520, complete state
comparison. Negative economic result is not a CI failure; integrity or
reference replication error is. Record late-100 stock-flow balance,
resource extinction time, remaining stock, price proxy, liquidity, output,
employment and consumption. A passing cell with declining resources is
not evidence of indefinite ecological sustainability.

## R7 requirement ledger (pre-execution)

| ID | Hard requirement | Evidence | State |
|---|---|---|---|
| R1 | Frozen economics; resource-only factor | tree comparison, normalized matched fingerprints | OPEN |
| R2 | Complete 24-cell grid; no selective reporting | workflow jobs and summary inventory | OPEN |
| R3 | Exact money and resource accounting | period residuals, separate integer stock-flow oracle | OPEN |
| R4 | Preserve survival and rolling gates | boundary and collapse/recovery tests | OPEN |
| R5 | Restart and reference reproduction | checkpoint comparisons, 100x prior evidence | OPEN |
| R6 | Preserve source and evidence | source commit, CI artifact digests, durable report | OPEN |
| R7 | Scoped branch only | compare main and experiment refs | OPEN |

Assumptions: A1 scaling both stock and carrying capacity preserves initial
stock fraction (high confidence; invalidate if the config changes).
A2 three screening seeds are exploratory, not statistical proof (high).
A3 1,000 periods are a finite observation, not indefinite sustainability.
A4 average posted quotes are a rough fixed-basket price proxy, not a CPI
or a causal test of real wages. No nominal wage or household policy changes.
R7 falsifiers: invalid factor/seed, malformed stock-flow, zero-stock absorbing
state, over-cap regeneration, zero baseline denominators, temporary collapse
with recovery, paired initial mismatch, exact restart and control replication.
Auth/deployment/service controls N/A: local research script, no new service
or public API. Full release/platform matrix N/A for this scoped experiment;
existing scoped Ubuntu regression only. No release or merge authorized.
Run from repo root:
`python -m research.run_resource_sensitivity --seed 42 --multiplier 6 --output results/e5-6x-42.json`.
Full per-period output and rolling windows stored in CI artifacts. Permanent
logged summary and gate ledger recorded after execution.

## Executed E5 results and R7 closure

Source `c5f740405678209c696d6b9a81623c6312eb3bbf`. [Sweep run](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47757935891): 24/24 jobs completed, 24,000 periods plus 480 replay-probe periods. [Scoped regression](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47757935774): 564 tests passed in 43.70s. All 24 cells conserved money/resources and passed restart comparison; 3/3 100x reference controls exactly matched prior logged outcomes. Within each seed, all eight arms shared one nonresource opening fingerprint and one end RNG digest. Every reported nonresource checkpoint for 5x through 100x matches the corresponding 100x seed exactly. This is checkpoint/statistic equivalence, not a claim of full trajectory equality.

| Multiplier | Passes | Last30 employment | Production | Final stock | Late100 extraction/period | Late100 regeneration/period | Net stock change over last100 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1x | 0/3 | 0.00% | 0.0 | 0 | 0.00 | 0.00 | 0 |
| 3x | 0/3 | 0.00% | 0.0 | 0 | 0.00 | 0.00 | 0 |
| 5x | 3/3 | 99.15% | 9652.0 | 1298006 | 19356.35 | 18514.43 | -84192 |
| 6x | 3/3 | 99.15% | 9652.0 | 2473266 | 19356.35 | 19348.17 | -818 |
| 8x | 3/3 | 99.15% | 9652.0 | 3829751 | 19356.35 | 19348.47 | -788 |
| 10x | 3/3 | 99.15% | 9652.0 | 5086918 | 19356.35 | 19347.69 | -866 |
| 20x | 3/3 | 99.15% | 9652.0 | 11168203 | 19356.35 | 19346.45 | -991 |
| 100x | 3/3 | 99.15% | 9652.0 | 59215594 | 19356.35 | 19345.69 | -1066 |

1x exhausted at period 32 in every seed; 3x exhausted at periods 224, 197, 244 (seeds 42/101/102). 5x passes the finite economic screen but all three stocks decline in the late100 window. Extraction 19,356.35 exceeds its theoretical regeneration ceiling 18,750; sustaining that extraction indefinitely is impossible with unchanged capacity/rate. Minimum tested finite-horizon economic pass is 5x, with the transition bracketed between 3x and 5x (4x untested; no monotonicity assumed). Minimum tested near-balanced candidate is 6x: mean late100 net -818.33 units vs -84,192 at 5x, final stock 2.473M. The late100 mean extraction requires K multiplier >=19,356.35/3,750 = 5.1617 at theoretical optimum. At 6x, logistic high-stock fixed point for constant mean extraction is approximately 2.473M. This is a useful consistency check, not a proof of stochastic stability. 6x reduces initial stock and carrying capacity by 94% versus 100x. No economic benefit observed in the reported statistics above 5x. No claim of empirical realism, exact continuous threshold or indefinite sustainability; all three screening seeds reused, later held-out qualification required.

| Requirement | Evidence state | Evidence |
|---|---|---|
| R1 | VERIFIED | source diff no engine/default changes; paired opening fingerprints |
| R2 | VERIFIED | 24 distinct cells, all present, 18 economic passes and 6 failures |
| R3 | VERIFIED | all period accounting and independent logistic/stock-flow checks executed |
| R4 | VERIFIED | preserved screen and regression/falsification tests |
| R5 | VERIFIED | 24 restart probes; 3 exact 100x summary/checkpoint/RNG matches |
| R6 | VERIFIED | immutable cell summaries, artifact inventory, source and workflow IDs |
| R7 | VERIFIED | main unchanged at 66a4ae2dddd3be35ffaa5982f44ed7aeffe38171 at closure; scoped branch only |

Execution evidence applies to Ubuntu/Python 3.11. Full cross-platform release qualification not applicable. No economic gate was weakened; failed economic arms are preserved, not repaired. No additional engine modifications or merge. Full per-period trajectories are CI artifacts subject to expiration; durable summaries are under e5-evidence/ and indexed by e5-resource-sensitivity-results.json. Next: E6 spending sensitivity at the 6x candidate (or 100x control for independent isolation); E8 combined sensitivity and E9 fresh-seed qualification. A finer resource sweep may later resolve 5–6x, but is not part of this completed grid.

## Corrected ecological interpretation (post-E5, before E6)

The original predeclared economic pass remains unchanged for reproducibility.
A separate retrospective necessary ecological gate now requires positive final
stock and mean late100 extraction <= maximum theoretical regeneration
(`research/resource_viability.py`). Joint economic/ecological passes:
1x 0/3, 3x 0/3, 5x 0/3, 6x 3/3, 8x 3/3, 10x 3/3, 20x 3/3, 100x 3/3
(15/24). 5x is a slow physical failure conditional on continued observed
extraction: capacity 3M, max growth 18,750, late extraction 19,356, final
stock 1.298M below the 1.5M logistic peak. Further decline reduces growth.
Do not infer exact exhaustion time or unconditional inevitable collapse if
economic demand later changes. 6x stock 2.473M is above the 1.8M peak and
near the stable high-stock fixed point of the constant-extraction logistic
model; headroom is (22,500/19,356.35-1) = 16.24%. Shocks or demand growth
can exceed it. The analytical multiplier 5.1617 is a consistency check,
not a new independent discovery.

The main empirical model result is exact equality of all logged nonresource
checkpoints and late economic statistics for 5x through 100x within seed.
The existing engine rations production when requested extraction exceeds
available stock (including before zero), but has no stock-dependent cost,
substitution or anticipatory conservation signal. At zero, logistic
regrowth is absorbing. This is a structural modeling limitation, not
evidence that real economies are insensitive to scarcity. Future dedicated
campaign: stock-dependent extraction cost, price transmission and
substitution with explicit revenue recycling, independent of E6–E9
qualification; do not silently introduce it into the frozen reference.
The retrospective gate is necessary, not sufficient for indefinite
sustainability; retain observed drift and fresh-seed qualification.
