# CIVITAS master implementation — requirement-to-evidence register

Source: CIVITAS Master Implementation Handoff v1.0, 2026-12-06. Baseline `77eed02ff5071e1914bb7403c3f181d7d248f3d3`; stable `85d9671978df6ce40a58e895aee5cb1d2a938a58`. Rows distinguish accepted baseline gates from observed or historical implementation leads. CLOSED records a completed campaign gate at the linked exact source revision. OPEN includes uninspected functionality; PARTIAL means prior implementation or partial inspection, not current runtime evidence. Paths with bare filenames refer to `src/civitas/` unless otherwise indicated.

| ID | Requirement | State | Implementation / historical evidence | Current gate evidence / next action |
|---|---|---|---|---|
| A1 | Repository and causal recovery | CLOSED | Baseline inventory and immutable ancestry, requirements register | campaign-a-qualification.md; full Git blob manifest; tag enumeration unavailable, no tag mutation |
| A2 | Integrated regression baseline | CLOSED | Full suite, legacy parity, actual v0.1 checkpoint and CLI | e1c448a; Actions 47584267692: 297 passed, 12 fresh/restart parity cases |
| A3 | Numeric and transactional safety | CLOSED | numeric.py, engine.py, state.py, persistence.py, finance.py, market_rules.py, model.py; boundary, rollback and randomized tests | e1c448a; 297 regression tests, 29 selected on both native platforms; internal helper contract documented |
| A4 | Contracts and portable development | CLOSED | development.md; scoped, portable and release workflows | e1c448a; Actions 47584267856: installed package and CLI smoke native Ubuntu/Windows; release matrix not run |
| A5 | Reproducible research baseline | CLOSED | research_baseline.py; campaign-a-qualification.md | e1c448a; Actions 47584267743: six credit shards, 12 archived lifecycle pairs, three replicated pairs, 1293/1296 equal cells, benchmark 10k/100k; source difference recorded |
| B1 | Legal economic identity and registry | CLOSED | firm_registry.py; firm_identity_audit.py; legal-firm-identity.md; format-7 checkpoints | c9de2a3; Actions 47584782455: 304 passed, stale ID rejection, creation/exit/restart and legacy parity |
| B2 | Insolvency and claims | CLOSED | claims.py; finance.py; creditor-priority.md | ca83b2b; Actions 47585057621: 314 passed, 10 analytical priority/distress cases and legacy parity |
| B3 | Salvage and liquidation market | CLOSED | salvage.py; physical/cash/book audits; salvage-market.md | a02cad6; Actions 47585326327: 319 passed, full/partial/zero bid cases and legacy parity |
| B4 | Genuine incorporation and ownership | CLOSED | incorporation.py; firm_registry.py; incorporation.md; test_incorporation.py | 796a9cb; Actions 47585613979: 324 passed, legacy parity and CLI green; funded distinct firms and equal share/title subscriptions; no secondary active-share market |
| B5 | Lifecycle research and verification | CLOSED | firm_claims_audit.py; research/run_legal_firm_lifecycle.py; test_firm_claims_audit.py; campaign-b-qualification.md | ded73a6; Actions 47586080468: 327 passed, legacy/CLI green; 47586080509: 72 simulations, 864 independently audited periods, zero discrepancies |
| C1 | Typed commodities and units | CLOSED | commodities.py; commodity-contract.md; typed opening/closing balances | 1305bd8; Actions 47615244586: 335 tests passed; legacy and checkpoint parity green |
| C2 | Input-output recipes and procurement | CLOSED | production_network.py; production-network.md; engine and accounting integration | f2b69d9; Actions 47615616697: 340 passed; exact legacy trajectory/checkpoint parity and CLI green |
| C3 | Inventory, logistics and title | CLOSED | logistics.py; logistics_audit.py; logistics.md; format 9 | f652f17; Actions 47616119123: 345 passed, exact legacy parity and CLI; lifecycle research 47616119156 green |
| C4 | Multiple resources/environment accounts | CLOSED | environment.py; environment_audit.py; environment.md; format 10 | e9230f5; Actions 47616461122: 350 passed, legacy/CLI green; lifecycle research 47616461124 passed |
| C5 | Network research and audit | CLOSED | commodity_audit.py; research/run_production_network.py; campaign-c-qualification.md | 6566acf; Actions 47616814300: 352 passed; 47616814232: 16 simulations, 384 periods, zero discrepancies, 4 closures and 8 transit disposals |
| D1 | Financial domain/contract specification | CLOSED | financial-contract.md; financial_contract.py; test_financial_contract.py | 357 tests passed at cea8e60; scoped CI 47617382447; reference journal only; production D2–D4 open |
| D2 | Interest-bearing direct credit | CLOSED | interest.py; finance.py; interest-credit.md; integrated state, book/claim audit and format 11 | 22628c5; Actions 47621619436: 365 passed, exact legacy and recovery green; lifecycle 47621619425 green |
| D3 | Banking mode | CLOSED | banking.py; bank_audit.py; banking.md; format 12 | c57b1fb; Actions 47622387174: 370 passed, legacy and CLI green; solvent queue, insolvency haircut, wind-down, checkpoint tests |
| D4 | Fiscal and monetary authority | CLOSED | fiscal.py; fiscal_audit.py; fiscal.md; format 13 | 5301f8a; 47622815965: 374 passed, legacy/CLI green; funded treasury debt and budget |
| D5 | Financial stress and verification | CLOSED | research/run_financial_systems.py; fixed new-contract rate shock; integrated tests and CI; campaign-d-qualification.md | 4bf309a; 377 passed, legacy/CLI green (47623291461); 24 simulations, 288 audited periods, zero discrepancies (47623291462) |
| E1 | Replication and diagnosis | CLOSED | research/run_contraction_replication.py; historical source and schema projection; campaign-e1-summary.json | 96f7df6; 377 passed (47623791736); 20 reruns, 1248 periods, 41184 exact metric cells and 20 RNG matches (47623791685) |
| E2 | Mechanism alternatives and falsification | CLOSED | market_rules.py; engine.py; optional discretionary reserve; behavioral-rules.md; campaign-e2-summary.json | 0b28661; 384 tests (47624030487); 48 matched runs, 2304 periods, zero discrepancies, held-out adverse results retained (47624030523) |
| E3 | Statistical experiment framework | CLOSED | experiments.py; validated plan, source-bound manifest, atomic deterministic shards, contrasts, failures/resume | 068a9c3: 24 simulations per suite, 576 periods, exact resume/full match (47624376476); subsequent 21f582b: 389 regression passes (47624493942) |
| E4 | Long-horizon and scale qualification | CLOSED | scale_matrix.py; scale-research.yml; full persisted-state restart digest; campaign-e4-summary.json | 9a6ed4f; Actions 47626073065: 19/19 cells, 1614 periods, 808 exact restart periods, zero discrepancies, no deferred cells; 391 regression passes (47626073038) |
| E5 | Scientific validity/calibration pathway | CLOSED | calibration.py; run_calibration.py; calibration.md; local provenance-checked CSV; independent train/holdout grid | 1cbb78d; Actions 47626554863: 9 candidates, zero synthetic train/holdout loss; 398 tests, legacy and CLI green (47626554847); no empirical validation claimed |
| F1 | SDK/CLI/experiment management | CLOSED | sdk.py, cli.py, tests/test_sdk.py, sdk.md | 24efde0; Actions 47631804567: 402 passed; legacy and CLI green; source-bound audit/compare/export, plan resume; full matrix deferred F5 |
| F2 | Scientific visualization | CLOSED | visualization.py, experiments.py, sdk.py, cli.py, test_visualization.py, visualization.md | 81bbd69; 47632407187: 407 passed in 61.65s; legacy/CLI and actual PNG/SVG green, artifact 15980407541; mixed-unit rejection and book checkpoint oracle |
| F3 | Interactive workstation | CLOSED | workstation.py, workstation.html, cli.py, test_workstation.py, workstation.md | 1f2ecd7; 47633071304 410 passed in 46.43s; legacy/CLI/plots green; native Windows and Ubuntu portable checks green; 47633071229 native startup/HTTP recovery; actual DOM check deferred to F4/F5 |
| F4 | Documentation/examples/packaging | CLOSED | README.md, README.history.md, docs/assets, examples/quickstart.py, THIRD_PARTY_NOTICES.md, MANIFEST.in | 4c1a1f1; 47633626062: 410 passed; wheel/sdist clean installs, actual example and all 22 README links; artifact 15980504440 |
| F5 | v0.2 candidate | IMPLEMENTED | v0.2.0rc1 metadata, explicit migration, native matrix and browser probes | d477d63 scoped 47634358148 green; PR #1; full matrix 47634496785 queued; F5 OPEN |
| G1 | Population lifecycle | OPEN | Fixed population baseline | No exact-head runtime result; Stable IDs, demographic events, estate settlement |
| G2 | Skills, education and needs | PARTIAL | state.py; model.py | No exact-head runtime result; Lifecycle participation and resource-accounted education |
| G3 | Spatial regions and migration | PARTIAL | model.py; docs/v02_region_information.md | No exact-head runtime result; Location/capacity/migration and transfer accounting |
| G4 | Housing and public services | OPEN | No verified implementation | No exact-head runtime result; Capacity, title and resource/funding reconciliation |
| G5 | Demographic research | OPEN | No verified implementation | No exact-head runtime result; Matched experiments, estate and demographic audits |
| H1 | Institutional contract and rights | OPEN | No verified implementation | No exact-head runtime result; Versioned authority and effective dates |
| H2 | Collective decisions and voting | OPEN | No verified implementation | No exact-head runtime result; Voting/eligibility/ties/abstention |
| H3 | Fiscal governance and public goods | OPEN | Baseline fiscal transfers only | No exact-head runtime result; Bounded enacted policy and feasible projects |
| H4 | Institutional alternatives | OPEN | Baseline ownership arrays | No exact-head runtime result; Control rights, profit/loss and transitions |
| H5 | Governance experiment suite | OPEN | No verified implementation | No exact-head runtime result; Matched controls and governance/economy audit |
| I1 | Technology registry | PARTIAL | model.py exogenous automation | No exact-head runtime result; Versioned techniques and prerequisites |
| I2 | Research and innovation investment | OPEN | No verified implementation | No exact-head runtime result; Finite R&D inputs and seeded success/failure |
| I3 | Diffusion and adoption | OPEN | No verified implementation | No exact-head runtime result; Prerequisites, costs and transition delay |
| I4 | Automation/labor/structural change | PARTIAL | model.py; engine.py | No exact-head runtime result; Technology-linked recipes, skills, retraining and entry |
| I5 | Technology research | OPEN | Legacy automation scenarios only | No exact-head runtime result; Paired innovation/diffusion experiments |
| J1 | Social networks and interaction | OPEN | No verified implementation | No exact-head runtime result; Bounded graphs and identity-safe replay |
| J2 | Integrated world orchestration | PARTIAL | world_genesis.py; scenarios/world_genesis/ | No exact-head runtime result; Cross-module events and disabled-mode parity |
| J3 | Multi-society interaction and shocks | OPEN | Regional market access only | No exact-head runtime result; Common-currency settlement and consolidation |
| J4 | Emergent behavior observatory | OPEN | No verified implementation | No exact-head runtime result; Null models, actual figures and comparisons |
| J5 | v0.3 candidate | OPEN | No qualified v0.2 substrate | No exact-head runtime result; G–J closure and exact-SHA full qualification |

For each later change add exact source SHA, code/test IDs, experiment artifact identity, execution environment and limitations. Do not copy historical PASS into current gates.
