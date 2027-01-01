# CIVITAS v0.4.0rc2 — Closed Euro-Area Economy

Release candidate. Adds a complete macroeconomy, sized on euro-area data, in which every payment is audited. It is opt-in.

**Replaces v0.4.0rc1,** where the new economy failed to start after a normal install because one file was missing from the package. The model is unchanged.

## New
- **Closed economy** with `scenario(closure=True)`: households, companies, banks, a central bank, a government and foreign trade, one step per quarter.
- **Normal ups and downs:** confidence, productivity, energy, credit and foreign-demand shocks, and company failures in ordinary times.
- **Policy and replays:** interest-rate test, 2022 energy shock with government aid, and replays of 2008-2009 and 2011-2013.
- **Behind it:** central-bank settlement, deposits, interbank lending, government debt, market-set wages and prices, company re-entry, and euro-area calibration tools.

## How close is it to the real euro area?
400 households and 60 companies, on random seeds not used to build the model:

| Test | Results inside the expected range |
|---|---|
| Four 25-year runs | 18 of 18 targets in each |
| Interest-rate rise | 5 of 5 |
| 2022 energy shock | 5 of 6 |
| 2011-2013 debt crisis | 4 of 5 |
| 2008-2009 crash | 5 of 6 |

Ranges are wide, and only the first runs of these tests were blind: the model or the inputs were corrected afterwards, with the ranges left unchanged. Method, sources and every earlier result are in the [checkpoint](https://github.com/SaridakisStamatisChristos/ProjectCivitas/blob/main/docs/implementation/economy-closure-checkpoint.md).

## Known gaps
- The 2008 recession is about two thirds as deep as the real one. Part of the fall in confidence is given to the model as an input.
- Household spending falls too little in 2008 and is too jumpy in some ordinary years.
- No household debt, no home-grown food prices, and no stimulus paid to companies.

## Checked
[Full check](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/53170699407) of the [exact source](https://github.com/SaridakisStamatisChristos/ProjectCivitas/commit/d7ab54874d1cb00c4c297e657876c7c54c7b2d83): 9 of 9 jobs, covering 884 tests on Ubuntu and Windows with Python 3.11-3.14, the new economy run from the installed package, and the browser workstation.

## Upgrading
- All 17 scenarios from before this work gave identical events and metrics over their first 8 steps.
- Saved runs from v0.3.0rc1 (formats 3-17) open and continue exactly. This is checked with files written by that release.
- Saved runs from v0.4.0rc1 also open.
- Saved runs of the new economy made with development builds are refused; run them again.

## Installation
From an extracted source archive or clone, run `python -m pip install '.[plot]'`, then `civitas --help`. Python 3.11-3.14. MIT license.

This is a research model, not a forecast.
