# Treasury distribution: price and ownership factorial

Follow-up to the completed negative treasury-only experiment. Keep treasury3
(three observed cost periods, 100% eligible surplus payout), all other
market.json settings, 10,000 people, seeds 42/101/102 and 240 periods fixed.

Cross the existing price adjustment (2% versus zero) with per-firm ownership
(8% versus all households). Broad ownership is an intentionally extreme
mechanism-isolation control, not a normative recommendation. The market
generator normally consumes RNG when drawing owners, before skills and
participation. Therefore clone the exact narrow opening state and replace
only ownership arrays for the broad arm, preserving the initial market RNG.
Assert common nonownership fingerprint, intended owner counts, fixed quotes,
and matched end RNG. Narrow adaptive must replicate the earlier treasury3
results. Same survival screen as experiment 1; retain all outcomes.
Measure budget- versus stock-unmet demand, wealth and income inequality,
cash partition, employment, output, consumption and prices. No engine
equations or default scenarios are changed. This experiment distinguishes
conditional price/ownership effects, not empirical causation. If a candidate
passes, qualify on disjoint seeds and long horizons before calling it stable.

Run: python -m research.run_treasury_factorial --seed 42 --steps 240 --output results/factorial-42.json.

## Executed results

[Factorial run 47698943537](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47698943537); [scoped regression 47698943513](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47698943513): 548 passed in 49.90s. Executable source `3bb91a2701232c9b44262adb570e7fe6fdd61b39`. All 12 runs and 2,880 periods completed, zero accounting residuals, matching within-seed final RNG and nonownership opening fingerprints. Prior treasury3 control exactly replicated at every shared logged checkpoint and first/last means and ratios, all three seeds. No arm passed the predeclared survival screen.

| Arm | Last 30 employment | Last 30 production | Output retention | Resource stock t240 | Passes |
|---|---:|---:|---:|---:|---:|
| narrow_adaptive | 7.43% | 720.5 | 22.86% | 509675.7 | 0/3 |
| narrow_fixed | 16.33% | 1588.3 | 49.58% | 343972.7 | 0/3 |
| broad_adaptive | 0.00% | 0.0 | 0.00% | 0.0 | 0/3 |
| broad_fixed | 19.06% | 1853.7 | 53.43% | 138917.7 | 0/3 |

Broad adaptive ownership maintained employment near 33% at t120 but exhausted resources by t180 in all three seeds, with zero production and consumption thereafter at reported checkpoints. Fixed pricing mitigated contraction conditional on ownership. Broad fixed ownership performed best in late output, but only retained about 53% of initial output and resource stock continued declining. Wealth and budget constraints remain. These are conditional within-model findings, not policy prescriptions. Next: isolate resource sufficiency with explicit nonbinding-resource counterfactual and preserve original finite-resource cases, then test sustainable regeneration separately. Full period records in CI artifacts subject to retention; logged checkpoints and summaries preserved in treasury-factorial-results.json. No engine modifications or merge to main.
