"""Independent environmental accounting replay and recipe-flow oracle."""
from copy import deepcopy
from collections import Counter

KINDS={"environment_regenerate","environment_extract","environment_emit","environment_sink"}
class EnvironmentalAuditError(AssertionError):pass

def audit_environment(opening,closing,period,c):
    def require(ok,message):
        if not ok:raise EnvironmentalAuditError(message)
    raw=c.production_network["environment"]
    data=deepcopy(opening);stocks=data["stocks"]
    resources={r["commodity"]:r for r in raw["resources"]}
    emissions={r["commodity"]:r for r in raw["emissions"]}
    expected=Counter()
    for cid,r in resources.items():
        n=stocks[cid];cap=r["capacity"];rate=r["rate_bps"]
        if r["renewal"]=="linear":gain=cap*rate//10000
        elif r["renewal"]=="logistic":gain=n*rate*(cap-n)//(10000*cap) if cap else 0
        else:gain=0
        gain=min(gain,cap-n)
        if gain:expected["environment_regenerate",cid,None]=gain
    for cid,r in emissions.items():
        sink=stocks[cid]*r["rate_bps"]//10000 if r["renewal"]=="fractional_sink" else 0
        if sink:expected["environment_sink",cid,None]=sink
    rules={r["output"]:r for r in raw["requirements"]}
    for e in period.physical_transactions:
        if e["kind"]!="manufacture":continue
        f=e["firm"];n=e["units"];recipe=rules[c.commodity_catalog["sector_outputs"][f//c.firms_per_sector]]
        for kind,group in [("environment_extract","inputs"),("environment_emit","emissions")]:
            for z in recipe[group]:
                q,r=divmod(n*z["numerator"],z["denominator"]);units=q+int(bool(r))
                if units:expected[kind,z["commodity"],f]=units
    observed=Counter();flows={k:Counter() for k in KINDS}
    for e in period.physical_transactions:
        kind=e["kind"]
        if kind not in KINDS:continue
        cid=e["commodity"];n=e["units"];f=e.get("firm")
        key=(kind,cid,f)
        require(key in expected and key not in observed and type(n) is int and n>0,
                "unexpected or duplicate environmental flow")
        observed[key]=n;flows[kind][cid]+=n
        if kind=="environment_regenerate":field="regenerated";sign=1
        elif kind=="environment_extract":field="extracted";sign=-1
        elif kind=="environment_emit":field="emitted";sign=1
        else:field="sunk";sign=-1
        stocks[cid]+=sign*n;data[field][cid]+=n
        r=(resources|emissions)[cid]
        require(0<=stocks[cid]<=r["capacity"],"environment stock out of bounds")
    require(observed==expected,"environment recipe, source or sink flow differs")
    for cid,r in resources.items():require(flows["environment_extract"][cid]<=r["flow_limit"],"extraction cap exceeded")
    for cid,r in emissions.items():require(flows["environment_emit"][cid]<=r["flow_limit"],"emission cap exceeded")
    require(data==closing.environment.to_dict(),"environment closing state differs")
    metrics={"environment_stocks":stocks,"environment_extracted":dict((cid,flows["environment_extract"][cid]) for cid in resources),
             "environment_regenerated":dict((cid,flows["environment_regenerate"][cid]) for cid in resources),
             "environment_emitted":dict((cid,flows["environment_emit"][cid]) for cid in emissions),
             "environment_sunk":dict((cid,flows["environment_sink"][cid]) for cid in emissions),
             "environment_discrepancies":{cid:0 for cid in stocks}}
    require(all(period.metrics.get(k)==v for k,v in metrics.items()),"environment metric differs")
