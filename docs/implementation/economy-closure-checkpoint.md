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
| A new firm entered a sector with idle plant and bought a whole factory, starving final-goods firms. | Entry needs 85% use of sector capacity; plant is built over about a year. |
| One bank bought every small bond issue and ran out of reserves. | Issues are shared pro rata; debt matures in 1-20 quarters. |
| Suppliers held no safety stock and sold out every quarter, so more investment meant fewer final goods. | Firms aim for 1.25 quarters of stock. |
| Households bought about three whole goods a quarter; rounding moved total consumption by 1% a quarter. | Goods are eight times smaller and cheaper, bought in baskets. |
| There were no shocks, so there was no business cycle to measure. | One seeded confidence shock scales household budgets and investment orders; firms read it in the same quarter. |
| No growth; whole-cent rounding froze prices. | Trend productivity 0.25% and target inflation 0.5% a quarter; the closed genesis uses a 100 times finer money unit. |
| The policy rate was fixed. | A Taylor rule (1.5 on inflation, 0.5 on the output gap) sets it. |
| **The opening plan assumed thriftier households than it gave them: the cap on spending propensities (100% of income) was applied in two different ways.** Households saved about 3 points of income too much, so demand sagged, and government debt and money grew for decades. | Plan and behaviour use the same formula. |
| Opening company loans were all brand new, so repayments were too small for years and then too large. | Opening loans have mixed ages. |
| Firms spent all their cash on wages, then could not pay for inputs or fees. | Payroll leaves cash for the whole batch. |
| A seller 9% dearer lost nothing and one 11% dearer lost everything. | Orders shift gradually with price (elasticity 3). |
| A firm judged its shelves by the size it had at genesis, so a shrinking firm kept raising prices. | It uses its own expected sales. |
| A failed firm's plant was mostly scrapped, or bought by firms that then could not meet payroll. | Same-industry survivors share it and spend at most a quarter of their cash on it. |
| Foreign buyers ran out of money after about 25 quarters. | They save when short as well as spend when flush. |
| A firm hit by a large claim lost its cash before payday and produced nothing that quarter, which made output twice as jumpy as in the data. | Claims fall due after the quarter's trade. |
| Firms shed every worker they could spare at once, so unemployment swung too much. | They let go of a quarter of the staff they could spare each quarter. |
| Households with the same wage all rounded their purchases at the same point, and money for a home that could not be bought was spent on goods. | Each household rounds at its own point; unspent home money is saved. |

No money is created to support the economy and no rule reads an outcome target. The gradual debt rule and the interest-rate rule
are declared policies. New opening stocks are declared: a Treasury deposit of one quarter of spending, the sourced company loans,
household-held public debt and one quarter of exports held by foreigners.

## Added in this round

- Foreign trade: imports of 19% of GDP including energy, exports that answer to price, and an audited external deposit.
- Shocks to the energy price, foreign demand and bank lending rates, each a function of the seed alone.
- Bankruptcies: uninsured losses, unpaid interest, orderly sale of assets, and entry of new companies.
- Housing investment, household-held government bonds, a gradual public-debt rule and a gradual Taylor rule.
- Household spending that answers to interest rates.
- Protected jobs, and accidents weighted by jobs instead of companies (about half a percent of jobs a year).
- Replays of 2008-2009 and 2011-2013.

## Results

400 households, 60 companies, 100 quarters, warmup 16, seeds 1531-1534. These seeds were not used to choose any rule or value.

| Quantity | Target | Model | Inside band |
|---|---|---|---|
| Unemployment | 0.065 | 0.045 to 0.050 | 4/4 |
| Inflation | 0.040 | 0.017 to 0.027 | 4/4 |
| Consumption share | 0.551 | 0.554 to 0.559 | 4/4 |
| Investment share | 0.222 | 0.225 to 0.228 | 4/4 |
| Government consumption share | 0.224 | 0.215 to 0.217 | 4/4 |
| Government balance | -0.032 | -0.029 to -0.025 | 4/4 |
| Government revenue | 0.468 | 0.376 to 0.381 | 4/4 |
| Government spending | 0.501 | 0.401 to 0.406 | 4/4 |
| Government debt / output | 0.873 | 0.830 to 0.891 | 4/4 |
| Government debt held by banks / output | 0.312 | 0.384 to 0.435 | 4/4 |
| Company debt / output | 0.661 | 0.577 to 0.606 | 4/4 |
| Broad money / output | 1.074 | 0.991 to 1.062 | 4/4 |
| Bank reserves / output | 0.318 | 0.336 to 0.354 | 4/4 |
| Bank capital / output | 0.230 | 0.202 to 0.220 | 4/4 |
| Household saving rate | 0.145 | 0.123 to 0.128 | 4/4 |
| Household wealth Gini | 0.730 | 0.779 to 0.790 | 4/4 |
| Company profit share | 0.395 | 0.277 to 0.291 | 4/4 |

All four runs have 18 of 18 measurable targets inside (20 are listed; labour share has no source and household debt is not
modelled). The highest quarterly unemployment was 7.5% to 10.0%. Bands are wide: inside does not mean close.

