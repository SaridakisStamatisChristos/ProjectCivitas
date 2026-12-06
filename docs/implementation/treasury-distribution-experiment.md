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
