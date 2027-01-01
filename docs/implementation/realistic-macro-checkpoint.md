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


---

# Second pass — missing pieces (2026-12-24, afternoon)

All remaining subcampaigns were built together, then one calibration and one validation pass were run. Evidence: `realistic-macro-evidence/v3/`.

## Built in this pass

- **R2.2 investment finance.** Root causes of "firms never borrow" were calibration, not missing code: banks held 10,000 cents of capital in total, so the 20% capital rule capped all lending near 50,000 cents, and every firm had capital sized for the largest sector, so firms never needed to replace or expand it. Now: banks are capitalised from the sourced MFI capital ratio (€3,788bn, 0.23× annual GDP; owner households' opening wealth is topped up so the subscription converts deposits into equity); 1050 bps capital and 100 bps reserve ratios; lending limits and 40-quarter loans scaled to the economy; per-sector opening capital with the replacement target equal to opening capacity; depreciation is a declared free parameter because the engine's integer capital-output ratio makes capital cheap relative to output.
- **Input-aware hiring** implemented and tested; **off** in the calibrated genesis because a matched run raised unemployment from 0.40 to 0.53 and produced a two-quarter supply-chain cycle (negative result kept).
- **Consumption smoothing:** households spend from a permanent-income memory (checkpointed, fingerprinted, validated on load; exact restart tested).
- **Social transfers** (share of wage-tax revenue to the 30% lowest-wage households) as a free parameter.
- **Engine/audit fix:** the independent investment oracle counted interest paid *after* the investment phase; with indebted firms that rejected valid runs. The engine now records where the investment phase starts and the oracle counts only earlier interest.
- **R1.1 data:** Eurostat GDP, household consumption and GFCF (2000Q1–2026Q3, 107 quarters each) frozen as a fixture; train window 2000–2019, post-pandemic holdout 2022–2026, pandemic excluded; model-vs-data moments with predeclared bands. NFC profit share (39.5%, Eurostat) and bank capital targets added. The unemployment series request returned no data.
- **R4.3 sensitivity:** Morris elementary-effects screening.
- **R6:** domestic energy-cost shock (dated regime switch, cost-push only) and a bank run (M6 mechanism).
- **R0.5 scale:** resumable scale-run tool (crash-and-resume verified byte-identical on a small economy).

## Not built, and why

- **R3 open economy:** needs a new institutional sector carried through about ten independently audited modules (deposit bridge, money aggregates, sector books, physical stock identity, transfer registry, fiscal statements). The ledger already reserves an `external` entity kind. Not attempted rather than shipped half-wired; the energy replay is domestic.
- **Fiscal rule:** deficit financing is a fixed quarterly auction schedule; a reaction rule needs auctions generated from prior observations and an audit that replays them.
- **R0.3 incremental audits / journal compaction:** still open, and now the binding scale limit (below).

## Results

### R4 calibration

Calibration version 3: 25 candidates, train seeds [101, 102], holdout seeds [201, 202, 203], 400 households, 28 quarters, warmup 8.

Best train loss 116.2; same parameters on holdout seeds 238.2; default parameters on holdout seeds 222.1.

| Free parameter | Default | Bounds | Calibrated |
|---|---|---|---|
| benefit_replacement | 0.4 | 0.1–0.7 | 0.322 |
| capacity_headroom | 1.25 | 1.0–1.6 | 1.585 |
| capital_depreciation_per_quarter | 0.05 | 0.01–0.12 | 0.054 |
| dividend_share | 0.5 | 0.1–0.95 | 0.621 |
| income_smoothing_bps | 3000 | 1000–10000 | 1151 |
| indirect_tax_cents_per_unit | 22 | 0–60 | 25 |
| mpc_income_mid_bps | 8400 | 6500–9800 | 9176 |
| mpc_wealth_mid_bps | 225 | 25–800 | 766 |
| social_transfer_share | 0.2 | 0.0–0.5 | 0.457 |
| wage_unemployment_gain_bps | 1000 | 0–3000 | 2238 |

| Quantity (holdout median) | Model |
|---|---|
| annual_consumer_inflation | -0.139 |
| bank_capital_to_annual_output | 0.741 |
| bank_reserves_to_annual_output | 1.785 |
| broad_money_to_annual_output | 2.476 |
| consumption_share_of_absorption | 0.652 |
| government_balance_share | -0.093 |
| government_consumption_share_of_absorption | 0.137 |
| government_debt_held_by_mfis_to_annual_output | 0.741 |
| government_debt_to_annual_output | 0.741 |
| government_expenditure_share | 0.360 |
| government_revenue_share | 0.264 |
| household_debt_to_income | — |
| household_gross_saving_rate | -0.083 |
| household_wealth_gini | 0.726 |
| investment_share_of_absorption | 0.209 |
| labour_share | — |
| nfc_debt_to_annual_output | 0.726 |
| nfc_profit_share | 0.641 |
| policy_rate_deposit_facility | 0.027 |
| unemployment_rate | 0.332 |

Targets inside their band on holdout seeds: [6, 7, 7] of 20.

### R5 stylized facts

600 households, 6 firms per sector, 72 quarters, warmup 16.

| Run | consumption_less_volatile_than_output | employment_procyclical | investment_more_volatile_than_output | investment_procyclical | unemployment_countercyclical_okun | firm-size skew | exits | Gini start→end | mean unemployment |
|---|---|---|---|---|---|---|---|---|---|
| 401:calibrated | violated (1.66) | holds (0.82) | holds (2.68) | holds (0.22) | holds (-0.82) | 1.08 | 12 | 0.61→0.73 | 0.706 |
| 401:no_consumption_rule | holds (0.78) | holds (0.76) | holds (3.79) | violated (-0.04) | holds (-0.76) | 1.42 | 12 | 0.48→0.68 | 0.831 |
| 401:no_new_credit | violated (1.86) | holds (0.65) | holds (5.28) | holds (0.05) | holds (-0.65) | 1.77 | 0 | 0.60→0.80 | 0.710 |
| 402:calibrated | violated (1.20) | holds (0.69) | holds (3.13) | holds (0.15) | holds (-0.69) | 0.80 | 14 | 0.59→0.74 | 0.719 |
| 402:no_consumption_rule | holds (0.64) | holds (0.86) | holds (4.50) | violated (-0.27) | holds (-0.86) | 1.42 | 10 | 0.46→0.65 | 0.826 |
| 402:no_new_credit | holds (0.02) | holds (1.00) | holds (5.23) | violated (-0.17) | holds (-1.00) | 1.81 | 0 | 0.58→0.80 | 0.705 |

Model versus euro-area data moments (quarterly log growth; data 2000–2019 train, 2022–2026 holdout):

| Run | consumption_rel_vol | corr_y_c | corr_y_i | investment_rel_vol |
|---|---|---|---|---|
| data train | 0.58 | 0.71 | 0.39 | 4.13 |
| data holdout | 1.66 | 0.68 | 0.02 | 4.13 |
| 401:calibrated | — (undefined) | — (undefined) | — (undefined) | — (undefined) |
| 401:no_consumption_rule | — (undefined) | — (undefined) | — (undefined) | — (undefined) |
| 401:no_new_credit | 3.14 (outside) | 0.29 (outside) | 0.01 (outside) | 4.64 (inside) |
| 402:calibrated | — (undefined) | — (undefined) | — (undefined) | — (undefined) |
| 402:no_consumption_rule | — (undefined) | — (undefined) | — (undefined) | — (undefined) |
| 402:no_new_credit | 0.02 (outside) | -0.17 (outside) | -0.18 (outside) | 5.74 (inside) |

### R6 policy replays

Shock at quarter 16, seeds [301, 302, 303], 600 households, 36 quarters. Paired differences versus the matched control (min / median / max across seeds).

| Arm | Output after shock | Mean unemployment after | Cumulative balance after | Final debt | Final bank loans |
|---|---|---|---|---|---|
| fiscal:austerity | -158990 / 196450 / 331430 | 0.0064 / 0.0361 / 0.0444 | 0 / 161173 / 284880 | 0 / 0 / 0 | 15868 / 21996 / 493967 |
| fiscal:bank_run | -898340 / -154130 / 398430 | -0.0023 / 0.0076 / 0.0254 | -44031 / -42 / 0 | 0 / 0 / 0 | -166283 / 5122 / 18592 |
| fiscal:energy_cost_shock | -1435850 / -1146930 / -625130 | 0.0059 / 0.0190 / 0.0217 | -42 / 0 / 733233 | 0 / 0 / 0 | -1393757 / -374085 / -357489 |
| fiscal:spending_up | -228240 / 0 / 127800 | -0.0241 / 0.0000 / 0.0080 | -43983 / 0 / 85 | 0 / 0 / 0 | 0 / 42789 / 320722 |
| fiscal:tax_cut | -443820 / -247000 / 249240 | -0.0017 / 0.0067 / 0.0139 | -44007 / -42 / 0 | 0 / 0 / 0 | 21898 / 314459 / 463565 |
| fiscal:unemployment_support | -349900 / -71540 / 458940 | -0.0011 / 0.0049 / 0.0226 | -44153 / -42 / 0 | 0 / 0 / 0 | -237685 / -5617 / 13484 |
| monetary:three_hikes | 0 / 0 / 0 | 0.0000 / 0.0000 / 0.0000 | 0 / 0 / 0 | 0 / 0 / 0 | -105 / 0 / 0 |

Not run: imported_energy_shock (needs a rest-of-world sector (not implemented); a domestic energy-cost arm is run instead)

### R4.3 sensitivity

Morris screening: 4 trajectories, 400 households, 28 quarters; 0 failed runs. mu* = mean absolute elementary effect over the full parameter range.

| Parameter | loss mu* | loss sigma | unemployment mu* | investment share mu* |
|---|---|---|---|---|
| capital_depreciation_per_quarter | 701.89 | 204.55 | 0.47 | 0.31 |
| capacity_headroom | 308.66 | 324.65 | 0.22 | 0.20 |
| indirect_tax_cents_per_unit | 304.42 | 302.86 | 0.18 | 0.03 |
| wage_unemployment_gain_bps | 297.35 | 230.37 | 0.12 | 0.11 |
| mpc_wealth_mid_bps | 239.15 | 307.35 | 0.07 | 0.10 |
| dividend_share | 162.35 | 121.45 | 0.09 | 0.05 |
| mpc_income_mid_bps | 122.09 | 159.31 | 0.04 | 0.09 |
| income_smoothing_bps | 88.89 | 102.16 | 0.05 | 0.02 |
| benefit_replacement | 80.58 | 71.27 | 0.05 | 0.04 |
| social_transfer_share | 52.14 | 53.90 | 0.03 | 0.02 |


Scale (R0.5): 10,000 households and 102 firms ran 17 quarters at 17–46 s per quarter, then the operating system killed it for lack of memory (8 GB); a checkpoint at quarter 4 already exceeded the engine's 512 MiB checkpoint safety bound because it stores the full journal. Over the 13 quarters after warmup: 9 of 20 targets inside band, unemployment 24%, investment share 36%, NFC debt 0.68× output (`v3/scale_10k_partial_report.md`).

## Findings

- Investment and corporate debt are now in euro-area territory on holdout seeds (investment 19–22% of absorption vs 22%; NFC debt 0.67–0.95× vs 0.66×), and firms go bankrupt (12–14 exits per 72-quarter run).
- The v3 calibration overfits: its holdout loss (238) is worse than the default parameters' (222), one holdout seed runs away to 60% unemployment, and over 72 quarters the calibrated economy collapses (mean unemployment about 70%). The search evaluated 28 quarters only, so it rewarded parameters that hold briefly. Deflation of 10–14% a year accompanies the collapse.
- Monetary transmission is still absent although firms borrow: three hikes reach loan quotes but leave lending essentially unchanged, because the investment rule has no cost-of-capital term, only a maximum-rate cut-off.
- The energy-cost shock lowers output and raises unemployment in every seed; austerity raises unemployment in every seed.
- The bank run moves deposits between banks but has little real effect, because reserves are far above the euro-area level (1.8× vs 0.32× annual output).
- Depreciation dominates the fit (Morris mu* 702), then capacity headroom, the indirect tax and the wage response to unemployment.

## Next actions

1. Calibrate on long horizons (72+ quarters) and include stability (no collapse) only as a reported outcome, never as a forced constraint.
2. Interest-sensitive investment (user cost of capital) so monetary policy can act.
3. Reserve calibration: match reserves/GDP by sizing opening reserves and the bank bond share.
4. R0.3 journal compaction and incremental audits, then 10k-household long runs.
5. R3 open economy as its own campaign.
