# CIVITAS
**Computational laboratory for reproducible artificial economies and societies**

Current development train: **0.3.0rc1 (candidate under qualification)** · Python 3.11+ · MIT · local-first, CPU-only, no network service required.

![CIVITAS architecture](docs/assets/architecture.svg)

CIVITAS simulates heterogeneous households, firms, markets, production, resources, financial claims and fiscal policy. Campaigns A–E qualified the economic substrate; F exposes it through a public SDK, command line, scientific plots and a local browser workstation. The v0.2 economic candidate was qualified separately. Campaigns G–J extend the economic substrate with demographic, institutional, technological and social dynamics, integrated regional exchange and an evidence-bound observatory. The v0.3 candidate is subject to final qualification and is not a stable release. Main remains unchanged.

## Run locally

Clone the development branch and enter its root. Create a virtual environment:

```sh
python -m venv .venv
```

Activate with `source .venv/bin/activate` (Ubuntu/macOS) or `.venv\Scripts\Activate.ps1` (Windows PowerShell). Install the optional scientific plots and tests:

```sh
python -m pip install '.[plot,test]'
civitas --help
python examples/quickstart.py --output results/demo
civitas workstation --workspace results/workstation
```

The workstation listens on loopback only. Edit a scenario, validate and run, pause at a period boundary, resume from persisted state, inspect data, compare and export. The browser does not own authoritative simulation state. Use a new or empty output directory per run. After installation, runtime execution requires no external service.

## Reproducible CLI workflow

```sh
civitas validate --scenario scenarios/market.json
civitas run --scenario scenarios/market.json --steps 12 --output results/market
civitas audit --run results/market
civitas resume --checkpoint results/market/checkpoint.npz --steps 6 --output results/continuation
civitas plot --run results/market --metric production_units --output results/production.svg --data results/production.json
```

For programmatic use, import `civitas.sdk` and call `run`, `resume`, `audit_run`, `inspect_run`, `compare_runs`, `export_run`, or the plan-based experiment API. See [SDK contracts](docs/implementation/sdk.md), [visualization](docs/implementation/visualization.md), and [workstation](docs/implementation/workstation.md).

## Integrated artificial societies

```sh
civitas genesis --society --mode configured --population 48 --seed 101 --output results/world
civitas verify-world --world results/world
civitas run --scenario results/world/scenario.json --steps 12 --output results/society
civitas audit --run results/society
civitas observatory --run results/society --output results/observatory
```

The browser's Society template creates an editable integrated configuration. Inspect completed society timelines, network figures and JSON exports alongside scalar plots and comparisons. See the [integrated orchestration](docs/implementation/orchestration.md), [exchange contract](docs/implementation/societies.md) and [observatory](docs/implementation/observatory.md). The common-currency isolation control restricts exchange routes, not every shared financial or labor institution.

| Layer | Model scope |
|---|---|
| Demography | Births, deaths, inheritance, household formation, age/skill cohorts, migration |
| Institutions | Authorization, elections, prospective fiscal policy, organizations |
| Innovation | Funded research, knowledge rights, adoption delays, actual production |
| Social | Bounded graphs, peer quotes, reproducible topology, measured network structure |
| Regional exchange | Settled goods flows, migration costs, knowledge transfers, directional shocks |
| Observability | Exact checkpoint replay, cohort trajectories, institutional timelines, actual figures |

## Observed research results

![Historical market topology trajectories](docs/assets/market-topology.svg)

The chart uses the archived [reference period records](research/v02_market_ablation_12/reference/reference_periods.csv), averaging production per person across 12 seeds per topology at each of 24 periods. It is an illustration of historical model outputs, not a new experiment, empirical calibration, or an agent-matched causal comparison. See the [archived metadata](research/v02_market_ablation_12/reference/metadata.json) and the original [historical README](README.history.md).

## Economic capabilities and boundaries

| Area | Qualified scope |
|---|---|
| Firms | Legal identities, funded incorporation, insolvency and settlement |
| Production | Typed commodities, recipes, logistics, resources and environmental accounts |
| Finance | Matched claims, interest-bearing credit, constrained banking and fiscal debt |
| Research | Replication, factorial experiments, resumable shards, scale and synthetic calibration |
| Workstation | Source-bound artifacts, replay, scientific plots, local interactive execution |

Monetary values are model units, not real currency forecasts. Physical quantities have explicit commodity units. Missing metrics are not zero; mixed-unit aggregates are rejected. Seed uncertainty is Monte Carlo variation, not empirical confidence. Behavioral rules and synthetic calibration do not establish external scientific validity. Current development does not claim general-equilibrium optimality or predictive policy validity.

## Qualification and development

- [Requirements and exact evidence register](docs/implementation/requirements.md)
- [Durable continuation checkpoint](CHECKPOINT.md)
- [Campaign A](docs/implementation/campaign-a-qualification.md) · [B](docs/implementation/campaign-b-qualification.md) · [C](docs/implementation/campaign-c-qualification.md) · [D](docs/implementation/campaign-d-qualification.md) · [E](docs/implementation/campaign-e-qualification.md)
- [F1](docs/implementation/campaign-f1-qualification.md) · [F2](docs/implementation/campaign-f2-qualification.md) · [F3](docs/implementation/campaign-f3-qualification.md)
- [Development guide](docs/implementation/development.md)

```sh
python -m pytest
python -m pip install build
python -m build
```

The release matrix is reserved for candidate gates. Historical artifacts retain their original source/runtime identities. For exact replay, use their original compatible source, configuration and numerical environment.

[MIT license](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md) · [Changelog](CHANGELOG.md)
