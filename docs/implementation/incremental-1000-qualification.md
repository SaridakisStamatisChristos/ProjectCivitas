# Frozen incremental-cash economy: 1,000-period qualification

Predeclared before execution. No engine, parameters, defaults or survival
threshold changes from the successful full-cash arm of the fourth experiment.
10,000 people, broad ownership, treasury3, 2% adaptive prices, fixed wages,
100x physical endowment and capacity, version-2 incremental 100%/100% budget.
The original three seeds (42,101,102) are replication controls; three additional
seeds (201,202,203) are held out from previous experiments. Six independent
trajectories of 1,000 periods. No parameter tuning or early termination.

Gates: exact money/physical/accounting residuals every period; stock above
the conservative extraction bound; exact original 240-period summaries,
checkpoints and RNG for original seeds; exact checkpoint-resume suffix over
periods 501–520 and serialized state equality at 520; original survival
screen (final 30-period means >=80% of initial 30 means for employment,
production and consumption, and final mean employment >=30%); additionally,
every rolling 30-period mean employment after the first 30 periods >=30%.
Report all failed gates, no selective seeds. A failed economic gate is an
experimental outcome, not a workflow error. Integrity/replication failures
are workflow errors. This is a finite-horizon synthetic qualification;
not a claim of equilibrium, empirical validity, or indefinite sustainability.
Report rolling minima, post-240 volatility, resource balance, price range,
cash partition and full employment periods. Full cash is a diagnostic
upper-bound behavioral assumption, not calibrated policy.

Run: python -m research.qualify_incremental_1000 --seed 201 --output results/qualification-201.json
