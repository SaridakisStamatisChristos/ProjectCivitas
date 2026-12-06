# C3 buffered logistics

Optional production_network.logistics specifies lead_periods (0–1000),
storage_capacity and transport_capacity per firm and commodity, buffer_batches
and integer spoilage_bps. Title transfers from seller to buyer at actual
cash settlement. The buyer's assets include storage and pending shipment
basis, never the seller's. Ordered shipment IDs persist in format 9; arrival
moves only the location. At the period opening due shipments arrive, then
the declared spoilage fraction of delivered stock is lost (floor in quanta).
Procurement from opening inventory targets a bounded buffer; same-period
zero-lead purchases can be consumed; positive-lead purchases cannot.
Transport/storage caps apply independently per commodity, never across mixed
dimensions. Cost of consumed input is capitalized into actual output.
Liquidation scraps remaining input title and pending shipments explicitly
(no secondary salvage of input stores yet). Historical finished/capital
salvage still works. All storage/transport, input loss and book-value stocks
are included in conservation. Independent replay validates title, delivery,
capacity, spoilage, physical transformation and cost basis. The original JIT
network remains format 8; non-network modes retain formats 1–7.
