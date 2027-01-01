"""Bounded deterministic liquidation market. No new money or physical units."""
from __future__ import annotations
from typing import TYPE_CHECKING
from civitas.economy_costs import allocated_basis, checked_add_i64
from civitas.numeric import add_at, I64_MAX
if TYPE_CHECKING:
    from civitas.state import State
    from civitas.model import Scenario
    from civitas.firm_lifecycle import LifecycleFlows

def sell_assets(state: State, seller: int, scenario: Scenario, flows: LifecycleFlows) -> None:
    """Offer finished goods to same-sector firms and capital to active firms.

    Fixed synthetic bid prices are a fraction of the current inventory quote
    or configured capital-input reference quote. Bids are capped by actual
    cash above reserve, representable receiving balances and per-buyer units.
    Inventory is offered first; then capital. Stable slot order resolves ties.
    """
    if not scenario.firm_salvage_enabled:
        return
    from civitas.macro_closure import estate_budget,estate_share,plant_price
    sector=seller//scenario.firms_per_sector
    reference=int(state.prices[seller])
    assets=[("inventory",state.inventory,state.firm_inventory_basis_cents,reference)]
    if scenario.capital_enabled:
        reference=next(s.price_cents for s in scenario.sectors if s.name==scenario.capital_input_sector)
        assets.append(("capital",state.firm_capital,state.firm_capital_basis_cents,plant_price(scenario,state.step,reference)))
    for kind,stock,basis,reference in assets:
        unit_price=reference*scenario.salvage_price_bps//10000
        if not unit_price:
            continue
        for buyer in range(len(state.firm_cash)):
            from civitas.societies import firm_trade
            if not firm_trade(scenario,seller,buyer,state.step):continue
            if not int(stock[seller]):
                break
            if (buyer==seller or not state.firm_active[buyer] or
                    (kind=="inventory" and buyer//scenario.firms_per_sector!=sector)):
                continue
            equity=(int(state.firm_cash[buyer])+int(state.firm_inventory_basis_cents[buyer])+
                    int(state.firm_capital_basis_cents[buyer])+state.input_basis(buyer)-int(state.firm_loan_liabilities_cents[buyer])-state.firm_interest(buyer))
            if equity<0:
                continue
            budget=max(0,estate_budget(scenario,int(state.firm_cash[buyer]))-scenario.salvage_buyer_cash_reserve_cents)
            if state.deposit_bridge is not None:
                budget=min(budget,state.deposit_bridge.payment_bound(state,'firm',buyer,'firm',seller))
            units=min(int(stock[seller]),estate_share(scenario,state.firm_active,seller,buyer,int(stock[seller])),budget//unit_price,
                      I64_MAX-int(stock[buyer]),(I64_MAX-int(basis[buyer]))//unit_price,
                      (I64_MAX-int(state.firm_cash[seller]))//unit_price)
            if not units:
                continue
            cents=units*unit_price
            removed=allocated_basis(stock_units=int(stock[seller]),stock_cost_cents=int(basis[seller]),withdrawn_units=units)
            # All stored flow and asset increments are checked before transfer.
            for array,index,amount in [(flows.salvage_cash_received,seller,cents),
                (flows.salvage_cash_paid,buyer,cents),(flows.salvage_basis_sold,seller,removed),
                (stock,buyer,units),(basis,buyer,cents)]:
                checked_add_i64(int(array[index]),amount)
            state.transfer("firm",buyer,"firm",seller,cents,"firm_salvage_"+kind)
            stock[seller]-=units
            basis[seller]-=removed
            add_at(stock,buyer,units)
            add_at(basis,buyer,cents)
            add_at(flows.salvage_cash_received,seller,cents)
            add_at(flows.salvage_cash_paid,buyer,cents)
            add_at(flows.salvage_basis_sold,seller,removed)
            if kind=="inventory":
                flows.salvage_inventory_units+=units
                flows.salvage_inventory_cents+=cents
            else:
                flows.salvage_capital_units+=units
                flows.salvage_capital_cents+=cents
            if state.trace_enabled:
                state.physical_events.append({"kind":"salvage_"+kind,"seller":seller,"buyer":buyer,
                    "units":units,"seller_basis_cents":removed,"cash_cents":cents})
