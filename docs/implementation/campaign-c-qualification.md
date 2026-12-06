# Campaign C — physical production network qualification

Exact executable source: `6566acf15f8b2edc6cfd0c431e82735091781571`. The following evidence-only commit preserves that tree's implementation.

| Gate | Exact tested source | Executed evidence |
|---|---|---|
| C1 | 1305bd8f2465dbed79b622065cd1007391df5fe5 | [47615244586](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47615244586), 335 tests passed |
| C2 | f2b69d94204e1c55370845d527978a691c21d2f1 | [47615616697](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47615616697), 340 tests passed |
| C3 | f652f17688c359f8b78f46ffad45ebc8e62e4747 | [47616119123](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47616119123), 345 passed, [lifecycle 47616119156](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47616119156) green |
| C4 | e9230f538883336d81936226cf2d5f053a68066f | [47616461122](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47616461122), 350 passed, [lifecycle 47616461124](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47616461124) green |
| C5 | 6566acf15f8b2edc6cfd0c431e82735091781571 | [47616814300](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47616814300), 352 tests passed in 30.93s; [research 47616814232](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47616814232) |

All final scoped runs include exact legacy trajectory and checkpoint parity and CLI run/resume. Latest regression artifact [15973488834](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47616814300/artifacts/15973488834). Native Windows remains qualified at A, not rerun for C; full release matrix deferred to F5/J5.

The original C2 commit failed legacy traced scenarios because the cash auditor required a new optional metric even in disabled modes. Repair retained the original schema. The first C5 run failed its in-transit disposal assertion because the shock was applied at scheduled delivery; the corrected shock precedes the delivery and requires genuinely undelivered title. Neither failure is silently dropped.

## Combined executed research

Four matched seeds, 1,000 agents each, 24 periods, four arms, 16 simulations and 384 independently audited periods. Raw cases and event streams: [artifact 15974150173](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47616814232/artifacts/15974150173), raw cases SHA-256 `eddbde56766a861434d13b182f142ead5eec4efe329efeaa80fff6d79c43e144`. Structured summary captured in campaign-c-research-summary.json. Artifact retention subject to GitHub policy. Regenerate on the exact source:
```sh
python -m pip install -e .
python -m research.run_production_network --output qualification-network
```

| Arm | Final output, cumulative across four seeds | Intermediate cash (cents) | Defaults (cents) | Closures | Shipment disposals |
|---|---:|---:|---:|---:|---:|
| jit | 2816 | 121152 | 0 | 0 | 0 |
| buffered | 2048 | 101856 | 0 | 0 | 0 |
| bottleneck | 720 | 35040 | 0 | 0 | 0 |
| failure | 960 | 51456 | 366400 | 4 | 8 |

All tracked cash, bilateral principal, firm book equity, physical goods,
capital, primary resource, individual commodity and environmental balances
were exact. Independent replay checks stock location/title, recipe quantities,
carrying cost, environmental source/sink flow and actual settlement. Failure
stress uses real opening household savings and transfers existing firm cash
to a peer; the shock is not an endogenous bankruptcy-frequency estimate.
No positive intervention outcome assumed: buffered delivery produced lower
cumulative final output than JIT in this specific setup; extraction cap
and engineered failure reduced it further. No empirical conclusion or
statistical significance asserted.

## Explicit scope limits

Fixed-proportion single-output recipes, no input substitution; finite
per-firm commodity buffers, deterministic paid dispatch and title at
dispatch, no spatial carrier network. Input stocks of failed firms are
scrapped explicitly, while existing finished goods and capital salvage
continues. Environmental model adds capped resource and emission
reservoirs to the primary historical resource; no extraction fee on
secondary resources. Production allocation is conservative: unused
resource reservations after procurement are not reallocated. These are
declared model choices, not calibrated industrial processes. Formats
1–10 supported for compatible scenarios. Legacy defaults unchanged.

C1–C5 accepted within these model contracts. D1 financial domain and
contract specification is next; do not begin D3 banking before D2
direct credit is independently qualified.
