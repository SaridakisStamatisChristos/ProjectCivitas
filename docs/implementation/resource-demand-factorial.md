# Resource and demand factorial (predeclared)
Use the prior broad-ownership adaptive-price treasury3 arm as control.
Cross resource endowments (original or 100x initial stock and carrying
capacity, same regeneration rate) with the original one-unit demand rule
or a cash-bounded budget demand rule. Abundance is an artificial
nonbinding physical counterfactual, not a proposed resource policy.
The upper bound checks that even zero regeneration cannot exhaust stock
over 240 periods in this fixed no-automation configuration.

Budget = min(available cash, floor(0.9*current net wages/transfers +
0.1*opening cash)). Prior dividends enter opening cash, not current wage
income; this is a behavioral proxy, not a fully specified income history.
Keep original sector activation probabilities and seller ordering; divide
the budget across activated sectors proportional to initial sector prices,
with integer rounding residual to last eligible sector. No redistribution
of unused sector budgets. Buy multiple units within each budget and stock.
Use per-unit original sale and physical events; preserve legacy accounting.
Residual stock-unmet units are estimated at cheapest quote; budget-unmet
remains unaffordable household-sector attempts, so avoid comparing those
as homogeneous quantities. Adaptive production forecast remains unchanged
and can respond to actual sales and stock-unmet units. No new RNG draws.
This is a joint consumption-rule treatment, not a pure isolated removal
of the quantity ceiling. Restricted to the cash-only treasury configuration.
No default behavior changes.

Three paired seeds 42/101/102, 10,000 people, 240 periods, same predeclared
survival threshold as earlier experiments. Preserve all outcomes, verify
baseline-cap replication, compare conditional effects and resource stocks.
Neither passing nor failing can establish universal necessity or sufficiency.

## Executed results

[Factorial run 47701440148](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47701440148); [scoped regression 47701439946](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47701439946): 551 passed in 54.07s. Executable source `da69be4a48ecd8a7fca29b1870da5c99f5b575e8`. All 12 simulations completed (2,880 periods); zero reported accounting residuals, matching final RNG within seed and exact prior broad-adaptive control replication at all shared checkpoints, first/last means and ratios. No arm passed the predeclared survival screen.

| Arm | Last 30 employment | Last 30 production | Output retention | Resource stock t240 | Passes |
|---|---:|---:|---:|---:|---:|
| baseline_cap | 0.00% | 0.0 | 0.00% | 0.0 | 0/3 |
| abundant_cap | 28.36% | 2759.9 | 76.89% | 59739913.7 | 0/3 |
| baseline_budget | 4.68% | 456.7 | 63.36% | 555891.0 | 0/3 |
| abundant_budget | 4.68% | 456.7 | 63.36% | 59931597.7 | 0/3 |

Resource abundance removes physical exhaustion from the unit-cap arm; employment remains below the 30% screen, with production retention 76.9%. The tested budget rule sharply contracts demand early; baseline and abundant budget arms have identical reported economic checkpoint values and first/last means within each seed. The joint demand treatment changes both the ceiling and the available spending budget, so this is not a refutation of multi-unit consumption itself. Current disposable wage income excludes prior dividends as an income flow, and dividing a 10% wealth allowance among activated sectors can create sub-price budgets. Fixed nominal wages and adaptive price feedback remain plausible causes of decline in the abundant-cap arm. Next proposed diagnostic: preserve the old affordable first-unit purchase and permit additional purchases within an explicitly bounded discretionary budget, comparing against abundant-cap control; separately study budget timing and price/wage feedback. No tuning to achieve a target and no empirical claims. Full trajectories in CI artifacts subject to retention; summaries and logged checkpoints permanently recorded in resource-demand-results.json.
