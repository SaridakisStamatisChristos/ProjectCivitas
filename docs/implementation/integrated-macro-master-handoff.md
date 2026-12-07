# CIVITAS — Integrated Macroeconomic Civilization
## Master Implementation Handoff v1.0 | M1–M12 | 60 subcampaigns

**Date:** 2026-12-07  
**Repository:** https://github.com/SaridakisStamatisChristos/ProjectCivitas  
**Development branch:** `feature/integrated-macroeconomy`  
**Verified branch origin:** `66a4ae2dddd3be35ffaa5982f44ed7aeffe38171` (main)  
**Status:** New implementation programme; branch created, implementation not yet started.  
**Authority:** Owner-approved change of direction from restricted reference-economy research to integrated macroeconomic civilization simulation.

---

## 1. Mission and non-negotiable scientific mandate

Build CIVITAS into an executable, auditable, local-first agent-based macroeconomic simulator of interacting households, firms, financial institutions, public authorities, technologies, physical resources and multiple economies. Build from the qualified main branch, reuse its real mechanisms, and integrate institutions rather than tuning a closed, fixed-price, zero-credit economy toward an arbitrarily desirable equilibrium.

**Conservation and correct accounting are mandatory. Economic equilibrium is not.** A recession, unemployment, resource exhaustion, inflation, deflation, insolvency, inequality or systemic collapse is a valid result if produced by the declared rules with valid accounting and numerical execution. Never interpret a harmful economic outcome as a software failure solely because it is undesirable. Conversely, never excuse incorrect balance sheets, material creation, invalid claims or failed replay as emergent behavior. An unstable scenario must remain inspectable, checkpointable and scientifically interpretable; an undefined mathematical operation or invalid state must fail explicitly.

Money may be issued or extinguished by **explicit, balanced, authorized monetary transactions** in the new monetary regime; base money is not globally constant in that regime. Physical conservation includes declared sources, sinks, conversions, wastes and boundary flows. Geological resources do not regenerate absent explicit justified mechanisms. Do not equate financial valuations with physical quantities; do not make nature infinite. Do not promise universal economic laws or empirical validity from synthetic experiments.

### 1.1 Branch and historical research boundaries

- Main at recovery: `66a4ae2dddd3be35ffaa5982f44ed7aeffe38171` (K1 replay integrity repair, scoped run 47689638844, historical 532 tests passed).
- Frozen capital reference: `reference/capital-economy-v1` at `72bbb7f4b0a69ece9ab2527d1a432c0442f7ff41`.
- C0–C3 experimental evidence: `experiment/capital-reference-next` at `7838928b06ad14e605688469e49b1ad23818cd03`.
- C1 terminal joint screening 2/6; C2 4/6, not fully qualified; C3 two of three reversible candidates passed a single-seed screen. Uncapped locked saving produced complete late stagnation. These are historical observations under restricted assumptions, not universal constraints or admission criteria for the new economy. C3b is discontinued as the active development objective; do not continue parameter optimization as a prerequisite for M1.
- Preserve all historical branches, release tags, code, tests, research evidence and failures. CI artifacts may expire; their provider digests are not independent byte verification. Recover durable summaries by pinned ref, without merging/cherry-picking the experimental branch wholesale. A future explicit port of an individual mechanism requires documented need, isolation, provenance and tests. No changes to main, frozen reference or historical research branches; no merge/release without explicit owner approval.
- Use the existing `feature/integrated-macroeconomy` branch. Verify ancestry and current head before writing; continue a legitimate successor, never reset or force-push. If branch diverges unexpectedly, preserve work and report conflict.

### 1.2 Actual foundation inspected on main

The module tree and implementation documentation at the verified origin contain the following. These are implementation claims supported by source/docs, not a new independent execution certification:

