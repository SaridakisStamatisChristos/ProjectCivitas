# B2 — Synthetic claims and distress contract

Legacy FIFO remains the default. The opt-in seniority_pro_rata_v1 rule
requires legal_entity_v1. There is only one recognized debt instrument:
bilateral, savings-backed, non-interest-bearing principal. No public law
or real legal priority is asserted.

- A maturity liquidity gap is max(0, principal due now minus spendable cash).
  It is distinct from book equity and from the actual default event.
- At maturity, the oldest obligations rank first and existing cash is paid
  even if it falls below the discretionary pre-maturity cash reserve.
  Equal origination-period contracts share the tier pro rata with exact
  integer-cent largest-remainder allocation; ties use lender ID then stable
  original contract order. Any remaining matured principal is extinguished
  symmetrically, explicitly noncash. Surviving nonmatured claims may receive
  scheduled payments from cash above reserve.
- Book insolvency is negative residual of cash + historical tangible
  carrying basis - outstanding principal. A completely exhausted firm
  is separately classified. End-of-period liquidation follows the same
  priority rule; cash left after all claims goes to owners (or government
  if unowned). Creditor-protected dividends remain in force.
- B2 uses zero salvage until B3 introduces independently audited sales;
  it does not pretend carrying basis represents realizable cash.

The current opt-in metrics distinguish principal due, liquidity gap,
maturity defaults, liquidation defaults, book-insolvency closures and
exhaustion-only closures. The engine reconciles default causes against
aggregate principal losses; existing independent cash, physical and book
auditors replay actual transfers and writeoffs. Per-contract priority
replay will be extended in B5 with the salvage and incorporation events.
