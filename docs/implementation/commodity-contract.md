# C1 physical contract

The opt-in commodity_catalog schema version 1 labels each existing sector's
output, the existing natural resource stock and productive capital with
distinct commodity IDs, dimensions, grades and exact integer storage quanta.
A unit has a rational scale to its dimension reference; conversions must be
exact in the destination quantum. Different IDs (including quality grades)
cannot be pooled even if dimensions match. The existing one-for-one
capital-goods conversion requires compatible equal quanta. Legacy sector
scenarios omit the catalog entirely and retain original hashes and results.

CommodityCatalog.snapshot exposes per-location stock and legal firm ID where
enabled; the opt-in period metrics carry opening/closing totals by commodity
and unit, never a cross-dimensional physical total. The existing resource
and capital stock are still single-type at C1. Additional catalog entries
are declarations only until C2–C4 introduce actual recipes and storage.
No new independent stock arrays or checkpoint changes are needed for C1;
the scenario contract is persisted in the existing configuration JSON.

C2 must extend this contract with actual input purchases and transformations
rather than interpreting labels as a production network. C3 must extend
locations to input stores and in-transit titles; C4 must extend environmental
stocks and sinks. These are not claimed implemented by C1.
