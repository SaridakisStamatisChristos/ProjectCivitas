# Economy closure checkpoint (2027-01-01)

Branch `feature/economy-closure`, from `feature/euro-area-calibration` (`a4696a5`). Opt-in: `scenario(closure=True)` or
`macro_closure_policy`. Off by default; the R-series genesis and all older scenarios are unchanged. Every rule and its reason is
in `src/civitas/macro_closure.py`; values are in `CLOSURE_RULES`. Evidence is in `economy-closure-evidence/`.

## Main errors found and repaired

| Error | Repair |
|---|---|
| Treasury ran out of cash beside unused bond proceeds, and households emptied shelves before government could buy. | Treasury restores a declared balance from its own issues; government keeps a proportional share. |
| Opening stocks and propensities contradicted the rules firms and households follow. | Solved from the plan, so the economy starts close to rest. |
| Money and reserves opened far above target because companies had no loans. | Sourced company debt exists at genesis as ordinary loans, spread by the assets it finances. |
| Bank profits were never paid out. | Banks pay owners out of capital above a target. |
| **Scarce inputs were served by a rotation that put the last firm of each sector at the back in 11 of 15 quarters.** It failed and pulled others down. | Scarce inputs are shared in proportion to orders. |
| All buyers chose the single cheapest seller. | Sales are shared among sellers within 10% of the lowest price. |
| Firms closed the whole gap to desired stock or plant at once. | They close 25% (stock) or 10% (plant) a quarter. |
| Low stock did not raise a price unless a buyer was turned away. | Low stock raises a quote as excess stock lowers it. |
| Indebted firms paid dividends until a mild recession bankrupted them. | No dividend may push equity below 25% of assets. |
| A new firm entered a sector with idle plant and bought a whole factory, starving final-goods firms. | Entry needs 90% use of sector capacity; plant is built over about a year. |
| One bank bought every small bond issue and ran out of reserves. | Issues are shared pro rata; debt matures in 1-20 quarters. |
| Suppliers held no safety stock and sold out every quarter, so more investment meant fewer final goods. | Firms aim for 1.25 quarters of stock. |
| Households bought about three whole goods a quarter; rounding moved total consumption by 1% a quarter. | Goods are eight times smaller and cheaper, bought in baskets. |
| There were no outside shocks, so there was no business cycle to measure. | One seeded confidence shock scales household budgets and investment orders; firms read it in the same quarter. |
| No growth; whole-cent rounding froze prices. | Trend productivity 0.25% and target inflation 0.5% a quarter; the closed genesis uses a 100 times finer money unit. |
| The policy rate was fixed. | A Taylor rule (1.5 on inflation, 0.5 on the output gap) sets it. |

No money is created to support the economy and no rule reads an outcome target. New opening stocks are declared: a Treasury
deposit of one quarter of spending, and the sourced company loans.

## Results

400 households, 100 quarters, warmup 16, seeds 801-804. These seeds were not used to choose any rule or value.

| Quantity | Target | Model | Inside band |
|---|---|---|---|
| Unemployment | 0.065 | 0.065 to 0.071 | 4/4 |
| Inflation | 0.040 | 0.018 to 0.023 | 4/4 |
| Consumption share | 0.551 | 0.552 to 0.555 | 4/4 |
| Investment share | 0.222 | 0.218 to 0.222 | 4/4 |
| Government consumption share | 0.224 | 0.224 to 0.228 | 4/4 |
| Government balance | -0.032 | -0.053 to -0.047 | 4/4 |
| Government debt / output | 0.873 | 0.887 to 1.016 | 4/4 |
| Company debt / output | 0.661 | 0.359 to 0.386 | 4/4 |
| Broad money / output | 1.074 | 1.436 to 1.495 | 4/4 |
| Bank reserves / output | 0.318 | 0.456 to 0.492 | 4/4 |
| Bank capital / output | 0.230 | 0.280 to 0.293 | 4/4 |
| Household saving rate | 0.145 | 0.057 to 0.061 | 4/4 |
| Household wealth Gini | 0.730 | 0.761 to 0.772 | 4/4 |

All four runs have 17 of 20 targets inside. Of the other three, labour share has no source, household debt is not modelled, and
the bank-held share of government debt cannot fit while banks are the only bondholders. Unemployment stayed between
3.5% and 9.5%. No firm failed. The bands are wide: government deficit is about one and a half times the target, household saving is under
half, money is a third above, and all still count as inside.

A run with 1,000 households (seed 805, 60 quarters) gave 7.4% mean unemployment and 17 targets.

### Business cycle (same runs)

| Statistic | Data 2000-2019 | Data 2022-2026 | Model | Declared band |
|---|---|---|---|---|
| Consumption volatility / output volatility | 0.58 | 1.66 | 0.68 to 0.80 | 0.3 to 1.0 |
| Investment volatility / output volatility | 4.13 | 4.13 | 3.33 to 3.90 | 2.0 to 8.0 |
| Correlation of output and consumption growth | 0.71 | 0.68 | 0.70 to 0.79 | 0.3 to 1.0 |
| Correlation of output and investment growth | 0.39 | 0.02 | 0.46 to 0.56 | 0.1 to 1.0 |