| Existing domain | Reuse / necessary distinction |
|---|---|
| `engine.py`, `model.py`, `state.py`, `persistence.py`, `numeric.py` | Core simulation, scenario validation, typed persistent state, exact integer arithmetic; extend rather than duplicate. |
| `financial_contract.py`, `balance_sheet.py`, `finance.py`, `interest.py`, `claims.py` | Existing fixed-base loan/claim accounting, interest accrual, legal IDs and independent contract oracle. |
| `banking.py`, `bank_audit.py` | Single cash-funded bank, deposit claims, reserve/capital bounds, withdrawal queue, losses and wind-down. Does not originate new deposits against loans or model a central bank. Existing broad money can expand when cash-funded bank loans circulate while deposits remain claims. |
| `fiscal.py`, `fiscal_audit.py` | Fixed-base public debt/coupons, funded issues and cash-bounded transfers. Not yet a complete government procurement / monetary authority system. |
| `market_rules.py`, `policy.py`, `metrics.py` | Existing pricing and labor rules; not by themselves a validated macroeconomic inflation model. |
| `firm_registry.py`, `firm_lifecycle.py`, `incorporation.py`, `salvage.py` | Legal identity, entry, insolvency, ownership and asset disposition. Preserve identities across reusable slots. |
| `commodities.py`, `production_network.py`, `logistics.py`, `environment.py` | Commodity units, recipes, intermediate input constraints, storage/transit, renewable/nonrenewable reservoirs and pollution sinks. Extend these; do not invent parallel natural-resource ledgers. |
| `technology.py`, `research_projects.py`, `adoption.py`, `deployment.py` | Funded R&D, knowledge, diffusion, training and productive deployment; actual finite inputs. |
| `demography.py`, `life_course.py`, `geography.py`, `societies.py`, `social.py`, `governance.py`, `public_services.py` | Existing population, regional, social and institutional mechanisms. |
| `experiments.py`, `calibration.py`, `orchestration.py`, `observatory.py`, `sdk.py`, `cli.py`, `workstation.py`, `visualization.py` | Reproducible experiments, exports, offline workstation and analysis tooling. |

Read the current actual code, schemas, validators, checkpoint migration, tests, CI and documentation before design. Especially `docs/implementation/{financial-contract,banking,interest-credit,fiscal,production-network,environment,technology,J5-qualification}.md` and `.github/workflows/scoped.yml`. J5 historical full qualification covered native Windows/Ubuntu Python 3.11–3.14; current main K1 repair was scoped-qualified. These results do not qualify new code. Inspect repository instructions if present.

## 2. Architecture and scientific contracts

### 2.1 Modes and settlement

Preserve legacy modes exactly by default (including scenario serialization, state hashes, historical metrics, RNG consumption, checkpoint migrations and numerical trajectories). Introduce a versioned opt-in integrated institutional mode with explicit compatibility matrix. Reject invalid combinations with actionable validation, not hidden disabling of features. Add the smallest necessary extensions to the real engine; no separate toy simulator marketed as integration. Pure analytical oracles are welcome as independent tests, not replacements.

Use stable institutional and instrument IDs, integer cents or explicitly declared minor units, rational coefficients for physical quantities, checked arithmetic and documented rounding. A financial instrument has one debtor, one creditor, currency, principal, maturity, rate contract, priority, status and provenance. Equity is residual ownership, not duplicated redeemable debt. Separate historical cost, mark-to-market, nominal and real values. Enforce per-currency journal balancing and institution-level assets = liabilities + equity. For closed economies, identify counterparties for every claim; for open economies use explicit external sector accounts and net foreign positions. Define monetary regimes in config, never silently change legacy `total_money_cents`.

### 2.2 Accounting and monetary identities

For each domestic currency, specify a measurement boundary and record stocks and flows separately. In the new regime, base money = issued currency held outside issuer + reserve liabilities to eligible institutions (avoid counting vault cash/reserves twice). Broad money includes qualifying nonbank currency and deposit liabilities held by the defined money-holding sector; excludes interbank positions and treasury deposits unless explicitly documented. A loan origination credits a deposit (bank loan asset up, bank deposit liability up; borrower deposit asset and loan liability up). A principal repayment from the borrower's deposit reduces loan and deposit; cross-bank settlement additionally moves reserves. Interest accrual is a noncash claim/expense until settlement; interest payment changes income and balance sheets but is not automatically equivalent to principal extinguishment. Defaults write off matched claims and reduce creditor equity; not automatic destruction of unrelated deposits. Central bank reserve creation must have an explicit counterpart (e.g. asset purchase, loan, authorized issuance operation) and fiscal flows remain traceable. Model rules, not a universal institutional claim; document jurisdictional simplifications.

