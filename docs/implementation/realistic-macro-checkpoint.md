# Realistic euro-area macro — R0–R6 checkpoint (2026-12-24)

Branch `feature/euro-area-calibration` (draft PR #4 into `feature/integrated-macroeconomy`). No merge to main, no tag, no release.
Handoff: [realistic-macro-handoff.md](realistic-macro-handoff.md). Evidence JSON: `realistic-macro-evidence/`. Reality-gap reports: `reality-gap-euro-area-v1/`.

## What changed in the model

- **R2 behaviour** (`src/civitas/macro_behaviour.py`, opt-in `macro_behaviour_policy`): households spend from current income and liquid wealth with heterogeneous propensities (named RNG substream, no checkpoint state); several units per household through the ordinary purchase loop, nearest-unit rounding (at most half a unit over budget, never over cash). The business-cycle and nominal audits accept repeated (household, sector) records only when this rule is on. Disabled: byte-identical legacy serialisation and state hashes.
- **R1 genesis** (`src/civitas/euro_area_genesis.py`): solves genesis flows so planned expenditure shares and employment equal the sourced euro-area figures; lognormal opening wealth with the sourced 0.73 Gini; opening finished stock and opening demand expectations so the economy starts mid-flow; banks hold the sourced MFI share of sovereign debt (31.2% of GDP); quarterly deficit auctions at the sourced 3.2% deficit; indirect tax through the engine's audited per-unit fee; one period = one quarter, rates compounded. Every other number is listed in `ASSUMPTIONS` (fixed) or `FREE_PARAMETERS` (calibrated, bounded) with its reason.
- **R0 speed** (all exact; identical state hashes checked at 12, 48 and 120 steps and at 1k/500-household scale): immutable journal records shared on state copy; cached reserve registry, credit headroom, sector books, positions, reservation wages; incremental reference index; shared read-only records for history audits. Fiscal-control run: 48 steps 75 s → 5 s. 10k households / 102 firms (fiscal template): 71–338 s → ~5 s per step. Full suite 145 s → ~48 s on 2 cores.

## Status by subcampaign

| ID | Status | Evidence / gap |
|---|---|---|
| R0.1–R0.2 | Done | asdict fast path, reality-gap runner |
| R0.3 | Partial | history audits still re-walk the journal each step (now from shared cached records); per-step time grows slowly instead of being flat |
| R0.4 | Done | exact caches above |
| R0.5 | Not run at target | genesis economy at 10k households / 102 firms: 25–47 s per quarter (≈90k payment events per quarter); 200 quarters would take hours |
| R1.1 | Partial | sourced cross-section aggregates only; no time-series fixtures |
| R1.2 | Done | quarter mapping, compounded rates, policy-rate row comparable |
| R1.3 | Partial | genesis builder; balance sheets checked by the engine's own audits, no separate balance-sheet-matrix oracle; non-MFI holders of debt not represented |
| R1.4 | Done | capacity sized to target employment with calibrated headroom; opening stocks |
| R1.5 | Pending CI | 12 new tests incl. exact checkpoint restart; full suite green locally |
| R2.1 | Done | consumption rule |
| R2.2 | Not done | input-aware hiring not implemented; investment uses the existing M6 accelerator |
| R2.3 | Reused | existing M4 wage rule, unemployment gain calibrated |
| R2.4 | Reused | existing market-rate rule and scheduled corridor; Taylor-type feedback mode exists but is not used |
| R2.5 | Partial | wage taxes, social contributions, benefits, indirect per-unit tax; no fiscal rule, no corporate or property tax, no pensions |
| R3.1–R3.2 | Not done | closed economy; shares are of domestic absorption |
| R4.1–R4.2 | Done / partial | sourced targets with provenance; labour share and household wealth/income still unsourced |
| R4.3 | Not done | no global sensitivity (Sobol/Morris) |
| R4.4 | Done (synthetic holdout) | Latin-hypercube search on train seeds, held-out seeds; no real out-of-sample data |
| R4.5 | Done | frozen parameter set in `calibration_v2.json` |
| R5.1–R5.3 | Done at reduced scale | 600 households, 72 quarters, 3 seeds, two ablations |
| R6.1–R6.2 | Done | matched fiscal and monetary arms, pre-shock equality checked |
| R6.3 / energy | Not run | crisis replay at calibrated leverage not run (firms carry no debt); energy shock needs R3 |

## Starting point vs now (same report, seed 7)

| Scenario | Targets inside band |
|---|---|
| fiscal_control_two_bank (M7 test economy) | 1 of 18 |
| integrated_funded_economy_v1 | 0 of 18 |
| euro_area_genesis_calibrated | 7 of 18 |

### R4 calibration

Calibration version 2: 17 candidates, train seeds [101, 102], holdout seeds [201, 202, 203], 400 households, 28 quarters, warmup 8.

Best train loss 60.9; same parameters on holdout seeds 68.3; default parameters on holdout seeds 485.2.

| Free parameter | Default | Bounds | Calibrated |
|---|---|---|---|
| benefit_replacement | 0.4 | 0.1–0.7 | 0.673 |
| capacity_headroom | 1.25 | 1.0–1.6 | 1.334 |
| dividend_share | 0.5 | 0.1–0.95 | 0.914 |
| indirect_tax_cents_per_unit | 22 | 0–60 | 36 |
| mpc_income_mid_bps | 8400 | 6500–9800 | 8405 |
| mpc_wealth_mid_bps | 225 | 25–800 | 784 |
| wage_unemployment_gain_bps | 1000 | 0–3000 | 1711 |

| Quantity (holdout median) | Model |
|---|---|
| annual_consumer_inflation | -0.005 |
| bank_reserves_to_annual_output | 1.447 |
| broad_money_to_annual_output | 1.939 |
| consumption_share_of_absorption | 0.723 |
| government_balance_share | -0.094 |
| government_consumption_share_of_absorption | 0.215 |
| government_debt_held_by_mfis_to_annual_output | 0.765 |
| government_debt_to_annual_output | 0.765 |
| government_expenditure_share | 0.469 |
| government_revenue_share | 0.373 |
| household_debt_to_income | — |
| household_gross_saving_rate | 0.053 |
| household_wealth_gini | 0.572 |
| investment_share_of_absorption | 0.062 |
| labour_share | — |
| nfc_debt_to_annual_output | 0.000 |
| policy_rate_deposit_facility | 0.027 |
| unemployment_rate | 0.264 |

Targets inside their band on holdout seeds: [7, 7, 7] of 18.

### R5 stylized facts

600 households, 6 firms per sector, 72 quarters, warmup 16.

| Run | consumption_less_volatile_than_output | employment_procyclical | investment_more_volatile_than_output | investment_procyclical | unemployment_countercyclical_okun | firm-size skew | exits | Gini start→end | mean unemployment |
|---|---|---|---|---|---|---|---|---|---|
| 401:calibrated | violated (1.94) | violated (-0.32) | holds (6.74) | holds (0.21) | violated (0.32) | -0.09 | 0 | 0.53→0.67 | 0.257 |
| 401:no_consumption_rule | holds (0.10) | holds (1.00) | holds (5.05) | violated (-0.13) | holds (-1.00) | 2.72 | 0 | 0.52→0.72 | 0.851 |
| 401:no_new_credit | violated (3.88) | violated (-0.20) | holds (5.81) | holds (0.05) | violated (0.20) | -0.06 | 0 | 0.53→0.67 | 0.262 |
| 402:calibrated | violated (2.70) | holds (0.23) | holds (8.24) | holds (0.20) | holds (-0.23) | -0.07 | 0 | 0.50→0.63 | 0.256 |
| 402:no_consumption_rule | holds (0.07) | holds (1.00) | holds (4.11) | violated (-0.00) | holds (-1.00) | 2.59 | 0 | 0.48→0.70 | 0.844 |
| 402:no_new_credit | violated (2.35) | holds (0.26) | holds (3.15) | holds (0.06) | holds (-0.26) | -0.03 | 0 | 0.50→0.64 | 0.269 |
| 403:calibrated | violated (3.24) | holds (0.07) | holds (4.20) | holds (0.01) | holds (-0.07) | -0.07 | 0 | 0.52→0.64 | 0.259 |
| 403:no_consumption_rule | holds (0.09) | holds (1.00) | holds (5.81) | holds (0.11) | holds (-1.00) | 2.57 | 0 | 0.49→0.69 | 0.843 |
| 403:no_new_credit | violated (3.91) | holds (0.01) | holds (7.84) | violated (-0.27) | holds (-0.01) | -0.07 | 0 | 0.52→0.66 | 0.261 |

### R6 policy replays

Shock at quarter 16, seeds [301, 302, 303], 600 households, 36 quarters. Paired differences versus the matched control (min / median / max across seeds).

| Arm | Output after shock | Mean unemployment after | Cumulative balance after | Final debt | Final bank loans |
|---|---|---|---|---|---|
| fiscal:austerity | -208640 / 318570 / 675520 | 0.0175 / 0.0334 / 0.0502 | -28777 / 44731 / 194566 | 0 / 0 / 0 | 0 / 0 / 0 |
| fiscal:spending_up | -1014190 / -162380 / 371290 | -0.0549 / -0.0357 / -0.0008 | -82517 / -67298 / 75 | 0 / 0 / 0 | 0 / 0 / 0 |
| fiscal:tax_cut | -407400 / -242210 / 325720 | -0.0046 / 0.0156 / 0.0166 | -98542 / -82517 / -75 | 0 / 0 / 0 | 0 / 0 / 0 |
| fiscal:unemployment_support | -655280 / -120520 / 270270 | 0.0000 / 0.0152 / 0.0247 | -117475 / -82517 / -105 | 0 / 0 / 0 | 0 / 0 / 0 |
| monetary:three_hikes | 0 / 0 / 0 | 0.0000 / 0.0000 / 0.0000 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |

Not run: energy_shock (needs R3 imported energy and rest-of-world sector (not implemented))


## Findings

- Unemployment settles around 25% (target 6.5%). The economy is demand-constrained: investment is about 6% of spending (target 22%) because firms start with idle capacity and ample cash, never borrow (NFC debt 0 vs 66% of GDP), and households have no housing investment.
- Fiscal policy now moves the economy, unlike M7.5: higher spending lowers unemployment in every seed, austerity raises it in every seed. Output responses change sign across seeds.
- Monetary hikes reach loan quotes (89 → 107 bps per quarter) but change nothing real, because no firm borrows. Transmission needs R2.2 investment finance and realistic corporate leverage.
- Consumption is more volatile than output in every calibrated seed, the opposite of the stylized fact; consumption smoothing is too weak.
- Ablation: with the R2 consumption rule off, all five business-cycle facts hold in one seed and four of five in the other two (investment procyclicality fails), but at about 85% unemployment, so those passes are close to trivial. Switching credit off changes little because credit is unused.
- Revenue reaches 37% of output only with the indirect tax; the engine has no VAT, corporate, property or pension mechanisms, and deficits run near 7–9% of output.

## Next actions

1. R2.2: input- and finance-aware investment so firms borrow to expand (needed for NFC debt, investment share and monetary transmission).
2. Consumption smoothing (buffer-stock target) to fix consumption volatility.
3. R1.1 time-series fixtures (Eurostat/ECB) for a real holdout, then R4.3 sensitivity.
4. R3 open economy; then the energy-shock replay.
5. R0.3 incremental audits and event batching before 10k-household long runs.
