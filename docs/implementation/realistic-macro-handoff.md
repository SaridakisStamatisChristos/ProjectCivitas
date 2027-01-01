# CIVITAS — Realistic Euro-Area Macroeconomy
## Master Implementation Handoff v1.0 | R0–R6 | 30 subcampaigns

**Date:** 2026-12-24
**Repository:** https://github.com/SaridakisStamatisChristos/ProjectCivitas
**Development branch:** `feature/euro-area-calibration`, from `feature/integrated-macroeconomy` at `d304ec3`
**Status (2026-12-24):** first end-to-end pass done; see [realistic-macro-checkpoint.md](realistic-macro-checkpoint.md) for per-subcampaign status, evidence and gaps.
**Authority:** Owner request (2026-12-24): make the integrated macro behave like a real society's macroeconomy, calibrated to the euro area, covering real starting balance sheets, real behaviour rules, validation against observed patterns, and larger scale.

---

## 1. Mission

M1–M7 built correct institutions: double-entry money, banks, a central bank, prices and wages, portfolios, crises, budgets, taxes and sovereign debt. Accounting holds in every audited period. But the economy those institutions sit in is a toy. Measured against the euro area today (section 3), almost every proportion is wrong by an order of magnitude or more.

R-series makes CIVITAS a **euro-area-like** economy: its starting books come from real sector accounts, its agents follow behaviour rules from the macro literature, its outputs are compared with observed aggregates and business-cycle regularities, and it runs at a scale where averages mean something.

**Non-negotiable, carried over from the M-series mandate:**

- Conservation and correct accounting are mandatory; equilibrium is not. Recession, unemployment, inflation, insolvency and collapse remain valid outcomes.
- Realism comes from **real initial conditions and real behaviour rules**, never from injecting money, forcing a variable or rescuing an agent.
- A target is a **diagnostic**, not a gate. A run outside a band is a finding. Bands are predeclared in `src/civitas/euro_area_targets_v1.json` and are never widened to obtain a pass.
- Calibration fits only **declared free parameters** on **training data**, and reports holdout performance and failed fits. No tuning toward a narrative.
- No data is invented. A missing figure is `null` with a reason (see `labour_share`).
- Heterogeneity is the default: saving rates, consumption propensities, markups, expectations and productivity are distributions, not one value per economy.
- Legacy and M-series modes stay byte-identical when R features are off.

## 2. Why the current economy cannot show realistic macro

Observed on `d304ec3`, seed 7, the scenario used for M7.5 fiscal experiments:

- 240 people and 6 firms with 5 capital units each: capacity supports about 60 jobs, so unemployment sits at 75–85%.
- Each household starts with 4,000 cents while earning about 10 cents per period: wealth is about 400 periods of income. Spending is therefore driven by wealth, not income, and income-side policy cannot reach demand.
- Production is limited by physical stock first (`unmet_stock_demand_units` ≈ 400, `unmet_budget_demand_units` = 0 over 12 periods). A tax rise gives an output path identical to the control; austerity and unemployment support give identical paths.
- Firms hire before checking input availability, so workers are paid to produce nothing.
- Ore depletes around period 17–23, after which output is zero.

These are initial-condition and behaviour problems, not accounting problems. R1 and R2 address them directly.

## 3. Starting measurement (R4.1 harness, this branch)

`tools/qualification/reality_gap.py --steps 40 --warmup 8`, one model period mapped to one quarter. Full output in `docs/implementation/reality-gap-euro-area-v1/`.

| Quantity | Euro area | Two-bank fiscal scenario | Funded economy v1 |
|---|---|---|---|
| Consumption / absorption | 0.551 | 1.005 | not reported |
| Government consumption / absorption | 0.224 | 0.016 | not reported |
| Investment / absorption | 0.222 | 0.042 | not reported |
| Unemployment rate | 0.065 | 0.850 | 0.730 |
| Government revenue / output | 0.468 | 0.070 | not modelled |
| Government debt / annual output | 0.873 | 0.146 | not modelled |
| NFC debt / annual output | 0.661 | 0.000 | 0.000 |
| Household gross saving rate | 0.145 | −1.896 | 0.697 |
| Household wealth Gini | 0.73 | 0.24 | 0.07 |
| Broad money / annual output | 1.074 | 35.1 | 196.2 |
| Bank reserves / annual output | 0.318 | 36.8 | 11.0 |

