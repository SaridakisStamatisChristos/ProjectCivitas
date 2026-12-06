# Campaign E — Scientific robustness qualification

**Scope:** E1–E5, synthetic computational economy only. No empirical validation,
policy recommendation or unrestricted numerical correctness claim. This is
not the v0.2 release gate. Exact latest executable source: `1cbb78dfcfaa004fe287239868a31400d39bafee`.
The closure commit adds evidence/documentation only.

| Gate | Exact evidence |
|---|---|
| E1 | `96f7df6acbeb82faa9018438458157c7604b27ac`; [replication 47623791685](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47623791685), [regression 47623791736](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47623791736), 377 passed |
| E2 | `0b28661fae8fca361fd47e80dbb5c3acf73600d6`; [behavior research 47624030523](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47624030523), [regression 47624030487](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47624030487), 384 passed |
| E3 | `068a9c39ddec8e18a88fffe9fa67dcd08db3aeed`; [resumable suite 47624376476](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47624376476); `21f582b5cb1714b31c6eccc2e46cd38cc016ad37` [regression 47624493942](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47624493942), 389 passed |
| E4 | `9a6ed4f4db70f3bca08873c2d25e673dd5a048fe`; [scale 47626073065](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47626073065); [regression 47626073038](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47626073038), 391 passed |
| E5 | `1cbb78dfcfaa004fe287239868a31400d39bafee`; [calibration 47626554863](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47626554863); [regression 47626554847](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47626554847), **398 passed** in 43.91 s |

All final scoped regression jobs passed original legacy trajectory/checkpoint
parity and CLI run/resume. Exact-source E4 evidence predates the additive
calibration module; no engine or scale runner changed after it. Full native
Windows/Ubuntu release matrix deferred to F5.

## E1 and E2: replication and mechanism falsification

E1 reproduced 20 historical simulations / 1,248 periods with 41,184 exact
archived metric cells and 20 RNG matches; independently audited 96 archived
runs / 5,760 periods. In archived control means, output fell from 1,324.75 at
period 24 to 661.375 at 48, while firm cash share rose from 0.34118 to
0.73335 and household cash share fell from 0.21065 to 0.05994. Two historical
source/schema compatibility repairs were needed; historical evidence retained.
See campaign-e1-summary.json and artifact 15977065856.

E2 ran 48 matched exploratory/held-out factorial simulations / 2,304 periods,
all accounting residuals zero, with matched initial states and RNG. The
discretionary reserve effect varied by mechanism: e.g. held-out
affordability-guard/adaptive +2.5 final production units versus
affordability-guard/stationary -24.5. No cherry-picked positive conclusion;
small-sample Monte Carlo approximations do not establish significance or
external effect. See campaign-e2-summary.json, artifacts 15977006720,
15977185741.

## E3: deterministic experiment shards

A 24-cell grid / 576 periods per suite was executed uninterrupted and by
resuming from five completed cells. Every complete shard and summary was
exactly equal. Summary digest `fee41d470f413aa6ccd53695fc1dd3066278464ee15ad7f8bbbbe51a72ea264b`, experiment ID
`d961a5ab7f53fa67bc4f90b78940cceed6cd5cdb6bb2715e5c2b1abbfae7cb4b`. [Raw qualification artifact 15976753378](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47624376476/artifacts/15976753378).
The original provenance mismatch (47624343210) was repaired; the subsequent
regression failed a corruption-test fixture because a shallow copy also
mutated its supposedly pristine original. A deep copy repaired the fixture
without changing the experiment engine; exact diff from 068a9c3 to 21f582b
is tests/test_experiments.py only. Subsequent 389-test run and final 398-test
run passed. Source changes intentionally invalidate executable resume of old
manifests; historical inspection remains available.

## E4: long horizon and scale

All 19 planned cells executed, **1,614 periods** plus **808 restart suffix
periods**, zero failed/deferred cells, zero reported accounting discrepancies.
Each midpoint was restored with the actual checkpoint loader and every suffix
metric and final persisted checkpoint member compared. Each cell ran in an
isolated subprocess with 300 s timeout, peak RSS measured by the operating
system. CPU AMD EPYC 7763; Linux x86_64; Python 3.11.18;
NumPy 2.4.6. Timings are observed, not performance promises.
The first simulation time includes writing midpoint checkpoint; peak RSS also
includes initialization, persistence and restart. Raw periods, configurations,
per-cell digests and logs are in [artifact 15976974010](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47626073065/artifacts/15976974010).
Machine-readable logged results and digests retained in campaign-e4-summary.json.