Reconcile each period: opening balances + journal flows + explicit valuation/reclassification = closing balances; consolidated claim cancellation; base and broad money stock-flow bridges; bank liquidity/capital constraints; no hidden credit creation in legacy mode. Government cash/central bank accounts, transfers, bond proceeds, interest, taxes and purchases must have correct counterparties. Physical stocks: opening + actual inflows + permitted renewal/production − extraction/consumption/decay/waste/outflows = closing. Capacity, recipes and units hold; no free production, infinite resources, duplicate claims, negative inventories or unrecorded sources/sinks.

### 2.3 Event schedule and causal time

M1 must freeze a versioned phase order with explicit dependencies. Proposed opening: apply dated shocks and policy decisions based on available prior observations; accrue/settle existing claims; determine liquidity, resolution and funding; plan production and procurement; clear labor/input markets; execute feasible production and environmental flows; clear consumer, investment and government purchases; settle taxes/distributions/savings; close balance sheets and price/wage update; record state and audits. Adapt to existing engine to avoid double application or look-ahead. For research, clarify whether prices and policy rates apply at opening or next period. A shock effective at t cannot change an observation at t−1. Use explicit settlement/retry semantics and stable tie-breaking, no same-period unlimited circular funding or input creation. Atomic transaction failure must leave state unchanged.

Use named deterministic RNG substreams for new stochastic subsystems; independent of legacy draws when disabled. Same scenario, seed, version and supported runtime must reproduce state; cross-platform numerical tolerances for genuinely floating statistical outputs, exact cents and physical quanta. Record implementation hash, config hash, seed, period duration, dependency versions and checkpoints.

### 2.4 Metrics and observation

Use actual transactions and production, not desired orders as realized GDP. Define nominal expenditure/production/income reconciliation where applicable, explicit inventories, intermediate versus final goods, imputed own capital formation, taxes/subsidies, price index basket/base/weights and missing-price rules. Real output should separate volume from prices; CPI and deflator are not interchangeable. Distinguish employment from participation; wages and household disposable income; gross/net saving flows and reserve stock; deposit stock versus transaction turnover; public/foreign balances; debt service, leverage, nonperforming loans, capital/liquidity; distribution and poverty with transparent denominators. Use actual measured output and explicit tradeoffs. If money or GDP denominator is zero, mark ratios undefined with reasons rather than inventing zero or infinity. Do not annualize abstract periods; define a time unit before rate conversion. Report resource flows, reserve exhaustion, pollutant stock, production constraints and ecological damages separately. A scenario may end at depletion or continue in shortage; neither should be hidden.

### 2.5 Release scope

Core-code-first; CPU-capable, local-first/offline, Windows and Ubuntu, existing Python SDK, CLI and workstation. No mandatory external service or cloud runtime, no new authentication infrastructure. Reuse mature libraries (NumPy/SciPy and existing stack) where justified, exact integer/fraction arithmetic for ledgers. Avoid premature distributed systems; profile before optimization. No arbitrary LOC targets, fake implementation, placeholder APIs or tests that merely assert configured output. Code, experiment and audit artifacts must be executable. No financial or regulatory compliance claim.

## 3. Execution rules and qualification

Activate Trillion Protocol as a workflow instruction. Discover actual available UCS-Pro R7, Trillion Developer++, Algorithm Foundry, Cognitive Expansion Operator v2.0, OmO Controller, Aether Synthesis, Adversarial Reviewer, Assurance Kernel and relevant specialists. Use each installed capability according to actual documented scope; do not claim plugin execution or independent review from role-play. Record unavailable tools and substitute bounded, independently inspectable methods. Run the official Aether Synthesis pipeline when executable; document evidence closure, dependencies, adversarial challenges and unresolved issues. No framework mutations.

For every subcampaign: inspect existing capability → specify invariants and test oracles → implement minimal real code → tests (unit, property, adversarial, integration as appropriate) → replay/compatibility → scoped CI → commit evidence and next checkpoint. Separate implementation readiness, software qualification and empirical validation. No requirement for an economic sign to pass except explicitly justified mechanical or theoretical local behavior (e.g. principal repayment reduces outstanding principal). Never change an economic acceptance threshold post hoc to obtain a pass. Preserve negative results and failed hypotheses. If a candidate fails scientifically, document and advance architectural work where dependencies remain valid; if accounting fails, repair before downstream use.