Stylized facts (percentage volatility, first-difference correlations): investment more volatile than output holds in both runs; consumption less volatile than output is violated in both; Okun's law holds in one and is violated in the other. Zero of seventeen targets fall inside their band in either run. This table is the baseline every later R campaign is measured against.

## 4. Campaign plan

Execute in order. Each subcampaign follows the M-series definition of done: inspect, specify invariants and oracles, implement minimal real code in the actual engine, test (unit, property, adversarial, integration), legacy parity, replay and migration, scoped CI, committed evidence and checkpoint.

### R0 — Speed and scale

| ID | Implementation | Acceptance evidence |
|---|---|---|
| R0.1 | Remove the `asdict` deepcopy from `MonetaryLedger.position()`. **Done on this branch.** | Field-for-field equality with `dataclasses.asdict` on 200 random instruments; identical final state hash on a 12-step integrated run; 12-step run 7.1s → 4.2s; full suite 145s → 93s on 2 cores. |
| R0.2 | Reality-gap runner and package data. **Done on this branch.** | 13 tests; report regenerates deterministically. |
| R0.3 | Make per-period audits incremental: verify each period's new journal slice and carry a verified running digest, instead of re-walking the full history every step. Keep a full-history audit as an explicit, separately callable mode used at checkpoint load and in CI. | Per-step time flat across 200 steps; full-history audit still passes; tampering with an old event is still detected at load. |
| R0.4 | Profile at 10k households / 100 firms; vectorise hot settlement loops or move them to a compiled path only where profiling shows it, with exact integer semantics. | Published reference hardware, seed, workload and timings; identical state hashes before and after. |
| R0.5 | Scale qualification: 10k households, 100+ firms, 2 banks, 200 quarters, under a declared time budget. | Measured runtime and memory; no accounting discrepancy; replay exact. |

### R1 — Real starting books (euro-area genesis)

| ID | Implementation | Acceptance evidence |
|---|---|---|
| R1.1 | Offline data fixtures from ECB Data Portal and Eurostat: sector balance sheets (QSA), national accounts (nama_10_gdp, including compensation of employees), MFI balance sheet, distributional wealth accounts by quintile, firm-size distribution. Each with licence, series key, retrieval date, units and missing-value policy. | Fixtures checked in with hashes; no value without a series key; loader rejects unsourced values. |
| R1.2 | Scale mapping: declared euros-per-cent and people-per-agent factors; one period = one quarter; per-period rates derived from annual rates by declared compounding. Fixes the `not_comparable` policy-rate row. | Round-trip tests; documented rounding; policy rate comparable in the gap report. |
| R1.3 | Euro-area genesis: households drawn to match the wealth quintiles (deposits, housing as a non-financial asset if R2 adds housing, debt), firms to match the size distribution and NFC debt/GDP, banks to match the loans/deposits/reserves structure, government debt ≈ 87% of annual GDP with the observed MFI share, central bank reserves and currency. Stock-flow consistent: every claim has a counterparty and the balance-sheet matrix sums to zero by row and column. | Independent balance-sheet matrix oracle; the R4 gap report shows the **initial** stocks inside their bands before any period runs. |
| R1.4 | Labour market at genesis: participation and employment such that initial unemployment is near the observed rate, with capital and input capacity consistent with that employment. | Initial capacity ≥ initial employment requirement; no paid idle workers at period 0. |
| R1.5 | Qualify: euro-area genesis runs through the existing engine with all M1–M7 audits; legacy and prior scenarios unchanged. | Full scoped CI; parity; migration. |

### R2 — Real behaviour rules

All opt-in and versioned, heterogeneous by default, with prior-information-only decisions.

| ID | Implementation | Acceptance evidence |
|---|---|---|
| R2.1 | Households: consumption from expected disposable income and wealth (heterogeneous propensities, buffer-stock saving, liquidity constraint, borrowing for housing/durables if modelled). | Hand-worked budgets; propensities drawn from declared distributions; saving rate is an outcome, not a parameter. |
| R2.2 | Firms: production and hiring planned against expected demand **and** available inputs and capacity (fixes paid idle labour); markup pricing over unit cost with demand pressure; investment from expected capacity utilisation and cost of credit (accelerator plus financial constraint). | No hiring beyond feasible production; investment responds to utilisation and rates in matched fixtures; no forced sign. |
| R2.3 | Labour: wage bargaining with unemployment and inflation expectations (wage Phillips curve as a rule, not a target), separations and job search, heterogeneous skills. | Wage dynamics emerge; unemployment can persist. |
| R2.4 | Banks: lending decisions on borrower leverage, collateral, capital ratio and funding cost; lending rates from policy rate plus risk and margin. Central bank: euro-area corridor (deposit facility, MRO, marginal lending) and an optional Taylor-type rule on HICP and unemployment gap with lags and bounds. | Corridor matches December 2026 settings when mapped; rule uses only prior observations. |
| R2.5 | Government: euro-area-like tax structure (income, consumption, social contributions, corporate), automatic stabilisers, and a fiscal rule option (deficit and debt reference values as a reaction rule, never a forced outcome). | Revenue and expenditure composition reported; stabilisers move with the cycle. |

