"""Directed regional exchange with a common currency and audited actual settlements."""
from collections import Counter
from civitas.governance import identifier
CHANNELS=("trade","migration","knowledge")
def validate_config(raw,c):
    if c.demography is None or c.geography is None or not c.transaction_trace or c.market_regions<2:
        raise ValueError("societies require demographic geography, multiple regions and transaction traces")
    if type(raw) is not dict or set(raw)!={"version","routes","shocks"} or type(raw["version"]) is not int or raw["version"]!=1:
        raise ValueError("invalid society exchange configuration")
    if type(raw["routes"]) is not dict or set(raw["routes"])!=set(CHANNELS):raise ValueError("explicit exchange channels required")
    def endpoint(i):return type(i) is int and 0<=i<c.market_regions
    for channel,rows in raw["routes"].items():
        if type(rows) is not list or len(rows)>100000:raise ValueError("invalid exchange routes")
        seen=set()
        for row in rows:
            if type(row) is not list or len(row)!=2 or not all(endpoint(i) for i in row) or row[0]==row[1] or tuple(row) in seen:raise ValueError("invalid or duplicate directed exchange route")
            seen.add(tuple(row))
    shocks=raw["shocks"];seen=set();intervals={}
    if type(shocks) is not list or len(shocks)>1000:raise ValueError("invalid exchange shocks")
    for x in shocks:
        if type(x) is not dict or set(x)!={"id","channel","origin","destination","start","end","allowed"}:raise ValueError("invalid exchange shock fields")
        key=identifier(x["id"])
        if key in seen:raise ValueError("duplicate exchange shock")
        seen.add(key)
        if x["channel"] not in CHANNELS or not endpoint(x["origin"]) or not endpoint(x["destination"]) or x["origin"]==x["destination"] or type(x["allowed"]) is not bool or type(x["start"]) is not int or type(x["end"]) is not int or not 0<=x["start"]<x["end"]<=2**63-1:raise ValueError("invalid exchange shock")
        route=(x["channel"],x["origin"],x["destination"])
        for start,end in intervals.setdefault(route,[]):
            if x["start"]<end and start<x["end"]:raise ValueError("overlapping exchange shocks")
        intervals[route].append((x["start"],x["end"]))

def allowed(c,channel,origin,destination,step):
    if c.societies is None or origin==destination:return True
    for x in c.societies["shocks"]:
        if x["channel"]==channel and x["origin"]==origin and x["destination"]==destination and x["start"]<=step<x["end"]:return x["allowed"]
    return [int(origin),int(destination)] in c.societies["routes"][channel]

def firm_region(c,f):return int(f)%c.firms_per_sector%c.market_regions
def firm_trade(c,seller,buyer,step):return allowed(c,"trade",firm_region(c,seller),firm_region(c,buyer),step)

def knowledge_origin(s,c,name):
    from civitas.adoption import known_origin
    ident=known_origin(s,name)
    if ident is None:return None
    return firm_region(c,s.firm_registry.records[ident].slot)

def knowledge_allowed(s,c,name,slot,step):
    if c.societies is None:return True
    origin=knowledge_origin(s,c,name)
    # Exogenous releases are explicitly globally available; endogenous knowledge has an inventor region.
    return origin is None or allowed(c,"knowledge",origin,firm_region(c,slot),step)

def settle(s,c,p):
    """Derive regional merchandise settlements from physical titles and independently match cash."""
    step=s.step-1;rows=[];expected=Counter();actual=Counter();net=[0]*c.market_regions
    def add(kind,seller,buyer,account,units,cents,commodity,reason):
        origin=firm_region(c,seller);destination=int(s.demography.regions[buyer]) if account=="household" else firm_region(c,buyer)
        if account=="firm" and buyer==seller:return
        expected[(reason,account,buyer,seller,cents)]+=1
        if origin==destination:return
        if not allowed(c,"trade",origin,destination,step):raise AssertionError("prohibited cross-region title transfer")
        net[origin]+=cents;net[destination]-=cents
        rows.append(dict(kind=kind,at_step=step,origin=origin,destination=destination,seller=int(seller),buyer=int(buyer),buyer_account=account,commodity=commodity,units=int(units),cents=int(cents)))
    for e in p.physical_transactions:
        k=e["kind"]
        if k=="consumer_sale":add(k,e["firm"],e["household"],"household",e["units"],e["price_cents"],c.sectors[e["firm"]//c.firms_per_sector].name,"sale")
        elif k in ("intermediate_use","input_dispatch"):
            add(k,e["supplier"],e["buyer"],"firm",e["units"],e["cash_cents"],c.sectors[e["supplier"]//c.firms_per_sector].name,"intermediate_purchase")
        elif k=="convert_capital":add(k,e["supplier"],e["buyer"],"firm",e["units"],e["price_cents"],c.capital_input_sector,"capital_purchase")
        elif k in ("salvage_inventory","salvage_capital"):
            commodity="capital_stock" if k=="salvage_capital" else c.sectors[e["seller"]//c.firms_per_sector].name
            add(k,e["seller"],e["buyer"],"firm",e["units"],e["cash_cents"],commodity,"firm_"+k)
    reasons={"sale","intermediate_purchase","capital_purchase","firm_salvage_inventory","firm_salvage_capital"}
    for tx in p.transactions:
        if tx["reason"] in reasons:
            if tx["destination"]!="firm":raise AssertionError("invalid merchandise payee")
            actual[(tx["reason"],tx["source"],tx["source_id"],tx["destination_id"],tx["cents"])]+=1
    if actual!=expected:raise AssertionError("regional merchandise settlement differs from money ledger")
    trade=list(rows)
    for x in c.societies["shocks"]:
        if step in (x["start"],x["end"]):rows.append(dict(kind="route_shock",at_step=step,id=x["id"],channel=x["channel"],origin=x["origin"],destination=x["destination"],allowed=allowed(c,x["channel"],x["origin"],x["destination"],step)))
    migrants=0;licenses=0;exchanges=0
    for e in p.migration_transactions:
        if e["status"]=="moved":
            if not allowed(c,"migration",e["origin"],e["destination"],step):raise AssertionError("prohibited migration")
            migrants+=e["people"];rows.append(dict(kind="migration",at_step=step,origin=e["origin"],destination=e["destination"],household=e["household"],people=e["people"],cents=e["cents"],resource_units=e["resource_units"]))
    for e in p.technology_transactions:
        if e["kind"]!="adoption_start" or e["status"]!="pending":continue
        origin=knowledge_origin(s,c,e["technique"]);destination=firm_region(c,e["slot"])
        if origin is not None and origin!=destination:
            if not allowed(c,"knowledge",origin,destination,step):raise AssertionError("prohibited knowledge exchange")
            exchanges+=1;licenses+=e["license_cents"]
            rows.append(dict(kind="knowledge",at_step=step,origin=origin,destination=destination,technique=e["technique"],firm_id=e["firm_id"],cents=e["license_cents"]))
    if sum(net) or s.total_money()!=s.initial_total_money:raise AssertionError("regional consolidation failed")
    quantities=Counter()
    for e in trade:quantities[e["commodity"]]+=e["units"]
    return rows,dict(cross_region_trade_cents=sum(e["cents"] for e in trade),cross_region_trade_count=len(trade),cross_region_trade_units=dict(sorted(quantities.items())),regional_trade_net_cents={str(i):v for i,v in enumerate(net)},cross_region_migrants=migrants,cross_region_knowledge_exchanges=exchanges,cross_region_license_cents=licenses)