| Case | Population | Periods | Wall s | Peak MiB | First → last output | Resource zero observed |
|---|---:|---:|---:|---:|---:|---|
| normalized-1000-24 | 1,000 | 24 | 0.217 | 48.9 | 490 → 130 | no |
| normalized-1000-72 | 1,000 | 72 | 0.465 | 49.9 | 490 → 9 | no |
| normalized-1000-240 | 1,000 | 240 | 1.351 | 53.9 | 490 → 37 | no |
| normalized-10000-24 | 10,000 | 24 | 2.816 | 51.9 | 4900 → 2104 | no |
| normalized-10000-72 | 10,000 | 72 | 7.271 | 52.5 | 4900 → 797 | no |
| normalized-10000-240 | 10,000 | 240 | 21.549 | 55.7 | 4900 → 403 | no |
| population_only-1000-24 | 1,000 | 24 | 0.217 | 48.9 | 490 → 130 | no |
| population_only-1000-72 | 1,000 | 72 | 0.466 | 49.9 | 490 → 9 | no |
| population_only-1000-240 | 1,000 | 240 | 1.348 | 53.8 | 490 → 37 | no |
| population_only-10000-24 | 10,000 | 24 | 1.259 | 50.9 | 3944 → 0 | yes |
| population_only-10000-72 | 10,000 | 72 | 2.948 | 51.7 | 3944 → 0 | yes |
| population_only-10000-240 | 10,000 | 240 | 8.922 | 54.9 | 3944 → 0 | yes |
| normalized-100000-3 | 100,000 | 3 | 18.687 | 88.4 | 49000 → 47617 | no |
| population_only-100000-3 | 100,000 | 3 | 1.766 | 75.6 | 5062 → 4644 | no |
| zero_population | 0 | 24 | 0.040 | 47.4 | 0 → 0 | no |
| zero_resource | 1,000 | 72 | 0.439 | 49.8 | 0 → 0 | yes |
| zero_money | 1,000 | 24 | 0.108 | 48.8 | 0 → 0 | no |
| max_rates | 1,000 | 72 | 0.388 | 49.6 | 0 → 0 | no |
| integrated_network | 1,000 | 72 | 0.957 | 53.8 | 60 → 64 | no |

Normalized scaling preserves initial firm density and monetary, resource and
capital stocks per person exactly; ownership realization may round and
trajectories need not scale. Population-only scaling intentionally changes
these ratios. The 10k unnormalized world reached zero primary resource and
zero production; the normalized counterpart contracted substantially
(4900 → 403 at 240 periods) but retained production. Zero population, zero
resource, zero cash and simultaneous maximum-rate cases also ran and
restarted exactly. Zero production in the maximum-rate case is a modeled
outcome, not a software error. The integrated traced three-stage production
network ran 72 periods and restarted exactly. 100k is only a short profile,
not a long-horizon guarantee; no claim that every optional mechanism has
been qualified at 100k or that every valid parameter combination is safe.

Reproduce from repository root:
```sh
python -m pip install -e .
python -m tools.qualification.scale_matrix --output results/scale --timeout 300
```

## E5: calibration and held-out verification

Nine grid candidates, three training and three disjoint holdout seeds, nine
training and six holdout observations. The same-model synthetic generator
used automation_base=0.25 and labor_participation=0.8; these were recovered
with training and held-out loss 0.0, no failed candidates. Dataset bytes
SHA-256 `1eb2bacf6bc81fe4692a95506e6b2912a024de992822ba8eea770eb6c8447a57`, plan digest `400f5602f8eb3afce9865f5a3dd5d8331264f1ad37221351b5152274c0dd4ee7`.
Local external CSV input requires source, declared license, mapping, units,
time basis, exact checksum and separate train/holdout observations. User
license assertions are not independently certified. Near-tie diagnostics,
undefined/missing target rejection, holdout noninterference, known objective
arithmetic and mixed-unit aggregate rejection are tested. Initial 397-test
run and calibration passed; adversarial review then identified the ambiguous
mixed-unit aggregate boundary and added a rejection guard. Both dependent
workflows reran successfully on the final 398-test source. No external
dataset or empirical inference is supplied.
[Artifact 15978300824](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47626554863/artifacts/15978300824)
includes generator, data, metadata, report and summary; generated data labeled
CC0-1.0. [Final regression artifact 15977947443](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47626554847/artifacts/15977947443).
Reproduce: `python -m research.run_calibration --output results/calibration`.

## Closure

E1–E5 gates closed within the model and execution scope above. Next F1 typed
SDK/CLI, F2 scientific visualization, F3 interactive local workstation, F4
packaging/docs, F5 release qualification. No merge/tag or stable release.
No full release matrix was executed during E. Native Windows release
qualification remains due at F5. Existing main and development branches are
unchanged. External empirical calibration remains a scientific research
question, not a release claim.
