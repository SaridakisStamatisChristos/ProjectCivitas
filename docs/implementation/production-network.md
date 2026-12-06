# C2: opening-stock production network (schema 1)

Set commodity_catalog and production_network in a scenario, with historical
cost accounting enabled. Each sector has one recipe and finite per-firm
capacity. Intermediate inputs reference distinct intermediate or dual-use
commodity IDs. For n output quanta, ceil(n * numerator / denominator) input
quanta are required. No fractional stock is rounded away. Household demand
for intermediate-only output is rejected.

Bounded backward demand forecasts (at most number-of-sectors rounds) guide
upstream planning, never create purchase orders, stock or money. The existing
labor/capital/resource allocator establishes potential output. Before any
manufacture, in rotating firm order a binary search computes the greatest
batch whose required inputs and extraction fees are funded from current
cash and opening finished inventory. Purchases use cheapest quotes with slot
ID ties; own output cannot be purchased from oneself. Seller cash and stock
are immediately updated. Purchased input is consumed in that batch. The
existing resource allocation can leave unused capacity when inputs bind;
no second allocation is attempted in this version. All production occurs
after procurement, so neither a chain nor a cycle can use newly made output
within the same period. Positive labor costs can be stranded when inputs bind.

Sellers recognize actual intermediate cash and proportional historical COGS.
Buyers capitalize acquisition cash into their manufactured stock, not an
extra immediate expense. The monetary, physical, and historical-cost replay
checks match every intermediate transfer and independently reconstruct batch
requirements. Cumulative consumed intermediates are stored in format 8.
Earlier formats and default metrics remain unchanged. Current mode is
just-in-time; persistent input buffers, lead times and waste are C3 scope.
