# Campaign D — qualified financial institutions

Baseline: Campaign C, qualified source 6566acf15f8b2edc6cfd0c431e82735091781571. Qualified D source: 4bf309adcf74af4971d774096ee2ce40d0c74cc7.

| Gate | Exact revision prefix | Observed result | Actions run |
|---|---|---|---|
| D1 | cea8e60 | 357 passed; independent journal reference | 47617382447 |
| D2 | 22628c5 | 365 passed; interest, rounding, repayment, priority and restart | 47621619436 |
| D3 | c57b1fb | 370 passed; reserves, deposits, queue, haircut, wind-down | 47622387174 |
| D4 | 5301f8a | 374 passed; funded treasury debt and budget | 47622815965 |
| D5 | 4bf309a | 377 passed in 37.26s; legacy replay and CLI green | 47623291461 |
| D5 research | 4bf309a | 24 simulations × 12 periods, 1000 agents, 4 paired seeds; zero discrepancies | 47623291462 |

Artifacts: regression 15975928390; financial study 15976945525. The retained complete case digest is 4957d2c50880c73d16f868fa6f9fc96ba7031aff5a3c14a2415339f9ffa7e754. Run `python -m research.run_financial_systems --output qualification-financial`. See campaign-d-research-summary.json for exact aggregates.

Control arms repaid all 8000 cents originated per financing mode and all three had total production 2400. Stress totals: no credit 2156, direct 1952, bank 1784. Direct principal defaults 83256 cents; bank 83260 cents; bank deposit haircuts 3220 cents. All three fiscal arms issued 20000 cents and had 8800 cents fiscal default in the aggregated cases. Zero pending withdrawals in this particular stress study is reported, not concealed; D3 separately verifies a solvent withdrawal queue and insolvency. Old loan terms remain fixed under new-contract rate shocks. The initial D5 run rejected a savings configuration without an essential sector; the corrected run identifies the final commodity sector.

Single cash-funded bank, no reserve or base-money creation, no interbank market. Fiscal subscriptions are household-funded; no automatic central-bank financing. These are synthetic comparative model experiments, not calibrated policy predictions. Source-bound verification does not establish empirical financial stability. Format 13 is backward compatible in the scoped replay; full native release matrix deferred to F5.

Next: E1 retained contraction replication, E2 optional mechanism alternatives, E3 general experiment shards, E4 scale/restart, E5 calibration interfaces.