32 companies failed in the four runs, 0.53% a year. The accident rate is a calibration: insolvencies threaten roughly half a percent
of western European jobs a year, and each company here stands for an equal share of jobs.

In an earlier version, one run with 1,000 households (seed 1321, 60 quarters): 6.2% mean unemployment, 18/18 targets, 7 failures.

### Business cycle (same runs)

| Statistic | Data 2000-2019 | Data 2022-2026 | Model | Declared band |
|---|---|---|---|---|
| Consumption volatility / output volatility | 0.58 | 1.66 | 0.73 to 1.04 | 0.3 to 1.0 |
| Investment volatility / output volatility | 4.13 | 4.13 | 3.36 to 3.96 | 2.0 to 8.0 |
| Correlation of output and consumption growth | 0.71 | 0.68 | 0.01 to 0.32 | 0.3 to 1.0 |
| Correlation of output and investment growth | 0.39 | 0.02 | 0.04 to 0.45 | 0.1 to 1.0 |

The weak spot is how closely output and consumption move together from one quarter to the next: three of four runs are below the band.
On development seeds the link over four quarters is 0.52, against 0.83 in the data. One run is also just outside on consumption volatility and another on the
link between output and investment. With 60 companies a single failure is still visible in total output.

### The 2022 energy shock

Matched pairs; only the price of imported energy differs. Expected ranges were committed before the first run. Each column uses new
seeds. The last two columns add the aid governments paid (1.9% of GDP in 2022, 1.8% in 2023, 0.5% in 2024, from the ECB); the last one
is the current model.

| Effect | Expected | First run | Second | Third | Fourth | With aid | Latest |
|---|---|---|---|---|---|---|---|
| Energy bill, share of GDP (input check) | 0.015 to 0.027 | 0.0211 | 0.0203 | 0.0206 | 0.0206 | 0.0196 | 0.0190 |
| Trade balance, share of GDP | -0.03 to -0.01 | -0.0130 | -0.0060 (outside) | -0.0146 | -0.0125 | -0.0122 | -0.0118 |
| Real GDP, worst year | -0.02 to -0.003 | -0.0164 | -0.0224 (outside) | -0.0318 (outside) | -0.0290 (outside) | -0.0193 | -0.0170 |
| Consumer price level, peak | 0.02 to 0.065 | 0.0083 (outside) | 0.0238 | 0.0232 | 0.0232 | 0.0212 | 0.0202 |
| Real wages, 2022 | -0.06 to -0.01 | -0.0048 (outside) | -0.0111 | -0.0106 | -0.0106 | -0.0094 (outside) | -0.0119 |
| Unemployment rate, worst year | 0 to 0.015 | 0.0134 | 0.0170 (outside) | 0.0216 (outside) | 0.0202 (outside) | 0.0177 (outside) | 0.0150 |

All six are inside, prices and unemployment only just. This model has been corrected after earlier runs of this test, so it is no longer a
blind test. Without aid the same seeds lose 2.7% of output. Output still falls almost twice as much as the 0.9 points in ECB models.
All aid is paid to households here; about half of the real aid lowered prices instead.

### Interest rates (tested last)

Policy rate one point a year higher for four quarters, then back over four more; six new seeds per column.

| Effect | Expected | First run | Second | Third | Latest |
|---|---|---|---|---|---|
| Real GDP at the trough | -0.0161 to -0.0037 | -0.0159 | -0.0130 | -0.0112 | -0.0137 |
| Quarter of the trough | 2 to 8 | 6.0000 | 7.0000 | 6.0000 | 6.0000 |
| Yearly inflation, largest change | -0.006 to -0.001 | -0.0010 (outside) | -0.0009 (outside) | -0.0026 | -0.0025 |
| Investment response / consumption response | 1.5 to 20 | -26.2669 (outside) | 10.7675 | 26.5854 (outside) | 14.5556 |
| Unemployment rate, peak change | 0.001 to 0.01 | 0.0120 (outside) | 0.0103 (outside) | 0.0090 | 0.0065 |

After the first run the investment elasticity was cut from 0.5 to 0.3 and household spending was made to answer to rates. After the
second, costs reach prices faster (a third of the gap a quarter, in line with the 12.3% of prices that change each month, ECB WP 2669)
and slack moves prices three times as much, a value chosen on development seeds 221-222 to match the ECB's -0.3. So the inflation result
is a calibration that held on new seeds. Output and spending rise above the control
after about two years, which has not been explained.

### Two crises the model was not fitted to

Causes from outside are imposed; the response is the model's own. Expected ranges (half to one and a quarter times what happened, relative to a
1% trend) were committed before the first run. In that run the causes were trade, bank lending rates, energy and budgets. The measured fall in
the Economic Sentiment Indicator was added after it. The size of the model's mood shock had been set earlier, from ordinary years. The
index partly follows the recession itself, so part of the fall is given to the model, not explained by it.

