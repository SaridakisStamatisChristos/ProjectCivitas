# Campaign A baseline qualification

Qualified source revision: `e1c448a31de1e35517e5e9dbbd06fc11c2c5876d`. The accompanying evidence-only commit
does not change executable code, dependencies, scenarios or research inputs.

## Causal recovery

- Stable: `85d9671978df6ce40a58e895aee5cb1d2a938a58` (main).
- Recovered development: `77eed02ff5071e1914bb7403c3f181d7d248f3d3`.
- Continuation branch: feature/civitas-master-a-j, derived from that exact head.
  Original development and main branches remain unchanged.
- Complete original Git blob inventory: baseline-inventory.json (all
  original files including source, tests, scenario JSON, research shards and
  archives; tree hash 9f4b1fb10fb6e60c06b747f79df200df1ff37929).
- Scenario schema 1; world-genesis optional provenance; checkpoint readers
  support formats 1–6. See development.md for the scheduler and contracts.
- No original workflows and no PRs were returned by initial inspection.
  Listing tags was unavailable through the repository connector. No tags
  or release references were created, changed or deleted.

## Executed observations

| Gate | Exact revision | Result | Actions |
|---|---|---|---|
| Initial combined suite | 24648d9 | 267 passed, 30.07s | [47582909805](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47582909805) |
| Numeric/rollback | 278dfe0 | 275 passed, 60.98s | [47583349308](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47583349308) |
| Checkpoint validation | 8ae2d26 | 288 passed, 23.99s | [47583705098](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47583705098) |
| Monetary rate edges | 95398d8 | 297 passed, 50.04s | [47584144695](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47584144695) |
| Integrated baseline | e1c448a | 297 passed, 28.73s; 0 failed/skipped; legacy parity and CLI run/resume | [47584267692](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47584267692) |
| Native portability | e1c448a | Ubuntu 29 passed (0.93s), Windows 29 passed (0.43s); installed package, CLI fresh/resume both pass | [47584267856](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47584267856) |
| Retained research | e1c448a | Restored and reaggregated archive; re-executed 3 matched seeds; benchmarks | [47584267743](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47584267743) |

Scoped runner: Ubuntu x86_64, CPython 3.11.18, NumPy 2.4.6, pytest 9.2.0.
Legacy parity independently launches immutable main in a separate worktree,
compares all 3,168 projected legacy metric cells across 12 fresh cases and
1,584 recovered checkpoint metric cells; all equal. Native Windows runner
reports Windows-10-10.0.26100-SP0 and NumPy 2.4.6. Artifacts:
15959473910 (scoped), 15959638568 (Ubuntu), 15959543095 (Windows),
15959598721 (research). No claim about the full release matrix.

## Research reproduction

`python -m tools.qualification.research_baseline --output qualification-research`

Six credit pathway shards verified against the committed digest manifest.
Twelve historical lifecycle seed pairs (24 simulations, 576 periods) restored
with per-shard SHA-256 and exact published aggregate. Historical results remain
untouched. New subset: seeds 1–3, six simulations, 144 independently audited
periods. All current accounting checks passed. Of 1,296 compared metric cells,
1,293 match exactly. Each of the three intervention arms differs only in its
first-period loan default: retained 1,049 cents, current 900 cents. Direction
and amount are consistent with the previously committed creditor-protected
dividend control, which retained an additional 149 cents for creditor recovery.
This is a source/behavior difference, not exact replication of the historical
intervention. The source change is inspectable in dividend_policy.py and the
historical experiment predates that guard; no causal ablation claim is made.
Current three-seed aggregate: three liquidations, 2,700 default cents,
mean terminal output 7.6667 (control) versus 4 (intervention). These are
engineered stress cases, not real-world bankruptcy statistics.

## CPU reference measurements

AMD EPYC 7763 runner, Linux x86_64, Python 3.11.18, NumPy 2.4.6, seed 7.
Unnormalized default economy, optional lifecycle/capital/credit off. Separate
process per workload; RSS includes interpreter, arrays and transient allocations.

| Agents | Periods | Initialization (s) | Simulation (s) | State array bytes | Peak process RSS bytes |
|---:|---:|---:|---:|---:|---:|
| 10,000 | 24 | 0.020104445 | 1.601759095 | 440110 | 51122176 |
| 100,000 | 3 | 0.102254205 | 1.571648482 | 4396510 | 70164480 |

All maximum money/resource/goods/capital discrepancies are zero. Measurements
apply to this specific runner and workload, not hardware-independent guarantees.

## Closure boundary

Campaign A has runtime evidence for the required regression, rollback,
numeric boundaries, portable smoke and selected archive/benchmark gates.
Direct transition helpers are internal to the engine transaction. Full
adversarial review of newly introduced behavior is required at every later
campaign. Tag enumeration was unavailable at kickoff; it does not change
source ancestry. No empirical validation, full platform matrix, release
candidate or merge is claimed. Next: B1 legal identity registry, preserving
the legacy fixed-slot mode, before B2–B5.
