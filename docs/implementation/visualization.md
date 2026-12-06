# F2 scientific visualization

Install with `python -m pip install '.[plot]'`. All figures use actual recorded observations. No network, external service, or display server is needed.

```sh
civitas plot --run results/a --metric production_units --output production.png --data production.csv
civitas plot --run results/a results/b --metric disposable_income_gini --output inequality.svg
civitas plot --suite results/suite --metric unemployment_rate --output unemployment.png --data unemployment.json
```

Supported metric families include production/consumption, unemployment and participation, mean posted and transaction-weighted quotes, household inequality, cash shares, resource and capital stocks, monetary stocks/flows, book balance totals (cost-basis mode), lifecycle counts, and supply-chain components. Use e.g. `production_by_sector:food`, `intermediate_inputs_used:steel`, or `environment_stocks:water` with actual scenario-defined keys. Typed units include commodity IDs and quantum scale. Mixed-unit aggregate output/consumption/inventory/prices are rejected. Nonfungible goods with identical storage units are still model counts, not a physical or economic price index. No zero imputation, no extrapolation; undefined observations remain gaps. Suite seed means, sample SD and approximate normal Monte Carlo 95% intervals are distinct from empirical uncertainty. Single trajectories have no uncertainty band. JSON/CSV exports retain n, missing count and units. Source-bound historical suite inspection is explicit via --historical; source mismatch is not a license to resume.
