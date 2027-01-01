"""Independent per-firm physical stock and historical-cost event replay.

Only trace-enabled periods are eligible for audit. Production, consumption,
capital conversion, and resource regeneration are tracked as distinct physical
flows. This module does not call engine production or cost-allocation helpers.
Prices/cash are cross-checked against the independent monetary transfer trace.
It is not a full standards-compliant balance sheet or a goods-title ledger.
"""
from __future__ import annotations
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from civitas.engine import Period
    from civitas.model import Scenario
    from civitas.state import State

MAX_I64 = 2**63 - 1


class PhysicalAuditError(AssertionError):
    """A recorded physical event or associated asset movement is inconsistent."""


@dataclass(frozen=True)
class PhysicalOpening:
    inventory: tuple[int, ...]
    inventory_basis: tuple[int, ...]
    capital: tuple[int, ...]
    capital_basis: tuple[int, ...]
    prices: tuple[int, ...]
    resource: int
    logistics: dict | None = None
    environment: dict | None = None
    public_assets: dict | None = None


@dataclass(frozen=True)
class PhysicalReport:
    physical_event_count: int
    production_units: int
    consumption_units: int
    resource_extracted_units: int
    resource_regenerated_units: int
    capital_added_units: int
    capital_depreciated_units: int
    inventory_basis_cents: int
    capital_basis_cents: int


def capture_physical_opening(state: State) -> PhysicalOpening:
    return PhysicalOpening(
        inventory=tuple(map(int, state.inventory)),
        inventory_basis=tuple(map(int, state.firm_inventory_basis_cents)),
        capital=tuple(map(int, state.firm_capital)),
        capital_basis=tuple(map(int, state.firm_capital_basis_cents)),
        prices=tuple(map(int, state.prices)),
        resource=int(state.resource),
        logistics=state.logistics.to_dict() if state.logistics is not None else None,
        environment=state.environment.to_dict() if state.environment is not None else None,
        public_assets=dict(state.public_assets) if state.public_assets is not None else None,
    )


def _integer(event: dict, key: str, *, positive: bool = False) -> int:
    value = event[key]
    if type(value) is not int or value < (1 if positive else 0) or value > MAX_I64:
        raise PhysicalAuditError(f"invalid physical {key}")
    return value


