"""Bounded opt-in new incorporation funded by existing household cash."""
from __future__ import annotations

def subscription_plan(cash, *, total_cents:int, owner_count:int, reserve_cents:int)->tuple[tuple[int,int],...]:
    """Select investors by spendable cash descending, then household ID.

    All subscribers receive one equal share; integer remainder cents are
    assigned to the highest-ranked subscribers. If fewer can pay, no entry.
    Return canonical household-ID order, never mutate cash during selection.
    """
    if any(type(x) is not int for x in (total_cents,owner_count,reserve_cents)) or owner_count<1 or total_cents<owner_count or reserve_cents<0:
        raise ValueError("invalid fully funded incorporation parameters")
    if len(cash)<owner_count:
        return ()
    ranked=sorted(((max(0,int(v)-reserve_cents),h) for h,v in enumerate(cash)),
                  key=lambda p:(-p[0],p[1]))
    q,r=divmod(total_cents,owner_count)
    selected=[]
    for i,(available,h) in enumerate(ranked[:owner_count]):
        amount=q+int(i<r)
        if available<amount:
            return ()
        selected.append((h,amount))
    return tuple(sorted(selected))
