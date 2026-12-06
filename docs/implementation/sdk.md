# Local Python SDK and CLI (F1)

Use `from civitas import sdk`. Scenario validation accepts a Scenario, dictionary, or JSON file. `sdk.run(scenario, output, steps=2, audit_ledger=True)` creates original CSV, SQLite, journal, configuration and checkpoint files plus a sealed run manifest, opening checkpoint and JSON observations. `sdk.resume(checkpoint, output, steps=2)` continues the saved state. Use new or empty output directories; existing results are intentionally protected, rather than silently mixing traces from different runs. Single writer per output. The original CLI commands and legacy artifacts remain available; old unsealed artifacts cannot be treated as source-bound SDK runs. A hash is integrity evidence, not authentication.

```sh
civitas validate --scenario scenarios/market.json
civitas run --scenario scenarios/market.json --steps 2 --audit-ledger --output results/a
civitas resume --checkpoint results/a/checkpoint.npz --steps 2 --output results/b
civitas inspect --run results/a
civitas audit --run results/a
civitas compare --left results/a --right results/a --metric production_units
civitas export --run results/a --output results/a.csv
civitas suite --plan plan.json --output results/suite --max-new-cells 1
civitas suite --plan plan.json --output results/suite
civitas verify --suite results/suite
```

Plan JSON follows docs/implementation/experiments.md, with schema_version 1, base scenario object and unique seeds. Legacy `suite --scenarios ...` remains supported. `verify --historical` does not permit resuming a mismatched runtime. Inspect validates file hashes and metadata; audit replays every period and compares all saved checkpoint members, including RNG. Independent transaction auditors execute for trace-enabled runs only. Compare aligns actual step IDs, retains missing values, and does not infer causation. Mixed-unit metrics need explicit physical interpretation. JSON export preserves null and nested typed values; CSV uses empty fields for null and JSON for nested objects. Results are synthetic, not empirical evidence.

## K1 replay coverage

Exact replay regenerates `metrics.csv` from replayed period metrics and compares the complete CSV, including column names and all rows. It verifies deterministic metadata and the logical SQLite run record against replay, including consistency between duplicated metadata. Wall-clock time and platform-description telemetry are not independently replayable; recorded values are checked for consistency, not authenticity. Manifest digests alone do not authenticate authorship or establish the provenance of the opening state. Earlier source-bound runs require the original source/runtime; use the patched version to generate fresh auditable runs. Economic rules and output formats are unchanged.
