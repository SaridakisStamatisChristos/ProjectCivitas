# C4 — Additional environmental reservoirs

The opt-in production_network.environment schema version 1 adds distinct
commodity-typed resource and pollutant reservoirs alongside the historical
primary resource. Each has integer capacity, opening quantity and maximum
per-period extraction or emissions. Nonrenewable stocks have no renewal;
renewable stocks may use logistic renewal (zero is absorbing) or explicit
linear recovery at a fraction of capacity (can recover from zero). Both are
bounded by available storage capacity. Pollution uses an explicit fractional
sink or none. These unvalued physical stocks are not financial assets.

Every sector declares input and emission coefficients, including empty lists.
For n units each coefficient uses ceil(n*numerator/denominator). Regeneration
and sinks occur at period opening. After primary-resource/labor/capital
allocation, rotating firm priority reserves additional resources and pollution
headroom; actual extraction/emission occurs only for production surviving
input procurement. Reservations not used by an input-constrained batch are
not reallocated this period. There is no implicit extraction fee on additional
resources, and regeneration does not create manufactured goods. All source
and sink flows, capacities, per-commodity balances and recipes are replayed
independently. Format 10 includes environmental stocks and cumulative flows;
format 9 buffered-only and 8 JIT remain supported. No ecological realism or
empirical calibration is asserted.