All five stylised facts hold in all four runs. The two shock sizes were set to match the quarterly variation of consumption
and investment growth in 2000-2019, so the volatility ratios are partly built in. The correlations were not targets, but one
common shock makes positive correlations likely.

Earlier rule versions also passed on their own fresh seeds (401-404 and 601-604). Each change was followed by a test on new seeds.

### Policy replays (seeds 901-904, shock at quarter 16, 48 quarters)

Differences from the matched control, range over seeds. In the rate arms both runs use a fixed rate path, not the Taylor rule.

| Arm | Unemployment, quarters 5-8 (points) | Unemployment, quarters 17-32 (points) | Investment, first 8 quarters |
|---|---|---|---|
| Spending +20% | -6.5 to -5.8 | -4.3 to -2.1 | -8.8 to -7.4% |
| Spending -20% | +6.4 to +7.1 | +8.2 to +8.9 | +4.5 to +6.4% |
| Income tax -5 points | -1.0 to -0.7 | -1.7 to -1.1 | -1.7 to -1.4% |
| Policy rate +100 bps a quarter, 8 quarters | +4.0 to +4.7 | -3.4 to -2.8 | -23.7 to -23.5% |
| Policy rate +200 bps a quarter, 8 quarters | +9.4 to +11.0 | +0.2 to +3.3 | -46.9 to -46.5% |
| Policy rate to zero, 8 quarters | -3.5 to -2.9 | +1.7 to +1.8 | +16.5 to +16.7% |

Signs agree across seeds in every arm. Sizes are not calibrated: 100 bps a quarter is about 4 points a year, and the
response depends on an assumed investment elasticity.

### One rule removed (seed 201, 60 quarters)

One seed only, so small differences mean nothing.

| Removed | Quarters completed | Mean unemployment | Last 10 | Firm failures | Targets inside |
|---|---|---|---|---|---|
| (nothing removed) | 60 | 7.2% | 6.6% | 0 | 17 |
| disposable_income_budget | 60 | 8.7% | 7.9% | 0 | 17 |
| opening_investment_plan | 60 | 6.8% | 6.1% | 0 | 17 |
| unfilled_orders_signal | 60 | 7.2% | 6.6% | 0 | 17 |
| public_goods_priority | 60 | 7.3% | 6.5% | 0 | 17 |
| owner_wealth_share_bps | 60 | 7.0% | 6.4% | 0 | 15 |
| thrift_by_wealth | 60 | 7.1% | 1.5% | 0 | 16 |
| price_band_bps | 60 | 24.2% | 17.6% | 0 | 8 |
| basket_units | 60 | 7.3% | 6.3% | 0 | 17 |
| low_stock_raises_price | 60 | 7.4% | 6.3% | 0 | 16 |
| fair_input_rationing | 60 | 7.2% | 6.6% | 0 | 17 |
| stock_adjustment_bps | 60 | 9.6% | 12.0% | 1 | 15 |
| capital_adjustment_bps | 60 | 11.2% | 13.6% | 0 | 13 |
| confidence | 60 | 7.0% | 6.5% | 0 | 17 |
| firm_entry | 60 | 7.2% | 6.6% | 0 | 17 |
| entry_utilisation_bps | 60 | 7.2% | 6.6% | 0 | 17 |
| monetary_rule | 60 | 7.4% | 4.5% | 0 | 16 |
| trend | 60 | 5.0% | 4.4% | 0 | 14 |
| wage_slack | 60 | 1.6% | 0.0% | 0 | 13 |
| payout | 60 | 10.0% | 4.0% | 0 | 14 |
| bank_payout | 60 | 9.4% | 7.7% | 0 | 14 |
| investment_finance | 60 | 36.4% | 83.1% | 0 | 7 |

## Limits

- Rule values are assumptions. `THRIFT_CORRECTION_BPS` (900) and `min_equity_bps` were chosen by comparing runs on
  seeds 201 and 203; the equity and entry rules were designed after replays on seeds 501-504.
  A higher offset shrinks the early slump but also lowers saving.
- The cycle comes from a single confidence shock. There are no supply, energy, credit or foreign shocks.
- With the shocks, unemployment moves between about 4% and 10%.
- No firm fails in the baseline, unlike in any real economy.
- Closed economy, no housing or household debt. No validation against real out-of-sample data. This is not a forecasting tool.

## Speed

`Simulation(..., history_audit_every=25)` replays the central-bank journal every 25 quarters instead of twice a quarter, and
`verify_history()` replays the whole run at the end. Results are identical; a 60-quarter run took 57 instead of 134 seconds.
The default is unchanged. The qualification tools use it.

## Reproduce

```sh
python tools/qualification/closure_euro_area.py --seeds 801 802 803 804 --output results/long_runs.json
python tools/qualification/closure_euro_area.py --ablations --steps 60 --seeds 201 --output results/ablations.json
python tools/qualification/policy_replays_euro_area.py --closure --seeds 901 902 903 904 --households 400 --steps 48 \
  --arms spending_up austerity tax_cut rate_up_100 rate_up_200 rate_cut_to_zero --output results/policy.json
```
