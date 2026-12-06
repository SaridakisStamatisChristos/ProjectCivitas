# Scoped treasury distribution experiment

This is an experimental cash-only fixed-firm policy, not a replacement default.
For each firm after operations, with cash C, initially contributed cash E,
observed period operating payments O (wages plus resource fees), reserve
duration k and payout fraction p, the dividend is
floor(p * max(0, C - max(E, ceil(k*O)))).
This distributes accumulated net realized cash earnings after losses and past
distributions, not contributed capital. The reserve is a one-period cost
proxy, not a rolling average; future wage funding is not guaranteed. The
existing exact integer transfer and ownership rules apply. No new money,
public subsidy, debt, capital injection or forced investment is introduced.
Version 1 deliberately rejects capital, credit, lifecycle, governance and
other unsupported firm cash-flow mechanisms. Accrual retained earnings,
debt obligations, and investment priority require subsequent ledger work.
The legacy dividend share is ignored in the opt-in rule; disabled serialization
is unchanged. No new checkpoint state is necessary under this restricted model.

Predeclared experiment: market.json, 10,000 people, 240 periods, seeds 42,
101 and 102; legacy 65%, fixed 100%, treasury one and three periods of costs.
Same seed-specific opening state and RNG digest checked; end RNG reported, not
assumed equal. Screening rule (not empirical): last 30 mean production,
consumption and employment at least 80% of first 30 means, plus last 30 mean
employment >=30% of labor force. All accounting residuals must remain zero.
Keep every result including failed screens; no tuning on this initial set.
Run: python -m research.run_treasury_survival --seed 42 --steps 240 --output results/treasury-42.json.
No merge or release without explicit approval.

## Executed result (negative survival outcome)

Exact executable source: `5ebf9aad8091fd92faf70928a5271d111a0cbf3d`. [Experiment run 47695976170](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47695976170). All 12 simulations completed (2,880 periods); zero reported accounting residuals, matching initial fingerprints and matching final RNG fingerprints within each seed. No arm passed the predeclared survival screen. Mean final-30 employment, output, and cash partition:

| Arm | Employment | Production | Firm cash (cents, t240) | Household cash (cents, t240) | Passes |
|---|---:|---:|---:|---:|---:|
| legacy65 | 2.75% | 265.6 | 46968339 | 2531661 | 0/3 |
| fixed100 | 6.27% | 653.0 | 4409969 | 45090031 | 0/3 |
| treasury1 | 7.35% | 712.8 | 11835830 | 37664170 | 0/3 |
| treasury3 | 7.43% | 720.5 | 11876899 | 37623101 | 0/3 |

Corporate cash accumulation was strongly reduced but production and employment still contracted. Posted price mean rose substantially in the high-payout arms; concentrated ownership and fixed wages/price feedback remain candidate mechanisms, not isolated causal conclusions. Keep the candidate opt-in; do not promote as a stable baseline. Next experiment: separately isolate ownership breadth and pricing with the existing mechanisms, then investigate wage dynamics if needed. Full period records are in CI artifacts (subject to retention); all logged checkpoints and summaries are preserved in treasury-survival-results.json. No empirical claims.