CI: enable new branch in existing `.github/workflows/scoped.yml` at M1.1; do not alter main workflow. Use actual `pytest`, legacy parity, prior-source checkpoint migration, CLI, real visualization. Add only targeted research workflows for predeclared cells; fail-fast false for scientific sweeps. Avoid repeated costly release matrix; full native release qualification at M12.5 only unless owner approves earlier. Scoped CI after verified increments; inspect exact source SHA and job logs. If runtime unavailable, submit meaningful implementation with executable tests and report not yet verified, never claim green based on assumptions. Do not wait/poll indefinitely or promise asynchronous work. Preserve actual results and checkpoint then resume when asked. No merge to main.

## 4. Campaign plan — 60 dependency-ordered subcampaigns

Execute M1.1→M12.5 in order; parallelize only independent tasks within a gate. M1 uses existing cash-funded banking first; M2 replaces/extends the settlement model only in an explicit new regime. M8's ecological depth follows the financial integration, but existing physical constraints remain active from M1 onward. M9–M11 reuse current subsystems and develop additional mechanisms as justified. Every Mx.5 is a campaign qualification gate, not a release matrix.

### M1 — Integrated institutional foundation

| ID | Implementation | Acceptance evidence |
|---|---|---|
| M1.1 | Recover exact branch ancestry; inventory code and tests, schemas, active feature combinations, actual checkpoints and historical evidence. Create requirement traceability ledger, dependency DAG, mode matrix, baseline manifest; add scoped CI trigger. | Verify three historical refs untouched; replay baseline and current regression; cite actual source/test coverage, distinguish missing capability from restriction. |
| M1.2 | Compose current legal firms, interest credit, single funded bank, treasury, production network and finite resource modules into a documented scenario. Resolve incompatible validations through explicit contracts, not bypasses. | Run actual integrated scenario with bank deposits, funded loan, interest, tax/bond, material production; independently reconcile each subsystem and demonstrate disabled-mode parity. |
| M1.3 | Freeze versioned period phase schedule, event provenance, stable identities and deterministic shock timing; expose opening/closing stocks and institutional events. | Hand-calculated multi-period chronology; no future information or double settlement; interrupted/restarted execution exact. |
| M1.4 | Add macro observation schema and institutional sector balance sheets, nominal/real definitions and turnover measurement; bind real SDK/CLI/observatory data. | Independent tiny transaction table and input-output example; no double counting intermediates, savings or own conversion; undefined ratios explicit. |
| M1.5 | Integrate baseline scenarios, audit replay, regression and compatibility; produce observed plots and documented limitations. | Actual traced banking/fiscal/production runs, 10k-person smoke if supported, exact checkpoint/replay, previous checkpoints migrate; no target employment or resource equilibrium. |

### M2 — Endogenous bank money and double-entry settlement

| ID | Implementation | Acceptance evidence |
|---|---|---|
| M2.1 | Define versioned monetary chart of accounts, instrument registry, journal, per-currency debit/credit and monetary aggregate bridges. Keep legacy fixed-base contract unchanged. | Independent small ledger oracle; transactional rejection, overflow/rounding, unmatched claims, balance sheet and consolidated stock-flow tests. |
| M2.2 | Implement deposit-funded payments and bank-originated loan/deposit creation, principal destruction, interest accrual/settlement, provisioning and write-offs with actual borrower balance sheets. | Exact origination/repayment/default examples; no invented cash or loan asset without liability; zero-rate and insufficient funding boundary tests. |
| M2.3 | Multiple commercial banks, bank selection, account transfers and reserve clearing; explicit liquidity queues and atomic failed settlement, no pooling by fiat. | Same-bank/cross-bank transfer examples; reserve conservation, failed clearing no mutation, no double credit, replay independent of incidental ordering. |
| M2.4 | Risk-weighted capital/liquidity policy (synthetic configurable), funding decisions, delinquency, bank insolvency resolution with explicit creditor hierarchy, deposit protection only if funded/authorized. | Bank runs, negative equity, concentrated exposure, haircuts, recovery and no hidden bailout; reconcile every affected account. |
| M2.5 | Qualify new and legacy regimes, cross-bank credit/repayment, transaction volume and balance sheets under normal and stressed conditions. | Independent journal replay, loan lifecycle, migrations, multi-seed stress traces; report failures as outcomes if invariants hold. |

### M3 — Central banking and monetary policy

