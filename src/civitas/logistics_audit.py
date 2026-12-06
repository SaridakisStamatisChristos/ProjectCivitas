"""Independent replay of paid input-title location, consumption and losses."""
from collections import Counter
from copy import deepcopy

KINDS={"input_dispatch","input_arrival","input_delivery","input_spoilage","input_consume","input_disposal","shipment_disposal"}

class LogisticsAuditError(AssertionError):pass

def require(condition,message):
    if not condition:raise LogisticsAuditError(message)

class Replay:
    def __init__(self,opening,scenario,step,period):
        self.data=deepcopy(opening)
        self.cfg=scenario.production_network["logistics"]
        self.step=step
        self.period=period
        self.dispatched=Counter()
        self.consumed=Counter()
        self.consumed_basis=Counter()
        self.spoil_basis=0
        self.disposal_basis=0
        self.spoiled=set()
        self.closing_slots=set()
        self.period_ids=period.firm_period_ids

    def owned_basis(self,f):
        return sum(self.data["basis"][f])+sum(x["cash_cents"] for x in self.data["shipments"] if x["buyer"]==f)

    def pending_units(self,f,k):
        return sum(x["units"] for x in self.data["shipments"] if x["buyer"]==f and x["commodity"]==k)

    def apply(self,e):
        kind=e["kind"]
        if kind not in KINDS:return
        d=self.data;f,k=e["buyer"],e["commodity"];units=e["units"]
        require(type(f) is int and 0<=f<len(d["stock"]) and type(k) is int and 0<=k<len(d["wasted"])
                and type(units) is int and units>0,"invalid input title or quantity")
        stocks,bases=d["stock"],d["basis"]
        if kind=="input_dispatch":
            x={k:v for k,v in e.items() if k not in ("kind","seller_basis_cents")}
            require(x["shipment_id"]==d["next_id"] and x["arrival_step"]==self.step+self.cfg["lead_periods"],
                    "shipment identity or arrival differs")
            if self.period_ids is not None:
                require(x["buyer_legal_id"]==self.period_ids[f] and x["supplier_legal_id"]==self.period_ids[x["supplier"]]
                        and self.period_ids[f] is not None and self.period_ids[x["supplier"]] is not None,"shipment legal title differs")
            else:require(x["buyer_legal_id"] is None and x["supplier_legal_id"] is None,"unexpected legal title")
            self.dispatched[f,k]+=units
            require(self.dispatched[f,k]<=self.cfg["transport_capacity"] and
                    stocks[f][k]+self.pending_units(f,k)+units<=self.cfg["storage_capacity"],"logistics capacity violated")
            d["next_id"]+=1;d["shipments"].append(x)
        elif kind in {"input_arrival","input_delivery","shipment_disposal"}:
            x={k:v for k,v in e.items() if k!="kind"}
            require(x in d["shipments"],"delivery/disposal without unique pending title")
            d["shipments"].remove(x)
            if kind=="shipment_disposal":
                require(f in self.closing_slots,"disposal without estate")
                d["wasted"][k]+=units;self.disposal_basis+=x["cash_cents"]
            else:
                require(x["arrival_step"]==self.step and
                        ((kind=="input_delivery")== (self.cfg["lead_periods"]==0)),"delivery at wrong time")
                stocks[f][k]+=units;bases[f][k]+=x["cash_cents"]
        else:
            require(units<=stocks[f][k] and e["basis_cents"]==bases[f][k]*units//stocks[f][k],
                    "input withdrawal exceeds stock or carrying cost")
            if kind=="input_spoilage":
                require((f,k) not in self.spoiled and units==stocks[f][k]*self.cfg["spoilage_bps"]//10000,
                        "spoilage rule differs")
                self.spoiled.add((f,k));d["wasted"][k]+=units;self.spoil_basis+=e["basis_cents"]
            elif kind=="input_disposal":
                require(f in self.closing_slots and units==stocks[f][k],"incomplete estate input disposal")
                d["wasted"][k]+=units;self.disposal_basis+=e["basis_cents"]
            else:
                self.consumed[f,k]+=units;self.consumed_basis[f]+=e["basis_cents"]
            stocks[f][k]-=units;bases[f][k]-=e["basis_cents"]

def audit_logistics(opening,closing,period,scenario):
    replay=Replay(opening,scenario,period.metrics["step"]-1,period)
    replay.closing_slots={e["firm"] for e in period.lifecycle_transactions if e["kind"]=="firm_liquidation"}
    # Independently determine all mandatory opening arrivals and spoilage.
    due=[x for x in opening["shipments"] if x["arrival_step"]==replay.step]
    actual_due=[{k:v for k,v in e.items() if k!="kind"} for e in period.physical_transactions if e["kind"]=="input_arrival"]
    require(actual_due==due,"missing, extra or reordered opening delivery")
    initial=deepcopy(opening["stock"])
    for x in due:initial[x["buyer"]][x["commodity"]]+=x["units"]
    expected={(f,k):n*replay.cfg["spoilage_bps"]//10000 for f,row in enumerate(initial) for k,n in enumerate(row) if n*replay.cfg["spoilage_bps"]//10000}
    actual={(e["buyer"],e["commodity"]):e["units"] for e in period.physical_transactions if e["kind"]=="input_spoilage"}
    require(actual==expected,"mandatory spoilage differs")
    for e in period.physical_transactions:replay.apply(e)
    require(replay.data==closing.logistics.to_dict(),"logistics closing state differs from title replay")
    metrics={"input_owned_basis_cents":sum(replay.owned_basis(f) for f in range(len(replay.data["stock"]))),
             "input_spoilage_basis_cents":replay.spoil_basis,"input_liquidation_basis_cents":replay.disposal_basis,
             "pending_shipments":len(replay.data["shipments"]),
             "input_waste_cumulative":dict(zip(scenario.commodity_catalog["sector_outputs"],replay.data["wasted"],strict=True))}
    require(all(period.metrics.get(k)==v for k,v in metrics.items()),"logistics metric differs")
    return replay
