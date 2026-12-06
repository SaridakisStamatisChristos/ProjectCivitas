# General deterministic experiment suite

Plan schema 1: base scenario dictionary, unique nonnegative seeds, factor mapping
(field -> nonempty distinct values), optional shock schedule, output metric names,
and optional strict initial/RNG matching flags. Cartesian grid bounded at 4096
cells and 10000 periods per cell. Existing automation and new-contract credit
rate schedules are supported; conflicting or out-of-horizon shocks are rejected.
Factors are applied through ordinary scenario validation, not arbitrary code.

One writer per directory. The manifest contains complete resolved scenarios and
factor-group/cell/experiment SHA-256 identities, Python/NumPy/system/architecture
and installed source-tree digest. Each complete cell is independently sealed,
atomically written, validated before reuse, and includes every period's observed
metrics plus initial/end state and RNG identities. A partial cell is rerun from
its seed; completed cells are never silently overwritten. A failed cell retains
an append-only failure attempt. Missing, unexpected, stale or corrupt cells fail
verification. Checksums are integrity checks, not signatures or proof against a
malicious party who recomputes all metadata. Strict resume rejects source/runtime
changes; historical inspection can request require_current=False, but never
reuses historical cells for execution. No cross-platform bitwise guarantee.

Terminal metrics are summarized per group, with missing values explicit.
Paired differences match seed identifiers rather than list order; approximate
normal 95% Monte Carlo intervals summarize simulator variability only. Matched
initial states/RNG are checked and reported, not assumed for population factors.
No claim of empirical inference or policy benefit. See editable
scenarios/experiments/behavior_grid.json. SDK calls run_suite, verify_suite.