| ID | Implementation | Acceptance evidence |
|---|---|---|
| M3.1 | Introduce central bank balance sheet, settlement reserve liabilities and physical currency issuance/redemption, treasury account as explicit liability. Define opening capitalization and conversion from legacy only via documented initialization. | Base money bridge under issue/redemption; no duplicate reserve counting; per-currency accounting and migration oracle. |
| M3.2 | Policy-rate corridor or single policy rate with documented floor/cap; reserves remuneration, secured lending and eligible collateral, explicit repayment/maturity and central bank losses. | Rate and collateral boundary tests; facility changes balance sheets correctly; no automatic unlimited lender-of-last-resort. |
| M3.3 | Open-market operations in eligible instruments, bank reserve demand, funding spread and endogenous new lending rates with transparent risk/competition assumptions. | Matched asset/reserve transfers, price/quantity constraints, existing fixed-rate debt not silently repriced; stress liquidity. |
| M3.4 | Policy rule options (fixed, scheduled shocks, inflation/output-gap feedback with lags), explicit period units, limits and expectations. Endogenous response through decisions, not direct forcing of GDP or CPI. | Prior-information-only tests, rate shocks with held controls, no guarantee of expected aggregate effect; document instrument/regime assumptions. |
| M3.5 | Monetary transmission experiments: tightening, easing, reserve shock, liquidity crisis, no-policy comparator. | Actual rates, lending, money, inflation proxy, investment and output responses; accounting exact; held-out seeds and report ambiguous/contrary outcomes. |

### M4 — Prices, wages, inflation and real activity

| ID | Implementation | Acceptance evidence |
|---|---|---|
| M4.1 | Extend existing quote rules with bounded inventory, unmet funded demand, costs and markups; allow heterogeneous firms, price stickiness and competitive responses. No direct inflation setting. | Controlled local sign tests, floor/bounds, zero stock, monopoly and competition cases; fixed-price legacy parity. |
| M4.2 | Wage offers and worker matching with skill, reservation wage, unemployment, vacancies, wage rigidity and optional indexed contracts. Preserve labor feasibility. | No double hiring, correct payroll and wage obligations; shortage/unemployment can emerge; real-wage calculation. |
| M4.3 | CPI, producer price index and deflator with fixed or chain weights, basket availability, base/reference period, nominal/real series and inflation rate; explicit missing/zero cases. | Hand-worked indices including unchanged prices, pure quantity change, price shock and basket substitution; no spurious inflation from unavailable items. |
| M4.4 | Expectations with bounded adaptive or scenario-specified forecast; household substitution and firm cost pass-through, nominal contracts and purchasing-power effects. | No look-ahead; nominal vs real contract examples; adverse price/wage feedback remains observable. |
| M4.5 | Qualify demand, supply, monetary and wage shocks in matched scenarios. | Distinguish price level, inflation, output, unemployment, real income; stagflation/deflation allowed, not forced; inspect complete trajectories. |

### M5 — Savings, investment and financial markets

| ID | Implementation | Acceptance evidence |
|---|---|---|
| M5.1 | Household portfolio choices across spendable deposits, currency, precautionary balances and funded instruments; liquidity needs, income/wealth heterogeneity and explicit access rules. | Asset transfers vs saving flow distinction, no double count, household budget and emergency consumption; no forced accumulation. |
| M5.2 | Bank deposit products, deposit remuneration, maturity/early withdrawal contracts, demand deposits and funding cost; connect to lending model without mechanically equating saving and loans. | Interest/withdrawal settlement, illiquidity and run cases; correct claims and equity. |
| M5.3 | Firm investment demand driven by expected demand, capacity, depreciation, funding costs, realized orders and profitability; real capital-goods procurement and own conversion. | Separate financial financing from physical formation; external sale vs internal conversion; capital stock reconciliation, no phantom funded order. |
| M5.4 | Primary and secondary market for explicit bonds/equity with ownership registry, clearing, valuation and realized/unrealized returns; no fictitious capitalization cash flow. | Matched buyer/seller, issuance proceeds, price changes with no cash flow, dividend, default and dilution examples. |
| M5.5 | Compare saving and investment regimes, liquidity shocks, capital formation and debt burdens; bounded historical controls may be referenced as diagnostics. | Actual gross/net saving, turnover, investment, credit, consumption, ownership and capital outcomes; no fixed reserve optimum prerequisite. |

### M6 — Business cycles, distress and financial crises

