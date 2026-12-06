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
