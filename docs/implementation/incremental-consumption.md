# Incremental consumption experiment (predeclared)
Use the abundant-resource broad-ownership adaptive-price treasury3 economy.
Keep the full original first-unit market pass before any discretionary purchases.
Only sectors in which a household bought its first unit are eligible for
extra purchases. This is a conservative removal of the ceiling; no extra
purchases preempt first units. Same draws and seller order, no new RNG.
Compute residual budget = min(remaining cash, max(0,
floor(a*(current net wages/transfers + prior-period dividends)
+ b*max(0, opening cash - prior dividends)) - first-pass spending)).
Allocate residual among first-served sectors using initial reference prices.
Unsatisfied affordable extra quantities feed the existing stock-unmet
forecast. No borrowing, new money or inventory fabrication. All unit sales
retain original cash and physical journal contracts. Prior dividend history
is persisted and validated in opt-in checkpoint format 18 (cash-only base
format 3). The legacy and budget v1 formats/behavior remain unchanged.
Run three arms: unit cap; incremental 90% income/10% wealth; incremental
100% income/100% wealth (all available residual cash, diagnostic upper
bound, not calibrated behavior). Three seeds 42/101/102, 240 periods, same
predeclared survival screen. Preserve negative results and compare to prior
abundant-cap controls. A pass would be a candidate, not a proof of stability.

## Executed results

[Experiment run 47702456616](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47702456616); [scoped regression 47702456456](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47702456456): 554 passed in 43.16s. Executable source `d1eb5ed06606ecd26e33cec105aa951fe2e8d089`. All nine simulations completed (2,160 periods), zero reported accounting residuals, matching final RNG within seed and exact prior abundant-cap replication at shared logged checkpoints, first/last means and ratios.

| Arm | Last 30 employment | Last 30 production | Output retention | Consumption retention | Passes |
|---|---:|---:|---:|---:|---:|
| unit_cap | 28.36% | 2759.9 | 76.89% | 77.45% | 0/3 |
| incremental_90_10 | 28.84% | 2806.8 | 52.85% | 52.96% | 0/3 |
| incremental_cash | 97.40% | 9463.7 | 108.26% | 108.43% | 3/3 |

The full-cash diagnostic passes the predeclared screen in all three seeds; 90/10 does not. This is the first surviving configuration in this experiment sequence, not a proof of long-run stability. It combines abundant resources, broad ownership, adaptive prices, treasury distribution, and near-unrestricted spending; full-cash is a diagnostic upper-bound preference, not empirical household behavior. Mean t240 household cash 7.40 million cents, firms 42.10 million cents; the treasury reserve rule permits high operating cash balances, not necessarily hoarding. At t240 extraction exceeds regeneration in the mean; physical capacity remains abundant over the tested horizon only. Next proposed work: freeze this reference, extend to 1000 periods and disjoint seeds, inspect time-series volatility, cash and price behavior, and test less extreme spending coefficients, then identify minimum viable resource endowments with physical accounting. Do not tune away failures. Full trajectories in CI artifacts subject to retention; logged checkpoints and summaries retained permanently in incremental-consumption-results.json. No merge to main.