def audit_physical_period(opening: PhysicalOpening, closing: State, period: Period,
                          scenario: Scenario) -> PhysicalReport:
    from civitas.macro_closure import entry_price, unit_fee as fee_at
    unit_fee = fee_at(scenario, closing.step - 1)
    if not closing.trace_enabled:
        raise PhysicalAuditError("physical audit requires transaction trace")
    events = period.physical_transactions
    if type(events) is not list:
        raise PhysicalAuditError("missing physical event stream")
    nf = len(opening.inventory)
    if not all(len(x) == nf for x in (opening.inventory_basis, opening.capital,
                                     opening.capital_basis, closing.inventory,
                                     closing.firm_inventory_basis_cents,
                                     closing.firm_capital, closing.firm_capital_basis_cents)):
        raise PhysicalAuditError("firm dimensions disagree")
    if nf != len(scenario.sectors) * scenario.firms_per_sector:
        raise PhysicalAuditError("scenario firm count differs")
    inventory, inv_basis = list(opening.inventory), list(opening.inventory_basis)
    capital, cap_basis = list(opening.capital), list(opening.capital_basis)
    resource = opening.resource
    if len(opening.prices) != nf:
        raise PhysicalAuditError("opening price list differs from firm count")
    prices=list(opening.prices)
    for event in period.firm_identity_transactions:
        if event["kind"]=="identity_open" and (event["record"]["origin"]=="incorporation" or scenario.monetary_regime=='endogenous_deposit_v1'):
            f=event["record"]["slot"]
            if (event["record"]["origin"]=="incorporation" and scenario.firm_entry_mode!="incorporation_v1") or not 0<=f<nf or any(a[f] for a in (inventory,inv_basis,capital,cap_basis)):
                raise PhysicalAuditError("invalid new firm quote reset")
            prices[f]=entry_price(scenario,prices,f)
    produced = consumed = extracted = regenerated = added = depreciated = 0
    liquidation_inventory = liquidation_capital = liquidation_basis = 0
    prod_sectors = [0] * len(scenario.sectors)
    consumption_sectors = [0] * len(scenario.sectors)
    sales = Counter()
    public_sales=Counter();public_units=[0]*len(scenario.sectors);public_cogs=0;public_investment=public_basis=0
    purchases = Counter()
    input_cash=Counter()
    input_cost=Counter()
    input_quantities=Counter()
    intermediate_cogs=0
    intermediate_cash=0
    manufactured_units={}
    network=None
    if scenario.production_network is not None:
        from civitas.production_network import ProductionNetwork
        network=ProductionNetwork.from_scenario(scenario)
    from civitas.deployment import enabled as deployment_enabled,identity_technique,entry_allowed,recipe as select_recipe,resource_intensity
    from civitas.research_projects import reservations
    deployment=deployment_enabled(scenario)
    if deployment:
        period_ids=[closing.firm_registry.id_at_period(f,closing.step) for f in range(nf)]
        if period_ids!=period.firm_period_ids:raise PhysicalAuditError("technology legal title differs from period identity")
        profiles=[identity_technique(closing,scenario,i,closing.step-1) for i in period_ids]
        _,research_capital=reservations(closing,closing.step-1)
    else:profiles=[None]*nf;research_capital={}
    salvage=Counter()
    salvage_units=Counter()
    salvage_cash=Counter()
    salvage_basis=0
    salvage_pairs=set()
    liquidated=set()
    expenses = Counter()
    from civitas.foreign import import_cost
    import_unit = import_cost(scenario, closing.step - 1)
    imports, exports = Counter(), Counter()
    production_basis_by_firm = Counter()
    consumer_cogs = capital_cogs = depreciation_cogs = 0
    produced_firms = set()
    last_stage = -1
    stage = {"depreciate": 0, "regenerate": 1, "manufacture": 2,
             "consumer_sale": 3, "export_sale":3, "public_purchase":3, "convert_capital": 4, "firm_liquidation": 5,
             "intermediate_use":2,"input_dispatch":2,"input_delivery":2,"input_consume":2,
             "input_arrival":0,"input_spoilage":0,"input_disposal":5,"shipment_disposal":5,
             "environment_regenerate":0,"environment_sink":0,"environment_extract":2,"environment_emit":2,
             "salvage_inventory":5,"salvage_capital":5}
    for i, event in enumerate(events):
        if type(event) is not dict or type(event.get("kind")) is not str:
            raise PhysicalAuditError(f"physical event {i}: invalid schema")
        kind = event["kind"]
        fields = {
            "regenerate": {"kind", "units"},
            "firm_liquidation": {"kind", "firm", "inventory_units",
                                 "capital_units", "inventory_basis_cents",
                                 "capital_basis_cents"},
            **{name:{"kind","commodity","units"} for name in ("environment_regenerate","environment_sink")},
            **{name:{"kind","commodity","units","firm"} for name in ("environment_extract","environment_emit")},
            "input_dispatch":{"kind","shipment_id","supplier","buyer","commodity","units","cash_cents","arrival_step","buyer_legal_id","supplier_legal_id","seller_basis_cents"},
            **{name:{"kind","shipment_id","supplier","buyer","commodity","units","cash_cents","arrival_step","buyer_legal_id","supplier_legal_id"} for name in ("input_arrival","input_delivery","shipment_disposal")},
            **{name:{"kind","buyer","commodity","units","basis_cents"} for name in ("input_spoilage","input_consume","input_disposal")},
            "intermediate_use":{"kind","supplier","buyer","commodity","units","seller_basis_cents","cash_cents"},
            "salvage_inventory":{"kind","seller","buyer","units","seller_basis_cents","cash_cents"},
            "salvage_capital":{"kind","seller","buyer","units","seller_basis_cents","cash_cents"},
            "depreciate": {"kind", "firm", "units", "basis_cents"},
            "manufacture": {"kind", "firm", "units", "resource_units", "basis_cents"},
            "consumer_sale": {"kind", "firm", "household", "units", "basis_cents", "price_cents"},
            "export_sale":{"kind","firm","units","basis_cents","price_cents"},
            "public_purchase":{"kind","firm","order","purpose","units","basis_cents","price_cents"},
            "convert_capital": {"kind", "supplier", "buyer", "units", "basis_cents", "capital_cost_cents", "price_cents"},
        }
        if kind not in fields or set(event) != fields[kind]:
            raise PhysicalAuditError(f"physical event {i}: unknown kind or unexpected fields")
        if stage[kind] < last_stage:
            raise PhysicalAuditError("physical event sequence violates period stage order")
        last_stage = stage[kind]
        def firm(key: str) -> int:
            v = _integer(event, key)
            if v >= nf:
                raise PhysicalAuditError(f"physical event {i}: firm out of bounds")
            return v
        if kind == "firm_liquidation":
            f = firm("firm")
            liquidated.add(f)
            units_inv = _integer(event, "inventory_units")
            units_cap = _integer(event, "capital_units")
            inv_cost = _integer(event, "inventory_basis_cents")
            cap_cost = _integer(event, "capital_basis_cents")
            if (units_inv != inventory[f] or units_cap != capital[f] or
                    inv_cost != inv_basis[f] or cap_cost != cap_basis[f] or
                    not (units_inv or units_cap)):
                raise PhysicalAuditError("liquidation event must dispose of complete firm stocks")
            inventory[f] = 0
            inv_basis[f] = capital[f] = cap_basis[f] = 0
            liquidation_inventory += units_inv
            liquidation_capital += units_cap
            liquidation_basis += inv_cost + cap_cost
            continue
        units = _integer(event, "units", positive=True)
        if kind == "regenerate":
            if resource > MAX_I64 - units:
                raise PhysicalAuditError("resource regeneration overflows signed-int64")
            resource += units
            regenerated += units
            continue
        if kind.startswith("environment_"):
            if opening.environment is None:raise PhysicalAuditError("unexpected environmental event")
            continue
        if kind in {"input_arrival","input_delivery","input_spoilage","input_disposal","shipment_disposal","input_consume"}:
            if opening.logistics is None:
                raise PhysicalAuditError("unexpected buffered title event")
            if kind=="input_consume":
                f=firm("buyer");k=_integer(event,"commodity")
                if produced_firms or k>=len(network.catalog.sector_outputs):
                    raise PhysicalAuditError("late or invalid input consumption")
                input_quantities[(f,network.catalog.sector_outputs[k])]+=units
                input_cost[f]+=_integer(event,"basis_cents")
            continue
        if kind in {"intermediate_use","input_dispatch"}:
            supplier,buyer=firm("supplier"),firm("buyer")
            sec=supplier//scenario.firms_per_sector
            if (network is None or produced_firms or supplier==buyer or
                    (event["commodity"]!=network.catalog.sector_outputs[sec] if kind=="intermediate_use" else event["commodity"]!=sec) or
                    (kind=="input_dispatch")!=(opening.logistics is not None)):
                raise PhysicalAuditError("invalid or late intermediate procurement")
            cents=_integer(event,"cash_cents",positive=True)
            basis=_integer(event,"seller_basis_cents")
            if (units>inventory[supplier] or cents!=units*prices[supplier] or
                    basis!=inv_basis[supplier]*units//inventory[supplier]):
                raise PhysicalAuditError("intermediate cash/title/carrying basis differs")
            inventory[supplier]-=units
            inv_basis[supplier]-=basis
            input_cash[(buyer,supplier,cents)]+=1
            intermediate_cash+=cents
            if kind=='intermediate_use':
                input_cost[buyer]+=cents
                input_quantities[(buyer,event['commodity'])]+=units
            intermediate_cogs+=basis
            continue
        if kind in ("salvage_inventory","salvage_capital"):
            seller,buyer=firm("seller"),firm("buyer")
            asset=kind.removeprefix("salvage_")
            if (not scenario.firm_salvage_enabled or seller==buyer or seller in liquidated or buyer in liquidated
                    or (seller,buyer,asset) in salvage_pairs or units>scenario.salvage_max_units_per_buyer):
                raise PhysicalAuditError("invalid or duplicate salvage title transfer")
            # Identify the legal entity occupying each slot before liquidation.
            if period.firm_period_ids is None or any(period.firm_period_ids[f] is None for f in (seller,buyer)):
                raise PhysicalAuditError("salvage references vacant legal entity slot")
            if seller not in ({e["firm"] for e in period.lifecycle_transactions if e["kind"]=="firm_liquidation"}
                              | {e['firm'] for e in period.metrics.get('firm_liquidation_blocked',[])}):
                raise PhysicalAuditError("salvage seller is not a liquidated estate")
            salvage_pairs.add((seller,buyer,asset))
            if asset=="inventory":
                if seller//scenario.firms_per_sector!=buyer//scenario.firms_per_sector:
                    raise PhysicalAuditError("finished-goods salvage crosses product types")
                stocks,bases=inventory,inv_basis
                reference=prices[seller]
            else:
                if not scenario.capital_enabled:
                    raise PhysicalAuditError("capital salvage requires productive capital")
                stocks,bases=capital,cap_basis
                from civitas.macro_closure import plant_price
                reference=plant_price(scenario,closing.step-1,next(s.price_cents for s in scenario.sectors if s.name==scenario.capital_input_sector))
            price=reference*scenario.salvage_price_bps//10000
            cash=_integer(event,"cash_cents",positive=True)
            removed=_integer(event,"seller_basis_cents")
            if (cash!=price*units or stocks[seller]<units or
                    removed!=bases[seller]*units//stocks[seller]):
                raise PhysicalAuditError("salvage payment or historical cost is inconsistent")
            stocks[seller]-=units; bases[seller]-=removed
            stocks[buyer]+=units; bases[buyer]+=cash
            if any(not 0<=x<=MAX_I64 for x in (stocks[seller],bases[seller],stocks[buyer],bases[buyer])):
                raise PhysicalAuditError("salvage stocks out of range")
            salvage[(asset,buyer,seller,cash)]+=1
            salvage_units[asset]+=units
            salvage_cash[asset]+=cash
            salvage_basis+=removed
            continue
        if kind == "depreciate":
            f = firm("firm")
            basis = _integer(event, "basis_cents")
            if units > capital[f] or basis > cap_basis[f]:
                raise PhysicalAuditError("depreciation exceeds owned stock")
            if basis != cap_basis[f] * units // capital[f]:
                raise PhysicalAuditError("depreciation historical-cost allocation incorrect")
            capital[f] -= units
            cap_basis[f] -= basis
            depreciated += units
            depreciation_cogs += basis
        elif kind == "manufacture":
            f = firm("firm")
            sec = f // scenario.firms_per_sector
            resource_units = _integer(event, "resource_units")
            basis = _integer(event, "basis_cents")
            tech=profiles[f]
            if deployment:
                if not entry_allowed(scenario,f,tech):raise PhysicalAuditError("production before authorized sector entry")
                if tech is not None and units>tech["capacity_units"]:raise PhysicalAuditError("adopted capacity exceeded")
                if scenario.capital_enabled:
                    available=capital[f]-research_capital.get(f,0)
                    if units>max(0,available)*scenario.capital_output_per_unit or tech is not None and available<tech["capital_min_units"]:raise PhysicalAuditError("adopted capital feasibility violated")
            if resource_units != units * resource_intensity(scenario,f,tech):
                raise PhysicalAuditError("manufacturing resource intensity differs from scenario")
            if resource_units > resource:
                raise PhysicalAuditError("manufacture consumes nonexistent resource")
            if f in produced_firms:
                raise PhysicalAuditError("duplicate production event for firm")
            produced_firms.add(f)
            manufactured_units[f]=units
            inventory[f] += units
            inv_basis[f] += basis
            resource -= resource_units
            extracted += resource_units
            produced += units
            prod_sectors[sec] += units
            production_basis_by_firm[f] += basis
            if unit_fee and resource_units:
                expenses[f] += resource_units * unit_fee
            if import_unit and resource_units:
                imports[f] += resource_units * import_unit
        elif kind == "consumer_sale":
            from civitas.macro_closure import basket as consumer_basket
            f = firm("firm")
            h = _integer(event, "household")
            basis = _integer(event, "basis_cents")
            cents = _integer(event, "price_cents", positive=True)
            if units > consumer_basket(scenario) or h >= len(closing.household_cash):
                raise PhysicalAuditError("consumer sale requires one unit and valid household")
            if inventory[f] < units or inv_basis[f] < basis:
                raise PhysicalAuditError("consumer sale exceeds firm stock/cost")
            if basis != inv_basis[f] * units // inventory[f]:
                raise PhysicalAuditError("sale historical-cost allocation incorrect")
            if cents != units * prices[f]:
                raise PhysicalAuditError("sale price differs from period opening quote")
            inventory[f] -= units
            inv_basis[f] -= basis
            consumed += units
            consumption_sectors[f // scenario.firms_per_sector] += units
            consumer_cogs += basis
            sales[(h, f, cents)] += 1
        elif kind == "export_sale":
            f=firm("firm");basis=_integer(event,"basis_cents");cents=_integer(event,"price_cents",positive=True)
            if not units or units>inventory[f] or basis!=inv_basis[f]*units//inventory[f] or cents!=units*prices[f]:
                raise PhysicalAuditError("export stock, cost or quote differs")
            inventory[f]-=units;inv_basis[f]-=basis;exports[f,cents]+=1
        elif kind == "public_purchase":
            f=firm("firm");basis=_integer(event,"basis_cents");cents=_integer(event,"price_cents",positive=True)
            _integer(event,"order")
            if scenario.public_budget is None or units>inventory[f] or not units or basis!=inv_basis[f]*units//inventory[f] or cents!=units*prices[f]:
                raise PhysicalAuditError("public procurement stock, cost or quote differs")
            inventory[f]-=units;inv_basis[f]-=basis
            purpose=event['purpose']
            if purpose=='investment':
                if scenario.sectors[f//scenario.firms_per_sector].name!=scenario.capital_input_sector:raise PhysicalAuditError('public investment wrong commodity')
                public_investment+=units;public_basis+=cents
            elif purpose=='consumption':public_units[f//scenario.firms_per_sector]+=units
            else:raise PhysicalAuditError('unknown public purpose')
            public_cogs+=basis;public_sales[(f,cents,purpose)]+=1
        elif kind == "convert_capital":
            supplier, buyer = firm("supplier"), firm("buyer")
            cost = _integer(event, "basis_cents")
            acquisition = _integer(event, "capital_cost_cents")
            price = _integer(event, "price_cents", positive=True)
            if supplier // scenario.firms_per_sector != next(
                    (j for j,s in enumerate(scenario.sectors) if s.name == scenario.capital_input_sector), -1):
                raise PhysicalAuditError("capital conversion requires capital-input supplier")
            if inventory[supplier] < units or inv_basis[supplier] < cost:
                raise PhysicalAuditError("conversion exceeds seller inventory/cost")
            if cost != inv_basis[supplier] * units // inventory[supplier]:
                raise PhysicalAuditError("capital-goods historical-cost allocation incorrect")
            if price != units * prices[supplier]:
                raise PhysicalAuditError("capital-goods price differs from period opening quote")
            if not scenario.capital_enabled:
                raise PhysicalAuditError("capital conversion requires enabled capital")
            if scenario.cost_basis_accounting_enabled:
                if acquisition != (price if supplier != buyer else cost):
                    raise PhysicalAuditError("capital asset basis contradicts acquisition")
            elif cost or acquisition:
                raise PhysicalAuditError("disabled cost accounting cannot invent asset basis")
            inventory[supplier] -= units
            inv_basis[supplier] -= cost
            capital[buyer] += units
            cap_basis[buyer] += acquisition
            added += units
            if buyer != supplier:
                purchases[(buyer, supplier, price)] += 1
                capital_cogs += cost
        else:
            raise PhysicalAuditError(f"unexpected physical event {i}")
        if any(v < 0 or v > MAX_I64 for v in (resource, inventory[f], inv_basis[f], capital[f], cap_basis[f])):
            raise PhysicalAuditError("replayed stocks overflow or become negative")

    actual = (tuple(map(int, closing.inventory)), tuple(map(int, closing.firm_inventory_basis_cents)),
              tuple(map(int, closing.firm_capital)), tuple(map(int, closing.firm_capital_basis_cents)),
              int(closing.resource))
    reconstructed = (tuple(inventory), tuple(inv_basis), tuple(capital), tuple(cap_basis), resource)
    if actual != reconstructed:
        labels = ("finished-goods inventory", "inventory cost basis", "productive capital",
                  "capital cost basis", "natural resources")
        for label, observed, expected in zip(labels, actual, reconstructed):
            if observed != expected:
                raise PhysicalAuditError(f"{label}: physical event replay disagrees with closing state")

    monetary_sales = Counter((tx["source_id"], tx["destination_id"], tx["cents"])
                             for tx in period.transactions if tx.get("reason") == "sale")
    if public_sales!=Counter((tx["destination_id"],tx["cents"],"consumption" if tx["reason"]=="fiscal_procurement" else "investment") for tx in period.transactions if tx["reason"] in ("fiscal_procurement","fiscal_capital_purchase")):
        raise PhysicalAuditError("public purchases disagree with cash settlement")
    if scenario.public_budget is not None:
        if (period.metrics.get("government_final_consumption_units")!=sum(public_units) or
                period.metrics.get("government_final_consumption_by_sector")!={q.name:public_units[i] for i,q in enumerate(scenario.sectors)} or
                period.metrics.get("firm_public_procurement_cogs_cents")!=public_cogs or
                period.metrics.get("government_public_capital_added_units")!=public_investment or
                closing.public_assets['capital_units']!=opening.public_assets['capital_units']+public_investment or
                closing.public_assets['capital_basis_cents']!=opening.public_assets['capital_basis_cents']+public_basis):
            raise PhysicalAuditError("public consumption or cost metrics differ")
    monetary_capital = Counter((tx["source_id"], tx["destination_id"], tx["cents"])
                               for tx in period.transactions if tx.get("reason") == "capital_purchase")
    monetary_fees = Counter((tx["source_id"], tx["cents"])
                            for tx in period.transactions if tx.get("reason") == "resource_fee")
    monetary_salvage=Counter((tx["reason"].removeprefix("firm_salvage_"),tx["source_id"],tx["destination_id"],tx["cents"])
        for tx in period.transactions if tx.get("reason") in ("firm_salvage_inventory","firm_salvage_capital"))
    monetary_inputs=Counter((tx['source_id'],tx['destination_id'],tx['cents']) for tx in period.transactions if tx.get('reason')=='intermediate_purchase')
    if input_cash!=monetary_inputs:
        raise PhysicalAuditError('intermediate transfers disagree with cash')
    if salvage!=monetary_salvage:
        raise PhysicalAuditError("salvage title transfers disagree with cash settlement")
    if sales != monetary_sales or purchases != monetary_capital:
        raise PhysicalAuditError("physical sales/capital conversions disagree with cash settlement")
    # One extraction fee per producing firm, rather than per individual item.
    fees = {f: cents for f, cents in expenses.items() if cents > 0}
    if Counter({(f, cents): 1 for f, cents in fees.items()}) != monetary_fees:
        raise PhysicalAuditError("resource extraction charges differ from monetary ledger")
    if Counter({(f, cents): 1 for f, cents in imports.items() if cents}) != Counter(
            (tx["source_id"], tx["cents"]) for tx in period.transactions if tx["reason"] == "import_payment"):
        raise PhysicalAuditError("import payments differ from monetary ledger")
    if exports != Counter((tx["destination_id"], tx["cents"]) for tx in period.transactions if tx["reason"] == "export_sale"):
        raise PhysicalAuditError("exports disagree with cash settlement")
    wages = Counter()
    for tx in period.transactions:
        if tx.get("reason") == "wages":
            wages[tx["source_id"]] += tx["cents"]
    if scenario.cost_basis_accounting_enabled:
        for f in range(nf):
            if production_basis_by_firm[f] != (wages[f] + expenses[f] + imports[f] + input_cost[f] if f in produced_firms else 0):
                raise PhysicalAuditError("manufacturing cost basis disagrees with wage and resource expense")
    else:
        if any(x["basis_cents"] for x in events if "basis_cents" in x) or any(
                x["capital_cost_cents"] for x in events if "capital_cost_cents" in x):
            raise PhysicalAuditError("disabled cost basis recorded nonzero book value")
    expected_metrics = {
        "production_units": produced, "consumption_units": consumed,
        "resource_extracted": extracted, "resource_regenerated": regenerated,
        "resource_stock": resource, "capital_added_units": added,
        "capital_depreciated_units": depreciated,
        "capital_stock_units": sum(capital),

        "firm_inventory_historical_cost_cents": sum(inv_basis),
        "firm_capital_historical_cost_cents": sum(cap_basis),
        "firm_consumer_cogs_cents": consumer_cogs,
        "firm_capital_goods_cogs_cents": capital_cogs,
        "firm_book_depreciation_cents": depreciation_cogs,
        "firm_resource_input_fees_cents": sum(expenses.values()),
        "firm_uncapitalized_labor_cost_cents": (
            sum(wages[f] for f in range(nf) if f not in produced_firms)
            if scenario.cost_basis_accounting_enabled else 0),
        "capital_investment_goods_value_cents": sum(
            event["price_cents"] for event in events if event["kind"] == "convert_capital"),
    }
    if network is not None:
        required=Counter()
        for f in range(nf):
            output=manufactured_units.get(f,0)
            recipe=select_recipe(scenario,network,f,profiles[f])
            if output>recipe.capacity_units:
                raise PhysicalAuditError("output exceeds recipe capacity")
            for inp in recipe.inputs:
                n=(output*inp.numerator+inp.denominator-1)//inp.denominator
                if n: required[(f,inp.commodity)]=n
        if required!=input_quantities:
            raise PhysicalAuditError("recipe inputs do not reconcile produced output")
        for key,value in {"intermediate_purchases_cents":intermediate_cash,
                           "intermediate_seller_cogs_cents":intermediate_cogs}.items():
            if period.metrics.get(key)!=value:raise PhysicalAuditError("intermediate accounting metric differs")
        used={cid:sum(v for (f,k),v in input_quantities.items() if k==cid) for cid in network.catalog.sector_outputs}
        if period.metrics.get("intermediate_inputs_used")!=used:
            raise PhysicalAuditError("intermediate physical metric differs")
    if scenario.firm_salvage_enabled:
        expected_metrics.update({
            "firm_salvage_inventory_units":salvage_units["inventory"],
            "firm_salvage_capital_units":salvage_units["capital"],
            "firm_salvage_inventory_sales_cents":salvage_cash["inventory"],
            "firm_salvage_capital_sales_cents":salvage_cash["capital"],
            "firm_salvage_basis_sold_cents":salvage_basis,
            "firm_salvage_realized_gain_cents":sum(salvage_cash.values())-salvage_basis,
        })
    if scenario.firm_lifecycle_enabled:
        expected_metrics.update({
            "firm_liquidation_inventory_units": liquidation_inventory,
            "firm_liquidation_capital_units": liquidation_capital,
            "firm_liquidation_basis_cents": liquidation_basis,
        })
    elif liquidation_inventory or liquidation_capital or liquidation_basis:
        raise PhysicalAuditError("non-lifecycle scenario recorded a liquidation")
    for key, value in expected_metrics.items():
        if type(period.metrics.get(key)) is not int or period.metrics[key] != value:
            raise PhysicalAuditError(f"physical metric {key} differs from replay")
    for j, sec in enumerate(scenario.sectors):
        if (period.metrics["production_by_sector"].get(sec.name) != prod_sectors[j] or
                period.metrics["consumption_by_sector"].get(sec.name) != consumption_sectors[j]):
            raise PhysicalAuditError("sector production/consumption differs from replay")
    if opening.environment is not None:
        from civitas.environment_audit import audit_environment
        audit_environment(opening.environment,closing,period,scenario)
    if opening.logistics is not None:
        from civitas.logistics_audit import audit_logistics
        audit_logistics(opening.logistics,closing,period,scenario)
    if scenario.commodity_catalog is not None:
        from civitas.commodity_audit import audit_commodity_balances
        audit_commodity_balances(opening,closing,period,scenario)
    return PhysicalReport(len(events), produced, consumed, extracted, regenerated, added,
                          depreciated, sum(inv_basis), sum(cap_basis))
