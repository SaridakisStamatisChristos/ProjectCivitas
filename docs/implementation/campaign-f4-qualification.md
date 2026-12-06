# F4 qualification — documentation, examples and packaging

Exact source: `4c1a1f1a981df1a4372d7a3d6f28011f14498402`.
- [Scoped CI 47633626062](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47633626062): **410 passed in 33.48s**, legacy parity, CLI, real plots, wheel/sdist build and separate clean environment installs all successful.
- [Qualification artifact 15980504440](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47633626062/artifacts/15980504440): distributions, exact Git source archive, example results, SVG/PNG, dependency inventory.
- Installed example (Python 3.11) audited four periods exactly with transaction trace and two resumed periods, exported real CSV and SVG. Source-only installation CLI succeeded.
- All 22 relative links/assets in new README checked against exact repository tree; zero missing. Historical README preserved verbatim as README.history.md; chart built from 576 archived period rows (12 seeds x 24 periods x two topologies) rather than synthetic plotting placeholders. MIT retained, direct-dependency notices included, no vendoring.
- Local attempt at actual Chromium interaction with installed wheel reached browser but loopback navigation was blocked by container administrator policy (ERR_BLOCKED_BY_ADMINISTRATOR). Not a successful DOM test. F3 native HTTP/recovery remains qualified; actual DOM check is included in F5 gate. No workaround to container policy attempted.
- F4 closed. F5 must verify release matrix at exact RC SHA and explicitly record unresolved failures. No main merge or stable release.
