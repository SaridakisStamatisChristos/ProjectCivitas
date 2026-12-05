# B1 — Legal firm identity contract (version 1)

Set firm_identity_mode to legal_entity_v1 and enable firm_lifecycle_enabled
and cost_basis_accounting_enabled. Default fixed_slot remains historical.
The legal registry owns immutable sequential IDs, opening/closing period
boundaries, slot/sector/region, owner IDs and capitalization provenance.
Opening genesis book assets are a synthetic endowment, not a claimed cash
subscription. Each funded restart obtains a distinct new legal identity;
B4 will extend the existing-owner funding rule into independent incorporation.

Production slots remain finite, sector-indexed, and reusable. A closed legal
ID never resolves to an active slot again; an outstanding loan binds both
the slot and legal ID, validated on every transition and format-7 restore.
The half-open legal activity interval [opened_step, closed_step) maps
all completed period transactions to a unique legal identity, including a
firm liquidated at the period end. Historic period IDs cannot be replaced by
the current slot mapping. Legal registry records remain available after exit.
The earlier formats 1–6 and old metric/config schemas remain unchanged
for the fixed-slot model. No migration fabricates legal history for old
checkpoint data. The B1 mode emits independent registry replay evidence
with transaction tracing enabled; trace-off still enforces registry/loan
state consistency and exports period-level legal ID maps through Python.
B2–B5 legal claims, salvage, funding/ownership and research remain open.
