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