| 2008-2009 | Expected | First, blind run | With measured confidence, new seeds |
|---|---|---|---|
| Household spending, worst year | -0.039 to -0.015 | -0.0058 (outside) | -0.0084 (outside) |
| Yearly inflation, largest fall | -0.0375 to -0.01 | -0.0093 (outside) | -0.0075 (outside) |
| Investment, worst year | -0.21 to -0.085 | -0.0149 (outside) | -0.0774 (outside) |
| Government balance, share of GDP | -0.054 to -0.021 | -0.0154 (outside) | -0.0246 |
| Real GDP, worst year | -0.08 to -0.032 | -0.0185 (outside) | -0.0385 |
| Unemployment rate, worst year | 0.013 to 0.033 | 0.0117 (outside) | 0.0218 |

| 2011-2013 | Expected | First, blind run | With measured confidence, new seeds |
|---|---|---|---|
| Household spending, worst year | -0.046 to -0.018 | -0.0252 | -0.0272 |
| Investment, worst year | -0.088 to -0.035 | -0.0302 (outside) | -0.0599 |
| Government balance, share of GDP | 0.005 to 0.04 | 0.0182 | 0.0145 |
| Real GDP, worst year | -0.038 to -0.015 | -0.0201 | -0.0319 |
| Unemployment rate, worst year | 0.01 to 0.026 | 0.0196 | 0.0280 (outside) |

In 2008 the recession is about 60% as deep as the real one. Without the fall in confidence, the export slump alone costs 2 to 3% of
output: the central bank cuts rates at once and cheaper loans raise company investment. Households cut back too little, because tax and benefits
protect their income and no one saves more out of fear. A rule for that was tried and dropped. Banks here do not ration credit.

### Policy replays (earlier version; seeds 1401-1402, shock at quarter 16, 44 quarters)

Difference in unemployment from the matched control, points.

| Arm | Quarters 5-12 | All later quarters |
|---|---|---|
| Spending +20% | -5.3 to -2.8 | -4.5 to -4.1 |
| Spending -20% | +6.1 to +6.6 | +5.7 to +5.7 |
| Income tax -5 points | -1.0 to -1.0 | -1.0 to -0.9 |

These sizes are not calibrated.

### Parts removed (earlier version; seed 1311, 80 quarters, one seed only)

| Variant | Mean unemployment | Highest | Failures | Targets inside |
|---|---|---|---|---|
| All rules | 5.4% | 7.8% | 6 | 18/18 |
| No accidents | 5.6% | 8.4% | 0 | 18/18 |
| No energy, credit or foreign-demand shocks | 5.6% | 7.8% | 6 | 18/18 |
| No foreign trade | 5.6% | 8.5% | 7 | 18/18 |

The one-rule-removed runs of the previous version are in `ablations_and_scale.json`. They were not repeated for this version.

## Limits

- Rule values are assumptions. Most were chosen by comparing development runs on seeds 201-224.
- The euro area's estimated interest-rate rule (ECB NAWM II) was tried and dropped: one development run stagnated for ten years. People
  and firms here look back, not ahead.
- With 30 companies instead of 60, clusters of failures pushed unemployment to 15-20% in some development runs.
- Banks absorb all unplanned government debt, so their holdings run above target.
- The energy path through 2022 has an assumed quarterly shape. No exchange rate and no household debt.
- This is not a forecasting tool.

## Speed

Ledger lookups now use indexes instead of rescanning every claim. All results are identical to the cent: 50 quarters of every metric
and payment, 25 older scenarios, the final exam, and the 2022 and interest-rate tests.

| Run (2 CPUs) | Time |
|---|---|
| 50 quarters, 60 companies, fully audited, before | 138 s |
| The same, now | 90 s |
| Two 100-quarter histories side by side, fully audited | 292 s |
| The same, quick mode | 159 s |
| `quick_check.py`: two 48-quarter histories, quick mode | 52 s |
| 2022 test, quick mode | 138 s |
| Interest-rate test, quick mode | 205 s |

- `Simulation(..., audit_every=25)` (`--quick` in the tools) runs the independent auditors every 25 quarters. Use it for trying ideas.
- `Simulation(..., history_audit_every=25)` replays the central-bank journal every 25 quarters; `verify_history()` replays the whole run.
- Evidence runs keep the auditors on every quarter. Both defaults are unchanged.
- `quick_check.py --closure '{...}'` compares an idea with the current rules on development seeds. It can reject an idea, not confirm one.

## Reproduce

```sh
python tools/qualification/closure_euro_area.py --seeds 1531 1532 1533 1534 --output results/long_runs.json
python tools/qualification/energy_2022_euro_area.py --seeds 1511 1512 1513 1514 --output results/energy.json
python tools/qualification/rate_shock_euro_area.py --seeds 1521 1522 1523 1524 1525 1526 --output results/rates.json
python tools/qualification/crises_euro_area.py --seeds 1501 1502 1503 1504 --output results/crises.json
python tools/qualification/policy_replays_euro_area.py --closure --seeds 1401 1402 --households 400 --firms 20 --steps 44 \
  --arms spending_up austerity tax_cut --output results/policy.json
```
