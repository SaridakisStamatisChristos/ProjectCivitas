"""Independent interbank funding lifecycle and reserve decision oracle."""
from fractions import Fraction


def require(ok,message):
    if not ok:raise AssertionError(message)


def net_book(funding,bank):
    rows=funding["contracts"].values() if funding is not None else ()
    return {"interbank_assets":sum(x["principal"] for x in rows if x["lender"]==bank),
            "interbank_liabilities":sum(x["principal"] for x in rows if x["borrower"]==bank),
            "interbank_interest_assets":sum(x["interest"] for x in rows if x["lender"]==bank),
            "interbank_interest_liabilities":sum(x["interest"] for x in rows if x["borrower"]==bank)}


def net_value(funding,bank):
    row=net_book(funding,bank)
    return row["interbank_assets"]-row["interbank_liabilities"]+row["interbank_interest_assets"]-row["interbank_interest_liabilities"]


def audit_funding(replay,contracts,period):
    policy=replay.scenario.deposit_funding
    events=[e for e in period.bank_transactions if e["kind"] in ("funding_open","funding_accrual","funding_payment")]
    if policy is None:
        require(not events and replay.funding is None,"unexpected funding policy/events")
        return
    step=replay.opening_book.step
    data=replay.funding;rows=data["contracts"]
    cursor=0
    def take(expected,zero=False):
        nonlocal cursor
        require(cursor<len(events),"missing funding event")
        e=events[cursor];cursor+=1
        seq=e.get("sequence")
        require(seq is None if zero else type(seq) is int and seq>=0,"invalid funding journal sequence")
        require(e=={**expected,"sequence":seq},"funding event differs from independent schedule")
    def transfer(a,b,n):
        require(replay.reserve[a]>=n,"unfunded reserve transfer")
        replay.reserve[a]-=n;replay.reserve[b]+=n
    for ident,row in sorted(list(rows.items())):
        require(row["last_step"]==step-1 and step>row["opened"],"funding schedule chronology mismatch")
        interest=Fraction(row["principal"]*row["rate"]+row["carry"],10000)
        n=int(interest);carry=int((interest-n)*10000)
        take({"kind":"funding_accrual","id":ident,"cents":n,"carry":carry},zero=not n)
        row["interest"]+=n;row["carry"]=carry;row["last_step"]=step
        a,b=row["borrower"],row["lender"]
        paid=min(row["interest"],replay.reserve[a])
        if paid:
            take({"kind":"funding_payment","id":ident,"component":"interest","cents":paid})
            transfer(a,b,paid);row["interest"]-=paid
        if step>=row["maturity"] and not row["interest"]:
            paid=min(row["principal"],replay.reserve[a])
            if paid:
                take({"kind":"funding_payment","id":ident,"component":"principal","cents":paid})
                transfer(a,b,paid);row["principal"]-=paid
                if not row["principal"]:del rows[ident]
    pending={o["id"]:o for o in replay.opening_book.deposit_queue}
    for e in period.bank_transactions:
        if e["kind"]=="payment_submitted":pending[e["order"]["id"]]=e["order"]
        elif e["kind"]=="payment_attempt" and e["status"]=="settled":del pending[e["id"]]
    outgoing={b:0 for b in replay.rows}
    for o in pending.values():outgoing[replay.bank_for("household",int(o["source"].split(":")[1]))]+=o["amount"]
    raw=replay.scenario.deposit_prudential
    buffer=raw["reserve_buffer_minor"] if raw else 0
    ratio=replay.raw["reserve_bps"];capital=replay.raw["capital_bps"]
    concentration=raw["concentration_equity_bps"] if raw else None
    firm={b:[x for x in contracts if replay.lender_for(x[1])==b] for b in replay.rows}
    def equity(b):
        return replay.reserve[b]-replay.local[b]+sum(x[2]+x[9]-replay.allowances.get(x[5],0) for x in firm[b])+net_value(data,b)-replay.facility_debt(b)+replay.bill_assets(b)
    def liquidity(b):
        return replay.reserve[b]-(-(-replay.local[b]*ratio//10000)+buffer+outgoing[b])
    surplus=[b for b in sorted(replay.rows) if liquidity(b)>0]
    shortage=[b for b in sorted(replay.rows) if liquidity(b)<0]
    for borrower in shortage:
        for lender in surplus:
            outstanding=sum(x["principal"] for x in rows.values() if x["borrower"]==borrower)
            request=min(max(0,-liquidity(borrower)),max(0,policy["max_outstanding_minor"]-outstanding),max(0,liquidity(lender)))
            if not request or min(equity(lender),equity(borrower))<=0:continue
            own=sum(x["principal"] for x in rows.values() if x["lender"]==lender and x["borrower"]==borrower)
            weighted=sum(x[2]*replay._weight(x[1]) for x in firm[lender])+sum(x["principal"]*10000 for x in rows.values() if x["lender"]==lender)
            capital_bound=(Fraction(equity(lender)*100000000,capital)-weighted)//10000 if capital else 2**63-1
            conc_bound=equity(lender)*concentration//10000-own if concentration is not None else 2**63-1
            grant=max(0,min(request,capital_bound,conc_bound,replay.scenario.credit_max_principal_per_firm_cents-own))
            if not grant:continue
            ident=f"funding:{data['next_id']}";maturity=step+policy["term_periods"]
            take({"kind":"funding_open","id":ident,"lender":lender,"borrower":borrower,"cents":grant,
                  "maturity":maturity,"rate":policy["rate_bps"]})
            transfer(lender,borrower,grant)
            rows[ident]={"lender":lender,"borrower":borrower,"principal":grant,"interest":0,
                         "rate":policy["rate_bps"],"opened":step,"maturity":maturity,"carry":0,"last_step":step}
            data["next_id"]+=1
    require(cursor==len(events),"unexpected funding decisions")


def audit_funding_close(replay,closing,period):
    data=replay.funding
    if data is None:return
    require(data==closing.deposit_bridge.funding_book(),"interbank contract/carry registry differs")
    rows=data["contracts"].values();events=period.bank_transactions;step=replay.opening_book.step
    expected={"bank_interbank_principal_cents":sum(x["principal"] for x in rows),
              "bank_interbank_interest_cents":sum(x["interest"] for x in rows),
              "bank_interbank_delinquent_principal_cents":sum(x["principal"] for x in rows if step>=x["maturity"]),
              "bank_interbank_funding_cents":sum(e["cents"] for e in events if e["kind"]=="funding_open"),
              "bank_interbank_repayment_cents":sum(e["cents"] for e in events if e["kind"]=="funding_payment"),
              "bank_interbank_interest_accrued_cents":sum(e["cents"] for e in events if e["kind"]=="funding_accrual"),
              "bank_interbank_writeoffs_cents":sum(sum(e["junior_debt"].values()) for e in events if e["kind"]=="bank_resolution")}
    require(all(period.metrics.get(k)==v for k,v in expected.items()),"interbank funding metrics differ")