| ID | Implementation | Acceptance evidence |
|---|---|---|
| M6.1 | Endogenous firm demand/inventory planning, utilization, investment lags, hiring adjustments and heterogeneous expectations. | Inventory/capital causality, oscillation and contraction fixtures; no artificial cycle generator masquerading as endogenous dynamics. |
| M6.2 | Integrate legal firm bankruptcy, creditor priorities, restructuring/refinancing contracts, asset sales, reentry and job loss. | Stable legal IDs, no inherited old claims by reused slots; exact recovery and losses; no arbitrary revival. |
| M6.3 | Bank/firm network exposures, collateral revaluation, liquidity contagion, deposit runs and correlated defaults through actual claims. | Hand-worked cascade, stop conditions, atomic resolution, preserve unaffected deposit accounts; distinguish insolvency vs illiquidity. |
| M6.4 | Scenario shock protocol: demand, supply, debt, bank run, asset correction; explicit automatic stabilizers or emergency facilities only if enabled and financed. | Matched no-intervention vs intervention, dated shock provenance; report costs, winners/losers and tail outcomes. |
| M6.5 | Recession/crisis/recovery qualification with long-run trajectories, survival distributions, drawdown and event attribution. | Tests accept valid persistent unemployment, bankruptcy or collapse; no hidden rescue; repeated seed results with uncertainty. |

### M7 — Government spending, taxation and sovereign debt

| ID | Implementation | Acceptance evidence |
|---|---|---|
| M7.1 | Public budget and accounts: actual procurement, wages, transfers, taxes, investment, debt service; explicit appropriations and funding constraints. | Government purchase consumes goods or creates audited public capital/services; no free spending or double count. |
| M7.2 | Progressive or configurable tax schedules on defined bases, social insurance, unemployment transfers and automatic stabilizers. | Exact tax brackets, timing, zero/negative income, eligibility, no unfunded obligation silently paid. |
| M7.3 | Sovereign bonds, market auctions, maturities, coupons, secondary ownership, rollover and default/restructuring; sovereign currency vs foreign debt distinction. | Bond issuance/repayment identities, unmet auction demand, no mandatory successful rollover, lender/borrower counterparties. |
| M7.4 | Monetary-fiscal interaction via explicit regime (independent authority, permitted purchases/facilities, fiscal financing rules). Track debt sustainability indicators not absolute forced limits. | Treasury/central bank consolidation separate from standalone accounts, no double counted reserves/debt; compare policy regimes. |
| M7.5 | Fiscal experiments (tax change, expenditure shock, austerity, unemployment support, debt stress) with matched monetary regime. | Output/inflation/distribution/deficit and resources observed, not preordained multiplier; government solvency and failure transparently reported. |

### M8 — Finite resources, energy and ecological economics

| ID | Implementation | Acceptance evidence |
|---|---|---|
| M8.1 | Extend existing reservoirs to resource classes and regions: exhaustible deposits, bounded renewables, water, land/fertility and pollution sinks; exact quantities and capacities. | Depletion to zero, absorbing renewable extinction or explicitly justified recovery, no spontaneous replenishment; conservation oracle. |
| M8.2 | Extraction firms, extraction costs and declining ore/energy quality, scarcity rents, access rights, transport/energy inputs; actual financial payments and physical throughput. | Resource costs/availability respond to declared state, extraction cannot exceed stock, rent/tax/ownership reconciliation, no negative deposits. |
| M8.3 | Energy system with generation capacity, finite fuels, renewable potential, storage losses, grid/transport constraints and substitution; energy as physical input, not unbounded multiplier. | Energy balance, conversion losses, shortage and stranded capacity; no free energy from technology. |
| M8.4 | Pollution and damage channels, soil/water limits, recovery/restoration costs, recycling with material losses, resource substitution with capital/technology costs. | Physical sinks bounded, recycled materials counted once, damage and regeneration causal; zero-resource economy can fail legitimately. |
| M8.5 | Resource exhaustion, renewable overuse, energy shock, transition, pollution and policy scenarios; matched no-intervention controls. | Independent physical and financial audits, resource depletion dates and costs, output and distribution impacts; no imposed nonnegative ecological drift. |

### M9 — Technology, automation and productivity

