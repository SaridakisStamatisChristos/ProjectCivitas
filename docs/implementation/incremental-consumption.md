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
