"""Independent per-commodity stock and source/sink replay, without catalog.snapshot."""
from collections import Counter

class CommodityAuditError(AssertionError):pass

def audit_commodity_balances(opening,closing,period,c):
    config=c.commodity_catalog
    outputs=config["sector_outputs"];primary=config["resource"];capital=config["capital"]
    ids=[x["id"] for x in config["commodities"]]
    nf=c.firms_per_sector
    def totals(finished,machines,resource,logistics,environment):
        result={cid:0 for cid in ids}
        for f,units in enumerate(finished):result[outputs[f//nf]]+=int(units)
        result[capital]=sum(map(int,machines));result[primary]=int(resource)
        if logistics:
            for row in logistics["stock"]:
                for k,units in enumerate(row):result[outputs[k]]+=units
            for shipment in logistics["shipments"]:result[outputs[shipment["commodity"]]]+=shipment["units"]
        if environment:result.update(environment["stocks"])
        return result
    initial=totals(opening.inventory,opening.capital,opening.resource,opening.logistics,opening.environment)
    final=totals(closing.inventory,closing.firm_capital,closing.resource,
        closing.logistics.to_dict() if closing.logistics is not None else None,
        closing.environment.to_dict() if closing.environment is not None else None)
    initial[capital]+=(opening.public_assets or {}).get("capital_units",0)
    final[capital]+=(closing.public_assets or {}).get("capital_units",0)
    changes=Counter()
    for e in period.physical_transactions:
        kind=e["kind"]
        if kind=="manufacture":
            changes[outputs[e["firm"]//nf]]+=e["units"];changes[primary]-=e["resource_units"]
        elif kind=="regenerate":changes[primary]+=e["units"]
        elif kind in ("consumer_sale","public_purchase","export_sale"):
            changes[outputs[e["firm"]//nf]]-=e["units"]
            if kind=="public_purchase" and e["purpose"]=="investment":changes[capital]+=e["units"]
        elif kind=="convert_capital":
            changes[outputs[e["supplier"]//nf]]-=e["units"];changes[capital]+=e["units"]
        elif kind=="depreciate":changes[capital]-=e["units"]
        elif kind=="firm_liquidation":
            changes[outputs[e["firm"]//nf]]-=e["inventory_units"];changes[capital]-=e["capital_units"]
        elif kind=="intermediate_use":changes[e["commodity"]]-=e["units"]
        elif kind in {"input_consume","input_spoilage","input_disposal","shipment_disposal"}:
            changes[outputs[e["commodity"]]]-=e["units"]
        elif kind in {"environment_extract","environment_sink"}:changes[e["commodity"]]-=e["units"]
        elif kind in {"environment_regenerate","environment_emit"}:changes[e["commodity"]]+=e["units"]
        elif kind not in {"salvage_inventory","salvage_capital","input_dispatch","input_arrival","input_delivery"}:
            raise CommodityAuditError("unrecognized commodity flow")
    differences={cid:initial[cid]+changes[cid]-final[cid] for cid in ids}
    if any(differences.values()):raise CommodityAuditError(f"commodity conservation violated: {differences}")
    expected={"commodity_opening_balances":initial,"commodity_closing_balances":final,
              "commodity_discrepancies":differences,
              "commodity_units":{x["id"]:x["unit"] for x in config["commodities"]}}
    if any(period.metrics.get(key)!=value for key,value in expected.items()):
        raise CommodityAuditError("reported commodity balances differ from event replay")
    return differences
