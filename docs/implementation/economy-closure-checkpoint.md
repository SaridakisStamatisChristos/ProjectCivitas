# Economy closure checkpoint (2026-12-31)

Branch `feature/economy-closure`, from `feature/euro-area-calibration` (`a4696a5`). Opt-in: `scenario(closure=True)` or
`macro_closure_policy`. Off by default; the R-series genesis and all older scenarios are unchanged. Rules and reasons are in
`src/civitas/macro_closure.py`. Evidence is in `economy-closure-evidence/`.

## What was wrong

The collapse of the euro-area genesis came mostly from rule and set-up errors.

| Error | Repair |
|---|---|
| Bond proceeds sat unused at the central bank while the Treasury ran out of cash; households also emptied the shelves before government could buy. Purchases were zero in 88–89 of 100 quarters. | The Treasury restores a declared balance each quarter from its own issue proceeds, and sells bonds only when that account runs low. Government keeps a proportional share of scarce goods. |
| Opening stocks, markups, transfers, depreciation, propensities and firm cash did not match the rules firms and households follow. | All are solved from the plan, so the economy starts at rest. |
| Firms corrected their whole stock gap in one quarter. | They correct 25% per quarter. |
| Household shortages were credited to the cheapest seller alone; input and government shortages were invisible. | The whole producing sector sees unmet orders. |
| Consumption budgets used gross pay and never saw dividends. | They use net pay plus the previous quarter's dividends. |
| Public employees counted as unemployed in the wage rule, and any unemployment pushed wages down. | Public jobs count, and pressure is measured from a normal rate. |
| Profits accumulated as idle firm deposits. | Firms pay out part of the cash above a liquidity target. |
| Firms borrowed only on a cash shortfall, and the loan rate did not affect investment. | Part of investment is debt-financed, and desired capital falls with the user cost of capital. |

Nothing is added after genesis, and no rule targets an outcome. The one new opening stock is a Treasury deposit of one quarter
of planned spending (`opening_treasury_cents`), which is a declared initial condition.

## Results

400 households, seeds 201–204, 100 quarters, warmup 16. Range over seeds; seeds inside the band in brackets.

| Quantity | Target | Original | Closed |
|---|---|---|---|
| Unemployment | 0.065 | 0.600 to 0.649 (0/4) | 0.060 to 0.071 (4/4) |
| Unemployment, last 10 quarters | – | 0.943 to 0.947 | 0.052 to 0.059 |
| Consumption share | 0.551 | 0.635 to 0.640 (4/4) | 0.560 to 0.564 (4/4) |
| Investment share | 0.222 | 0.132 to 0.137 (0/4) | 0.222 to 0.223 (4/4) |
| Government consumption share | 0.224 | 0.224 to 0.233 (4/4) | 0.215 to 0.217 (4/4) |
| Government balance | -0.032 | -0.153 to -0.133 (0/4) | -0.049 to -0.038 (4/4) |
| Company debt / output | 0.661 | 0.000 to 0.016 (0/4) | 0.422 to 0.439 (4/4) |
| Inflation | 0.04 | undefined | -0.011 to 0.045 (3/4) |
| Household saving rate | 0.145 | 0.044 to 0.062 (3/4) | 0.035 to 0.047 (0/4) |
| Household wealth Gini | 0.73 | 0.658 to 0.689 (4/4) | 0.560 to 0.573 (0/4) |
| Government debt / output | 0.873 | 4.592 to 5.222 (0/4) | 1.164 to 1.379 (2/4) |
| Broad money / output | 1.074 | 7.960 to 9.058 (0/4) | 2.311 to 2.548 (0/4) |
| Bank reserves / output | 0.318 | 8.622 to 9.805 (0/4) | 2.560 to 2.609 (0/4) |
| Bank capital / output | 0.23 | 5.243 to 5.931 (0/4) | 1.819 to 1.858 (0/4) |

Targets inside their band: 11–12 of 20, against 7–8. One run with 1,000 households (seed 205, 60 quarters) gave 9.4%
unemployment and 12 targets.

### One rule removed (seeds 201, 202; 60 quarters)

| Removed | Unemployment | Targets inside |
|---|---|---|
| gradual stock correction | 46%, 44% | 9, 8 |
| unmet-order signal | 14%, 13% | 10, 10 |
| payout | 11%, 13% | 9, 8 |
| investment finance | 11%, 10% | 12, 12 |
| government share of scarce goods | 8%, 9% | 11, 11 |
| opening investment plan | 7%, 8% | 11, 13 |
| wage slack | 6%, 6% (wages fall to the legal floor) | 13, 12 |
| net-income budget | 5%, 5% (households save nothing) | 14, 14 |

The last two score better on this scale without the rule. They are kept because the rule without them is wrong, not because of fit.
The consistent start and Treasury finance are part of the genesis, so this table does not isolate them.

### Policy replays (seeds 301–303, shock at quarter 16, 40 quarters)

| Arm | Mean unemployment after | Output after |
|---|---|---|
| Spending +20% | -5.9 to -5.6 points | up in every seed |
| Spending -20% | +5.1 to +6.9 points | down in every seed |
| Tax cut | -0.9 to +0.8 points | no consistent sign |
| Three rate rises (0.25 points a year each) | -0.2 to +0.5 points | no consistent sign |

## Limits

- `CLOSURE_RULES` values are round-number assumptions, not sourced or calibrated. The 50% debt share was chosen to move company
  debt towards its target.
- Money, reserves and bank capital stay far above target. A large part is the genesis balance sheet.
- Consumption is still more volatile than output in every seed.
- Monetary transmission is not demonstrated: the channel exists, but small rises have no reliable effect.
- Firms start without debt, so company debt builds up over the run.
- Closed economy, no housing or household debt. No validation against real out-of-sample data.
- Seeds are few and the economies small; ranges are descriptive.

## Next

1. Genesis balance sheets: size reserves, bank capital and money to target, and give firms an opening loan stock.
2. Larger rate shocks, then a sourced interest elasticity of investment.
3. Household saving and consumption smoothing.
4. Recalibrate over 100 quarters with the closure on.

## Reproduce

```sh
python tools/qualification/closure_euro_area.py --original --output results/long_runs.json
python tools/qualification/closure_euro_area.py --ablations --steps 60 --seeds 201 202 --output results/ablations.json
python tools/qualification/policy_replays_euro_area.py --closure --households 400 --steps 40 \
  --arms three_hikes spending_up austerity tax_cut --output results/policy.json
```
