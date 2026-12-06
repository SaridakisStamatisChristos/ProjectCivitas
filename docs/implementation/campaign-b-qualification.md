# Campaign B — qualified legal firm lifecycle

Exact executable source: `ded73a6a2dc01bd6c81b05721c771a61b0221207`. Development branch: `feature/civitas-master-a-j`. No main mutation, release or tag.

| Gate | Implementation | Exact tested SHA | Executed scoped run |
|---|---|---|---|
| B1 | Permanent legal identity, stale reference rejection, checkpoint format 7, legacy fixed-slot preservation | c9de2a37b39891f8f15fd62efcb3b796208210b9 | [47584782455](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47584782455), 304 passed |
| B2 | Seniority and exact pro-rata priority, liquidity/default/book distress, owner residual | ca83b2bcef242c815305272b383b09bff9649c4f | [47585057621](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47585057621), 314 passed |
| B3 | Cash-funded salvage, title and basis transfer, unsold scrapping | a02cad65e97d21eecdd8b480a06ca715e5b52246 | [47585326327](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47585326327), 319 passed |
| B4 | New legal entities, bounded subscription-funded incorporation, distinct ownership | 796a9cb4e87a744902ac2757ed372e18652d7854 | [47585613979](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47585613979), 324 passed |
| B5 | Independent rational claim, settlement, salvage, distress and residual replay; controlled paired experiments | ded73a6a2dc01bd6c81b05721c771a61b0221207 | [47586080468](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47586080468), 327 passed |

All five scoped runs completed successfully including exact legacy trajectories, checkpoint compatibility and CLI smoke. B5 full scoped suite: 327 passed in 36.42 seconds, no reported failures or skips, Ubuntu x86_64, CPython 3.11.18, NumPy 2.4.6, pytest 9.2.0. [Regression artifact 15959968840](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47586080468/artifacts/15959968840).

## Executed paired research

[Research run 47586080509](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47586080509) completed successfully on the same SHA, [artifact 15960696050](https://github.com/SaridakisStamatisChristos/ProjectCivitas/actions/runs/47586080509/artifacts/15960696050). Summary JSON retained in this directory, reconstructed verbatim as structured JSON from the runner's emitted summary. Raw cases and event traces in the artifact; SHA-256 `0e0b192aa59203db7d0280a382b192274b80d5896874caf8701c45b3cf43cd70`. Artifact retention subject to GitHub policy; regenerate via:

```sh
python -m pip install -e .
python -m research.run_legal_firm_lifecycle --seeds 6 --output qualification-lifecycle
```

Six seeds × two stress conditions × two initial ownership fractions (0.1, 0.8) × three treatments (zero salvage, funded salvage, funded salvage plus incorporation) × 12 periods: 72 simulations / 864 audited periods. All eight discrepancy metrics and independent book-equity reconciliation were zero. Contract-level priority replay independently reconstructs matured and current claims, each creditor payment and writeoff, new principal, insolvency/exhaustion order, bid affordability/reserve and stock/basis constraints, title disposal, owner residual and closing claims/stocks. Deliberately corrupted priority payment, physical bid and default metric evidence rejected.

| Stress | Ownership fraction | Recovery policy | Defaults (cents, six seeds) | Principal recovered (cents) | Liquidations | Reentries |
|---|---:|---|---:|---:|---:|---:|
| false | 0.1 | zero_salvage | 0 | 0 | 0 | 0 |
| false | 0.1 | funded_salvage | 0 | 0 | 0 | 0 |
| false | 0.1 | incorporation | 0 | 0 | 0 | 0 |
| false | 0.8 | zero_salvage | 0 | 0 | 0 | 0 |
| false | 0.8 | funded_salvage | 0 | 0 | 0 | 0 |
| false | 0.8 | incorporation | 0 | 0 | 0 | 0 |
| true | 0.1 | zero_salvage | 5400 | 1800 | 6 | 6 |
| true | 0.1 | funded_salvage | 4800 | 2400 | 6 | 6 |
| true | 0.1 | incorporation | 4800 | 2400 | 6 | 6 |
| true | 0.8 | zero_salvage | 5400 | 1800 | 6 | 6 |
| true | 0.8 | funded_salvage | 4800 | 2400 | 6 | 6 |
| true | 0.8 | incorporation | 4800 | 2400 | 6 | 6 |

No-stress control: all arms zero liquidations/defaults and equal final output within each ownership group. Engineered stress: funded salvage increases recovery 100 cents per stressed firm (300 to 400), reduces default 900 to 800 cents, and raises mean final-period output by 3.6667 units in this small synthetic design. Incorporation arm has the same observed aggregate defaults and output, distinct registered owners. Not an empirical claim, no statistical significance or external calibration asserted.

## Explicit scope limits

Fixed maximum physical production slots, with unbounded-in-time non-reused legal IDs subject to checkpoint limits. Synthetic seniority is not bankruptcy law. Incorporation funds equal integer subscriptions from eligible existing households; founder entry and liquidation distributions are recorded. No active secondary share exchange or arbitrary inter-owner transfers; later institutional ownership arrangements may extend this. Single finished-good-per-sector abstraction remains until C. Native Windows baseline was demonstrated in A; this B qualification uses Ubuntu scoped jobs, not an all-platform release matrix. Release matrix is reserved for F5/J5. Package remains 0.2.0.dev0. A1–B5 accepted at their evidence revisions with these stated limits; C1 next.
