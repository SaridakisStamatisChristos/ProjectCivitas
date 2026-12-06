# J5 qualification — v0.3.0rc1

> Subsequent disposition (2026-12-06): owner-authorized [PR #2](https://github.com/SaridakisStamatisChristos/ProjectCivitas/pull/2) and [PR #3](https://github.com/SaridakisStamatisChristos/ProjectCivitas/pull/3) merged the candidate and evidence into main. The qualification record below is preserved as written at closure, including historical pre-merge statements. The frozen tested source remains unchanged.

**CLOSED** 2026-12-06. All 50 A–J campaign gates have recorded closure evidence. Exact executable source `5f4e20b22f8cee10465469ea46ec99c9b25c10ac`, preserved on `release/v0.3.0rc1`. [PR #2](https://github.com/SaridakisStamatisChristos/ProjectCivitas/pull/2) remains open for review and must not be merged without owner authorization.

## Exact-candidate release evidence

[Full release qualification 47657362760](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47657362760) completed successfully, all nine jobs green. The workflow explicitly checks out the PR head rather than the synthetic merge SHA; artifact names use the GitHub merge-event SHA. Logs identify the candidate revision. Scoped regression [47657242429](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47657242429) also passed all 522 tests at that revision.

| Python | Ubuntu | Windows |
|---|---|---|
| 3.11 | 522 passed | 522 passed |
| 3.12 | 522 passed | 522 passed |
| 3.13 | 522 passed | 522 passed |
| 3.14 | 522 passed | 522 passed |

4,176 native test executions, not 4,176 distinct tests. All eight jobs built and installed distributions, verified historical v0.1 parity and actual prior-source economic checkpoint formats 3–13, then migrated actual v0.3 development source checkpoint formats 14–17. Each of the latter resumed four periods, matching 45, 46, 48 and 50 saved state members respectively. Each executed an installed integrated society of 12 periods, split 5+7, with exact final checkpoint equality, replay audit and actual CSV/SVG/JSON observatory exports. CLI run/resume/audit/plot and quickstart succeeded. Actual Chromium 159.0.8154.6 exercised three jobs and 13 periods, including the society workflow, with no external requests or browser errors.

## Evidence artifacts

- [release-browser-57204edbd59fd0b225fe23a0a4198331ff9571a4](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47657362760/artifacts/15990349693) — sha256:f9c733a9bf756903f063429055c4167b6280b2baff2979e55a5feae8fe01c417
- [release-ubuntu-latest-py3.11-57204edbd59fd0b225fe23a0a4198331ff9571a4](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47657362760/artifacts/15990946988) — sha256:349d963a044bc97f71880d8cec0fa5888b7546575345ab76c1648a5240a55208
- [release-ubuntu-latest-py3.12-57204edbd59fd0b225fe23a0a4198331ff9571a4](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47657362760/artifacts/15990753575) — sha256:fe85a5728f091d7d26be9c8d5724c4c715a0912b68e57d3e5f86b8eeaf7a4647
- [release-ubuntu-latest-py3.13-57204edbd59fd0b225fe23a0a4198331ff9571a4](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47657362760/artifacts/15990129907) — sha256:fb6afeca17528b17f07a6f6ba871983cabe202a477d7c8c8edc66a79e639cc1d
- [release-ubuntu-latest-py3.14-57204edbd59fd0b225fe23a0a4198331ff9571a4](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47657362760/artifacts/15991017825) — sha256:e2e9c9815313058a61e2a86ba26b65638824ab56fed9525244ff130e8f93e8f3
- [release-windows-latest-py3.11-57204edbd59fd0b225fe23a0a4198331ff9571a4](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47657362760/artifacts/15991068013) — sha256:93e3cecd5a051f5e032ec17366657ea54f10e1ea6c461e6a46d88499d4a991bb
- [release-windows-latest-py3.12-57204edbd59fd0b225fe23a0a4198331ff9571a4](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47657362760/artifacts/15990928375) — sha256:fdb543f879cc3d1b20b7a38f30702d3390b0bd975216e05f39c55cde356ee143
- [release-windows-latest-py3.13-57204edbd59fd0b225fe23a0a4198331ff9571a4](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47657362760/artifacts/15991032172) — sha256:b7f3552101c8c0c6461db648f922600baf3436a80013e7316c44289dead3cc64
- [release-windows-latest-py3.14-57204edbd59fd0b225fe23a0a4198331ff9571a4](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47657362760/artifacts/15990968145) — sha256:fc3b002b449a6fcacdaa40976f991543027b048234b173bd5ce12b73bcd6d9b3

## Repairs, decisions and limits

- J5 prepared versioned packaging, explicit older checkpoint compatibility, updated README/changelog/notices, society browser templates/timeline/network exports, and installed integrated qualification. Preliminary scoped 47657076742 was green. The final candidate corrected the Genesis fixture path and exercised actual checkpoint resume; SDK audit now independently regenerates and compares every deterministic exported JSONL event stream, with a regression for a re-sealed forged journal. Final scoped and release gates reran on the changed source. No failed full J5 matrix or unverified runtime changes remain at closure.
- Campaigns I5 and J4 retain fixed-seed synthetic factorial research, negative controls and actual observations, not empirical causal claims. Regional isolation is scoped to the exchange channels; shared institutions and other model assumptions remain as documented. Graph figures are bounded to 2,000 people; full graph data is available as JSON. Replay evidence is tied to source and runtime. These are engineering and synthetic-research gates, not guarantees of real-world validity or absence of all defects.
- The release branch is frozen at the tested SHA. The subsequent closure commit changes only this report, requirement register and checkpoint on the feature branch. Main and the separately qualified v0.2.0rc1 candidate remain untouched; PR #1 and PR #2 are unmerged. No stable release or automatic merge is authorized.

**Outcome: A1–J5 completed (50/50); v0.3.0rc1 qualified for owner review.**
