# Optional behavioral rule contracts

The historical price, hiring and savings rules remain unchanged by default.
Existing price variants: inventory adjustment and affordability guard.
Existing hiring variants: adaptive prior sales/stock unmet demand, stationary
anticipated sector demand, and equal-weight blend. Existing savings rules:
income fraction, cash liquidity floor and essential emergency access.

A new discretionary_cash_reserve_cents (default zero) protects cash for essential
consumption: nonessential purchasing budget = max(0, cash - reserve). Essential
purchasing budget remains cash plus accessible emergency savings. The mechanism
does not transfer assets, modify prices directly, guarantee demand or change
random draws. The affordability guard uses the corresponding effective cash
budget. A positive reserve requires a valid essential sector. Discretionary
blocked attempts are counted only when an otherwise affordable observed quote
is no longer affordable. The existing budget-unmet category includes them.

The exploratory factorial is 2 price × 2 hiring × 2 reserve levels, four seeds,
1000 agents, 48 periods; independently specified held-out regime uses 2000
agents, seeds 101/102, same horizon. Common random numbers are checked, not
assumed. This can reveal adverse output effects; no welfare objective or
empirical prescription is built into the experiment. Zero reserve is tested as
an exact negative control.
