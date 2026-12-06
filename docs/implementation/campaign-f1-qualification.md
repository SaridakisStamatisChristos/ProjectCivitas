# Campaign F1 — SDK and CLI qualification

- Exact executable source: `24efde07b968b37bfdcfd728966f2a9f8684b708`.
- [Scoped regression 47631804567](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47631804567), job 146025829308: Python 3.11.18 Ubuntu, 402 tests passed in 44.22 seconds; legacy trajectories/checkpoint parity and fresh/resume CLI smoke succeeded. Artifact IDs: 15979443882.
- Implemented SDK/CLI: sdk.py, cli.py, test_sdk.py, sdk.md. Run/replay/continuation, zero periods and undefined labor metrics, tamper rejection, plan suite interruption/resume, verification, comparison and JSON/CSV export are exercised. Existing scenarios are editable JSON.
- Decisions: single writer, new/empty output directories only; historical unsealed runs retain their original format/tools but cannot claim sealed provenance. Audit requires matching source/runtime and replays all persisted state; transaction-level independent checks apply only with trace enabled. No empirical claim. Native package qualification deferred to F5.
- F1 scoped gate closed; 26/50. Next F2.