| ID | Implementation | Acceptance evidence |
|---|---|---|
| M9.1 | Integrate existing funded R&D, technique prerequisites, uncertain discovery and adoption with actual institutional finance; research consumes resources, labor and cash. | Successful/failed project cost, stable ownership, no free productivity, no same-period prerequisite cascade. |
| M9.2 | Automation investment, capital replacement, sector-specific skill demand, displacement and retraining using existing training mechanisms. | Physical capital/cost/skill constraints; output and unemployment may rise together; no automatic reemployment. |
| M9.3 | Technology diffusion, patent/license options, learning curves and adoption delays; open knowledge vs exclusive rights scenarios. | Actual payment and rights history, nonadoption, failure, licensing boundaries and competition. |
| M9.4 | Efficiency, material/energy substitution, rebound effects and sector productivity evolution; technology never violates stock/flow identities. | Matched output intensity vs total use, rebound allowed; explicit materials and energy constraints. |
| M9.5 | Qualify innovation, automation, productivity and transition shocks across heterogeneous agents. | Report labor share, real output, wealth, resource intensity and total depletion; no automatic post-scarcity claim. |

### M10 — Structural transformation and inequality

| ID | Implementation | Acceptance evidence |
|---|---|---|
| M10.1 | Integrate demography, household formation, aging, skills, participation and inheritance with claims/ownership and financial accounts. | Birth/death/migration accounting, no disappearing wealth or orphan claims; defined cohorts and denominators. |
| M10.2 | Sectoral entry/exit, labor mobility, spatial constraints, market concentration and supply-chain restructuring with existing networks/geography. | Actual transition frictions, firm and worker identity, regional material and financial reconciliation. |
| M10.3 | Income/wealth inequality, mobility, ownership concentration, poverty/affordability and distributional decomposition (nominal/real). | Independent inequality examples, zero/negative net worth conventions, population weighting and aggregate reconciliation. |
| M10.4 | Configurable institutional regimes: private, cooperative, public and mixed ownership; actual control, profit distributions, funding and governance rules. | Comparable initialization and shocks, explicit differences, no regime rewarded by hidden rules or predetermined outcomes. |
| M10.5 | Long-horizon structural scenarios: industrialization, deindustrialization, automation, wealth concentration and alternative ownership. | Common seed/initial conditions where meaningful, observed welfare/production/distribution/resource tradeoffs, uncertainty and counterexamples. |

### M11 — International trade, currencies and exchange rates

| ID | Implementation | Acceptance evidence |
|---|---|---|
| M11.1 | Multiple jurisdictions and currencies, per-country institutions, borders, external sector and per-currency journal. Use explicit foreign assets/liabilities and reporting exchange-rate convention. | Each currency balances; translation gains not money creation; independent cross-border transaction example. |
| M11.2 | Trade goods, tariffs, transport, settlement delay, imports/exports and inventory in transit; physical and value boundary flows. | Origin/destination inventories, losses, freight/tariff payments, trade balance and no double-counted goods. |
| M11.3 | FX market with actual exchange counterparties, clearing/liquidity, floating or funded peg regime, reserve constraints and spread. | Matched currency legs and reserve movements; insufficient FX and peg failure allowed; no infinite foreign counterparty. |
| M11.4 | Cross-border investment, capital flows, foreign debt, exchange-rate revaluation, sovereign/currency crises and explicit controls. | Original currency claims, maturity/interest, external assets and liabilities, valuation bridge; balance of payments with sign conventions. |
| M11.5 | Qualify trade shocks, currency depreciation, capital flight, energy import dependency and sovereign stress. | Country-level and consolidated journals, physical conservation, FX/external balance audits, multi-seed outcomes. |

### M12 — Integrated macroeconomic and empirical qualification

| ID | Implementation | Acceptance evidence |
|---|---|---|
| M12.1 | Freeze integrated scenario catalogue and capability matrix; stylized facts, hypotheses, data requirements and calibration plan with provenance and train/validation separation. | No unavailable data invented; synthetic scenarios labeled; data license, units, dates and missing values documented. |
| M12.2 | Parameter sensitivity, global uncertainty, identifiability and calibration where actual permitted datasets exist; offline reproducible data fixtures, holdout and uncertainty. | Calibration not tuned to desired narrative; out-of-sample results, multiple seeds, uncertainty intervals, record non-identifiability and failed fits. |
| M12.3 | Adversarial institutional/physical verification: replay all journals, migration, property/fuzz tests, independent analytical oracles, malformed checkpoints, extreme scarcity/debt/currency and crisis conditions. | Exact accounting, causal integrity, restart equality, resource conservation, no hidden intervention; preserve counterexamples and limitations. |
| M12.4 | Profile representative CPU runs and memory, improve genuine bottlenecks without semantic drift; actual editable scenarios and graphical workstation/CLI/SDK exports, reproducible reports and README. | Document reference hardware, seeds, workloads and runtime; actual generated charts/screenshots, no fabricated UI or speed claims. |
| M12.5 | Full native Windows/Ubuntu qualification (supported Python matrix), builds/install, legacy and new migration, end-to-end CLI/SDK/workstation, independent audit and release candidate evidence. | All 60 traceability gates recorded, blockers explicit, executable artifacts, complete experiment ledger and next handoff; draft PR only, no merge/tag/release absent owner approval. |

