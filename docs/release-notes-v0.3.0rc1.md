# CIVITAS v0.3.0rc1 — Integrated Artificial Society Laboratory

Qualified release candidate for local, CPU-only research into artificial economies and societies. All 50 implementation gates (A1–J5) closed on 2026-12-06.

## Highlights
- Deterministic heterogeneous households, firms, market mechanisms, production, resources, finance and fiscal policy.
- Demography, geographic mobility, public services, institutions, elections and organizational control.
- Funded research, innovation, technology rights and adoption, sparse social networks, integrated Genesis and common-currency exchange with shocks.
- Python SDK, CLI and local browser workstation; reproducible experiment plans, observatory plots, timelines, networks and CSV/SVG/JSON exports.
- Source-bound checkpoints, replay and event-stream verification; actual prior-source migration formats 3–17 and historical parity.

## Qualification
522 distinct tests passed on each of eight Ubuntu/Windows Python 3.11–3.14 configurations, plus actual Chromium verification: 9/9 jobs. Integrated 12-period exact checkpoint replay (5+7), installed package and exports were checked. [Exact candidate](https://github.com/SaridakisStamatisChristos/ProjectCivitas/commit/5f4e20b22f8cee10465469ea46ec99c9b25c10ac) · [Full qualification](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47657362760) · [Evidence report](https://github.com/SaridakisStamatisChristos/ProjectCivitas/blob/main/docs/implementation/J5-qualification.md).

The final source was consolidated into main by PRs #2 and #3; subsequent documentation updates are not a new executable qualification.

## Installation
From an extracted source archive or clone, run `python -m pip install '.[plot]'`, then `civitas --help` or `civitas workstation --workspace results/workstation`. Initial dependency installation may require internet; runtime is local. MIT license.

## Scope and limitations
This is a release candidate, not a stable or empirically calibrated economic forecast. Synthetic research, negative controls and engineering invariants do not establish external validity. Replay depends on source and numerical environment. Network plots are bounded to 2,000 people; full graph JSON is available.
