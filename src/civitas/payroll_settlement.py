"""Reserve-aware hiring preflight. A funded wage is a settled wage.

Select workers in existing skill/eligibility order. A remote-bank worker may
be skipped if the firm has deposits but lacks settlement reserves; local
workers remain eligible. The actual payroll still uses the original ledger.
"""
from collections import defaultdict
import numpy as np
from civitas.numeric import I64_MAX


def affordable_workers(state, firm, ranked, limit, wage):
    bridge=state.deposit_bridge
    if bridge is None or bridge.network is None or not wage:
        return ranked[:limit]
    local=bridge.deposit_adapter(bridge._checked_deposit(state,'firm',firm)).bank
    reserves=bridge.network.reserve_balances()
    credits=defaultdict(int)
    selected=[]
    banks={}
    for agent in ranked:
        if len(selected)>=limit:break
        h=int(state.household_of_agent[agent])
        if int(state.household_cash[h])+credits[h]>I64_MAX-wage:continue
        if h not in banks:banks[h]=bridge.deposit_adapter(bridge._checked_deposit(state,'household',h)).bank
        remote=banks[h]
        if remote!=local:
            if reserves[local]<wage or reserves[remote]>I64_MAX-wage:continue
            reserves[local]-=wage;reserves[remote]+=wage
        credits[h]+=wage
        selected.append(agent)
    # All mutations above were on detached state. Preserve NumPy dtype.
    return np.asarray(selected,dtype=ranked.dtype)
