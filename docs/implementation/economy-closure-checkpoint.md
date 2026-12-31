# Economy closure checkpoint (2026-12-31)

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
| No growth; whole-cent rounding froze prices. | Trend productivity 0.25% and target inflation 0.5% a quarter; the closed genesis uses a 100 times finer money unit. |
| The policy rate was fixed. | A Taylor rule (1.5 on inflation, 0.5 on the output gap) sets it. |

No money is created to support the economy and no rule reads an outcome target. New opening stocks are declared: a Treasury
deposit of one quarter of spending, and the sourced company loans.

## Results

400 households, 100 quarters, warmup 16, seeds 601-604. These seeds were not used to choose any rule or value.

| Quantity | Target | Model | Inside band |
|---|---|---|---|
| Unemployment | 0.065 | 0.066 to 0.072 | 4/4 |
| Inflation | 0.040 | 0.028 to 0.078 | 4/4 |
| Consumption share | 0.551 | 0.552 to 0.560 | 4/4 |
| Investment share | 0.222 | 0.217 to 0.222 | 4/4 |
| Government consumption share | 0.224 | 0.224 to 0.227 | 4/4 |
| Government balance | -0.032 | -0.065 to -0.060 | 4/4 |
| Government debt / output | 0.873 | 1.026 to 1.141 | 4/4 |
| Company debt / output | 0.661 | 0.338 to 0.367 | 4/4 |
| Broad money / output | 1.074 | 1.411 to 1.476 | 4/4 |
| Bank reserves / output | 0.318 | 0.353 to 0.380 | 4/4 |
| Bank capital / output | 0.230 | 0.282 to 0.302 | 4/4 |
| Household saving rate | 0.145 | 0.071 to 0.076 | 4/4 |
| Household wealth Gini | 0.730 | 0.710 to 0.720 | 4/4 |

All four runs have 17 of 20 targets inside. Of the other three, labour share has no source, household debt is not modelled, and
the bank-held share of government debt cannot fit while banks are the only bondholders. Unemployment stayed between
4.2% and 9.5%. No firm failed. The bands are wide: government deficit is about twice the target, saving about half and
company debt about half, and all still count as inside.

A run with 1,000 households (seed 605, 60 quarters) gave 8.1% mean unemployment and 17 targets.

An earlier version of the rules had also passed on seeds 401-404 (16 of 20). It was changed because the spending-cut replay
collapsed (unemployment about 80% in three of four seeds); the final rules were then tested on the new seeds above.

### Policy replays (seeds 701-704, shock at quarter 16, 60 quarters)

Differences from the matched control, range over seeds. In the rate arms both runs use a fixed rate path, not the Taylor rule.

| Arm | Unemployment, quarters 5-8 (points) | Unemployment, quarters 17-44 (points) | Investment, first 8 quarters |
|---|---|---|---|
| Spending +20% | -6.5 to -6.0 | -2.6 to -1.1 | -11.0 to -10.0% |
| Spending -20% | +6.0 to +7.0 | +6.4 to +6.8 | +4.4 to +5.7% |
| Income tax -5 points | -1.9 to -1.5 | -2.1 to -1.3 | -4.4 to -2.7% |
| Policy rate +100 bps a quarter, 8 quarters | +4.2 to +4.5 | +0.4 to +0.7 | -24.9 to -24.6% |
| Policy rate +200 bps a quarter, 8 quarters | +10.1 to +10.3 | +5.0 to +5.3 | -47.8 to -47.8% |
| Policy rate to zero, 8 quarters | -3.5 to -2.6 | +1.0 to +1.5 | +17.1 to +17.7% |

Signs agree across seeds in every arm. Sizes are not calibrated: 100 bps a quarter is about 4 points a year, and the
response depends on an assumed investment elasticity.

### One rule removed (seed 201, 80 quarters)

One seed only, so small differences mean nothing.

| Removed | Quarters completed | Mean unemployment | Last 10 | Firm failures | Targets inside |
|---|---|---|---|---|---|
| (nothing removed) | 80 | 7.0% | 5.2% | 0 | 17 |
| disposable_income_budget | 80 | 7.6% | 7.5% | 0 | 16 |
| opening_investment_plan | 80 | 6.9% | 5.1% | 0 | 17 |
| unfilled_orders_signal | 80 | 9.7% | 12.0% | 0 | 15 |
| public_goods_priority | 80 | 7.4% | 5.5% | 0 | 17 |
| owner_wealth_share_bps | 80 | 5.7% | 5.7% | 0 | 15 |
| thrift_by_wealth | 80 | 6.9% | 2.3% | 0 | 16 |
| price_band_bps | 80 | 28.5% | 25.6% | 0 | 7 |
| low_stock_raises_price | 80 | 5.5% | 4.2% | 0 | 16 |
| fair_input_rationing | 80 | 6.4% | 5.2% | 0 | 15 |
| stock_adjustment_bps | 80 | 11.3% | 16.0% | 4 | 14 |
| capital_adjustment_bps | 80 | 22.6% | 22.8% | 0 | 10 |
| firm_entry | 80 | 7.0% | 5.2% | 0 | 17 |
| entry_utilisation_bps | 80 | 7.0% | 5.2% | 0 | 17 |
| monetary_rule | 80 | 8.6% | 7.5% | 0 | 17 |
| trend | 80 | 5.6% | 7.7% | 0 | 14 |
| wage_slack | 80 | 0.2% | 0.0% | 0 | 13 |
| payout | 80 | 12.0% | 9.6% | 0 | 11 |
| bank_payout | 80 | 9.2% | 6.4% | 0 | 15 |
| investment_finance | 80 | 46.2% | 64.7% | 10 | 6 |

## Limits

- Rule values are assumptions. `THRIFT_CORRECTION_BPS` (1300) and `min_equity_bps` were chosen by comparing runs on
  seeds 201 and 203; the equity and entry rules were designed after replays on seeds 501-504.
  A higher offset shrinks the early slump but also lowers saving.
- Business cycles are not realistic: consumption is more volatile than output, and investment is not procyclical, in every seed.
  There are no regular outside shocks, and output is set before the quarter's demand is known.
- Unemployment drifts up to about 9% in the first 40 quarters before returning.
- No firm fails in the baseline, unlike in any real economy.
- Closed economy, no housing or household debt. No validation against real out-of-sample data. This is not a forecasting tool.

## Reproduce

```sh
python tools/qualification/closure_euro_area.py --seeds 601 602 603 604 --output results/long_runs.json
python tools/qualification/closure_euro_area.py --ablations --steps 80 --seeds 201 --output results/ablations.json
python tools/qualification/policy_replays_euro_area.py --closure --seeds 701 702 703 704 --households 400 --steps 60 \
  --arms spending_up austerity tax_cut rate_up_100 rate_up_200 rate_cut_to_zero --output results/policy.json
```
