# Integrated macroeconomic observations, version 1

The optional integrated_macro_version=1 reports the actual fixed-base core economy. It requires trace and historical-cost accounting. Outer institutions are not yet admitted in this regime. Existing legacy behavior is unchanged when omitted.

- Each phase spans actual event-stream offsets [start, stop), with canonical digests and opening/closing stocks. The opening step t differs from closing step t+1. Rate shocks change newly originated credit at t, not already fixed-rate instruments. No total ordering between different streams inside a phase is asserted.
- Standalone household, nonfinancial firm, commercial bank and treasury book accounts reconcile assets minus liabilities to residual equity. Household ownership includes allocated bank equity; unassigned firm equity is separate. Consolidated net worth cancels financial claims and ownership, and includes endowed base currency and historical-cost inventory/capital. The legacy fixed-base regime has no monetary issuer account.
- Nominal consumption is actual household sale cash. External capital purchases are actual interfirm cash; own conversion has imputed quote value but no cash movement. Final use excluding inventory is the sum of those three; it is not GDP. Intermediate purchases, savings transfers, borrowing, wages, fiscal flows and asset resale are not final expenditure. Gross output at execution quotes values actual manufacture, not receipts.
- Fixed-reference prices are the scenario's initial sector quotes per storage quantum. Net reference output is production less intermediate use. It exactly equals consumption + conversion + inventory change + goods losses at these prices. Input stock/in-transit stock is included when applicable. Reference prices are a synthetic volume weighting convention, not a deflator or a calibrated CPI. Report losses separately. Negative net output is permitted when inputs exceed output in reference value.
- Market cash turnover is consumption + intermediate purchases + external capital purchases divided by mean opening/closing broad money. It excludes all other cash flows; not national income velocity. Gross cash transfer volume includes financial and internal transfers. Savings deposit less withdrawal is not national saving or a full savings stock bridge (bonds/loans also use savings). Disposable income less consumption uses the engine's existing limited income definition.
- Zero mean broad money returns null, with a reason; abstract periods are not annualized.

Run and inspect with:
```sh
civitas run --scenario scenarios/integrated_funded_economy_v1.json --steps 24 --output results/macro
civitas observatory --run results/macro --output results/macro-report
civitas plot --run results/macro --metric macro_reference_net_output_cents --output results/macro-output.svg
```
The SDK run/audit/observatory pathways record and replay the same observations. These commands do not assert empirical validity. Native platform qualification remains deferred to M12.5.