### R3 — Open-economy minimum

| ID | Implementation | Acceptance evidence |
|---|---|---|
| R3.1 | Rest-of-world sector with exports and imports as funded flows against an external account, so expenditure shares can be compared to GDP rather than absorption. Depends on or shares code with M11.1–M11.2. | External balance closes; net exports share reported. |
| R3.2 | Imported energy as a physical input with an exogenous price path (enables a 2026-style energy-shock scenario). | Energy shock raises costs through actual inputs, not a price override. |

### R4 — Measurement and calibration

| ID | Implementation | Acceptance evidence |
|---|---|---|
| R4.1 | Reality-gap report against sourced targets. **Done on this branch** (`src/civitas/reality_gap.py`, `src/civitas/euro_area_targets_v1.json`). | Provenance validation, undefined/not-modelled/not-comparable statuses, hand-worked tests. |
| R4.2 | Add the missing sourced targets (labour share, household wealth/income, firm-size tail, credit growth) and time-series moments (volatility ratios, autocorrelations, cross-correlations) from R1.1 fixtures. | Every target sourced or explicitly null. |
| R4.3 | Declared free-parameter set with ranges; global sensitivity (Sobol or Morris) on the gap metrics. | Sensitivity indices; non-identified parameters recorded. |
| R4.4 | Method of simulated moments on a training period; holdout comparison on a later period; multiple seeds with uncertainty. | Fit and holdout gaps both published; failed fits kept. |
| R4.5 | Calibration freeze: one versioned euro-area parameter set with its fit evidence. | Frozen set reproduces its reported moments exactly. |

### R5 — Stylized-facts validation

| ID | Implementation | Acceptance evidence |
|---|---|---|
| R5.1 | Business-cycle battery on 10k-scale, 200-quarter runs after warmup, many seeds: volatility ordering, procyclicality, Okun, Phillips, credit procyclicality, recession frequency and depth. | Distribution of each fact across seeds; violations reported. |
| R5.2 | Micro facts: firm-size and firm-growth distributions, wealth and income distribution persistence, bankruptcy frequency. | Distributions compared with R1.1 fixtures. |
| R5.3 | Adversarial: does the battery fail when a known mechanism is removed (for example, no credit)? Guards against facts that hold by construction. | Ablation table. |

### R6 — Policy replays (diagnostic)

| ID | Implementation | Acceptance evidence |
|---|---|---|
| R6.1 | Repeat the M7.5 fiscal experiments on the calibrated economy. | Tax, austerity and support arms now differ, or the report explains why they still do not. |
| R6.2 | Rate-hike cycle analogue (2022–2023 style) and the 2026 energy shock with three 25 bp hikes. | Responses reported with uncertainty; direction is a finding, not a requirement. |
| R6.3 | Crisis replay with M6 mechanisms at calibrated leverage. | Defaults and deposit losses can now occur; reported either way. |

## 5. Relation to the M-series

- M7.3–M7.5 stay PARTIAL until their scoped CI is read; the 18 fiscal cases were rerun on `d304ec3` on 2026-12-21 and match the committed summary exactly.
- R0–R2 come before M8: resource scarcity results are uninterpretable in an economy that is already 85% unemployed and wealth-driven.
- R3 overlaps M11.1–M11.2; implement once and record both gate IDs.
- R4–R5 bring forward and sharpen M12.1–M12.2.

## 6. Immediate next action

R0.3: make the per-period history audits incremental (`central_bank_period.audit_history`, `deposit_bridge.audit`, `interbank_clearing.audit`), keeping a full-history audit for checkpoint load and CI. Then R1.1 data fixtures. No merge to main, no tag, no release without owner approval.
