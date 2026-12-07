# M1.1 Compatibility inventory (source inspection; joint execution pending)

Pinned source: 66a4ae2dddd3be35ffaa5982f44ed7aeffe38171. No economic stability gate.

| Mode | Explicit dependencies / boundaries | Existing tests |
|---|---|---|
| Legacy cash | Default fixed-base money; no new institutions | test_simulation, legacy_parity.py |
| Funded bilateral credit | capital, historical cost, positive principal bound | test_financial_intermediation |
| Interest contracts | credit, seniority_pro_rata_v1; legal_entity_v1 → lifecycle → historical cost | test_interest_credit, test_creditor_priority |
| Single funded bank | interest contracts and valid owner count; actual cash funding, not endogenous deposit issuance | test_banking, test_financial_systems |
| Treasury | explicit FiscalConfig; household savings fund bonds; compatible with bank in existing fixture | test_fiscal::test_fiscal_checkpoint_with_bank |
| Network | commodity catalog, historical cost, one recipe per sector; intermediate-only output cannot have household demand | test_production_network |
| Environment | network environmental schema; nonrenewable stock no renewal; independent physical replay | test_environment |
| Integrated society | schema 2 resolved world plan, PhaseTrace and deterministic replay; not proof of joint financial/network execution | test_society_genesis |
| Endogenous money / multiple banks / central bank / FX | Not established by above modes; future gates | M2/M3/M11 |

Read actual validators in model.py:222–402, production_network.py, persistence.py:231–373; inspect engine.py step and orchestration.py before changing phase order. Fixed-base broad money can increase from funded lending; that is not bank-originated deposit issuance. Fiscal bond issuance depends on funded savings; bank deposits are separate liabilities. Do not treat source-level compatibility as verified behavior. M1.2 must demonstrate actual funded loan via engine, tax/bond, interest, material production, depletion and replay. Existing tests isolate mechanisms and fiscal+bank restart; all-in-one composition not yet qualified. Retain the old schema and state hashes when disabled.