## 5. Experiments, controls and acceptance policy

For every experiment, predeclare model version, treatment, control, initialization, seed set, duration, warmup, metrics, estimator, failure semantics and expected cost. Use matched seeds and named streams where appropriate; endogenous divergence does not mean RNG equality is always expected. Keep separate initialization and calibration/held-out seeds; prove actual held-out provenance before claiming it. Retain all arms including failures. Begin with tiny analytical fixtures then integrated smoke and justified larger runs (existing 10,000 population baseline as a useful starting scale, not a scientific minimum). Choose long horizons based on time units and mechanisms; do not reuse 1000/3000 as arbitrary qualification criteria for all experiments. Report sample size, dispersion, uncertainty, numerical vs economic failures and sensitivity; no pseudoreplication of per-period observations. Use explicit counterfactuals and avoid causal claims unsupported by identification. Resource trajectories may reach zero, and valid economy may cease activity; report event dates and exact accounting. Stop only for configured termination, irrecoverable invalidity or explicit user limits, not to conceal poor outcomes.

Minimum scenario families: baseline integrated institutions; monetary tightening/easing; high/low inflation and supply shocks; debt deflation and bank run; fiscal expansion/contraction; precautionary savings and credit access; fossil/nonrenewable exhaustion; renewable overshoot and recovery/extinction; energy transition; automation and displacement; alternative ownership; trade and currency crisis. No scenario preordains the sign of a macro response. Include no-policy and alternative regime controls. Qualify observation and model correctness independently from empirical claims. A failure to replicate an empirical pattern is a documented scientific result, not license to retune blindly.

### Definition of done per subcampaign

- Traceable source changes and reviewed design decisions, actual mechanism exercised through engine, not only isolated helper; explicit supported/unsupported combinations.
- Independent accounting/physical/contract oracle plus tests of positive, negative and boundary behavior, legacy parity when disabled, exact replay and appropriate migration.
- Scoped CI evidence (source SHA, run/job IDs, actual output and artifact manifest), reproducible commands, observed results and unresolved issues. Distinguish skipped, queued, unavailable, failed and verified.
- Durable evidence committed to the new branch; source commits append history, preserve negative results. Store compact result summaries, configs, hashes and scripts; archive raw trajectories where feasible, document retention/limits rather than claiming permanent preservation.
- Updated `docs/implementation/integrated-macro-checkpoint.md`, requirement ledger and next executable action. Do not call a campaign complete solely because a PR or test count exists. Do not require economic prosperity for closure; require the declared scientific/computational evidence.

## 6. Durable continuation template

Each checkpoint must include: branch and parent SHA; verified main origin and protected refs; exact subcampaign(s) completed/partial; current code and architecture decision log; test commands and CI source/job status; source/fixture/output digests and raw artifact location/expiry; observed quantitative results including negative outcomes; independent audit coverage and limitations; unresolved engineering and scientific issues; dependency gates; next precise command or file to modify; no-merge policy. Never overwrite prior evidence or silently invalidate a frozen comparison.

## 7. Immediate instruction — M1.1

Recover `feature/integrated-macroeconomy` from its verified main-based origin; inspect current implementation and baseline evidence. Add branch to scoped workflow and create a real capability/compatibility matrix. Identify current restrictions on enabling banking, credit, fiscal, production network and environmental modules together; identify existing integrated society scenario(s) and executable test fixtures. Execute baseline regression and targeted current institutional integrations, then implement the minimum necessary changes in M1.2. Do not write a new equilibrium-optimization runner, port C3 wholesale, or implement a central bank before existing institutional accounting has been recovered. Do not let a baseline economic collapse block architecture if conservation and accounting remain valid. Proceed through the dependency order with actual evidence.

**End of master handoff.**