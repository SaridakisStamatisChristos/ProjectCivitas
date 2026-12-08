"""Independent replay of optional deferred own-account savings instructions."""
from fractions import Fraction
from civitas.numeric import I64_MAX


def require(ok,message):
    if not ok:raise AssertionError(message)


def audit_queue(book,scenario,closing,period):
    """Derive submissions from actual cash traces, independently replay clearing."""
    events=[e for e in period.bank_transactions if e["kind"] not in ("loan_provision","bank_resolution","funded_deposit_protection","funding_open","funding_accrual","funding_payment")]
    require(events and events[0]["kind"]=="savings_queue_begin","missing savings queue boundary")
    offset=events[0]["transfer_offset"]
    require(type(offset) is int and 0<=offset<=len(period.transactions),"invalid savings queue boundary")
    cash=list(book.household_cash);savings=list(book.household_savings)
    income=[0]*len(cash)
    reserves={b:r["reserves"] for b,r in book.deposit_banks.items()}
    count=scenario.deposit_bank_count;floor=scenario.household_liquidity_floor_cents
    def bank(k,i):return f"bank:{0 if k=='government' else (i+int(k=='savings'))%count}"
    for tx in period.transactions[:offset]:
        n=tx["cents"];source=tx["source"];dest=tx["destination"]
        i,j=tx["source_id"],tx["destination_id"];reason=tx["reason"]
        require(reason!="savings_deposit","savings transfer precedes queue boundary")
        if source=="household":cash[i]-=n
        elif source=="savings":savings[i]-=n
        if dest=="household":cash[j]+=n
        elif dest=="savings":savings[j]+=n
        if (reason in ("wages","fiscal_public_wages","fiscal_unemployment_benefit","transfer","dividend") or scenario.portfolio_policy is not None and reason=="fiscal_transfer") and dest=="household":income[j]+=n
        if reason in ("wage_tax","fiscal_social_contribution") and source=="household":income[i]-=n
        if "bank" not in (source,dest):
            a,b=bank(source,i),bank(dest,j)
            if a!=b:reserves[a]-=n;reserves[b]+=n
        elif scenario.deposit_cross_bank_credit and reason=="bank_loan_origination":
            a,b=f"bank:{(j+1)%count}",bank("firm",j)
            require(reserves[a]>=n,"unfunded remote credit")
            reserves[a]-=n;reserves[b]+=n
        elif scenario.deposit_cross_bank_credit and reason in ("bank_loan_repayment","bank_interest_payment"):
            a,b=bank("firm",i),f"bank:{(i+1)%count}"
            require(reserves[a]>=n,"unfunded remote loan service")
            reserves[a]-=n;reserves[b]+=n
    pending={o["id"]:dict(o) for o in book.deposit_queue}
    blocked_sources={o["source"] for o in pending.values()}
    require(len(blocked_sources)==len(pending),"duplicate opening household instruction")
    expected=[{"kind":"savings_queue_begin","transfer_offset":offset}]
    rate=Fraction(str(scenario.household_savings_rate))
    run=scenario.deposit_run
    demand=0
    def cohort(o):
        return run is not None and o["submitted_step"]==run["step"] and int(o["source"].split(":")[1])%count==run["bank_index"]
    for h in range(len(cash)):
        spendable=max(0,cash[h]-floor)
        n=min(int(max(0,income[h])*rate),spendable)
        if scenario.portfolio_policy is not None:
            p=scenario.portfolio_policy
            target=int(Fraction((cash[h]+savings[h])*p["wealth_target_bps"],10000))
            n=min(max(0,target-savings[h]),int(Fraction(max(0,income[h])*p["income_saving_bps"],10000)),spendable)
        if run is not None and book.step==run["step"] and h%count==run["bank_index"]:
            shock=spendable*run["share_bps"]//10000
            demand+=shock;n=max(n,shock)
        if not n or f"household:{h}" in blocked_sources:continue
        ident=f"saving:{book.step}:{h}"
        o={"id":ident,"source":f"household:{h}","destination":f"savings:{h}",
           "amount":n,"submitted_step":book.step,"reference":"savings_deposit"}
        require(ident not in pending,"duplicate new order")
        pending[ident]=o
        expected.append({"kind":"payment_submitted","order":o})
    submitted=sum(e["order"]["amount"] for e in expected if e["kind"]=="payment_submitted" and cohort(e["order"]))
    cohort_settled=0
    paid=[];settlements={e["reference"][5:]:e["sequence"] for e in period.monetary_transactions if e["kind"]=="rtgs_payment"}
    for o in sorted(pending.values(),key=lambda o:(o["submitted_step"],o["id"])):
        h=int(o["source"].split(":")[1]);n=o["amount"];ident=o["id"]
        a,b=bank("household",h),bank("savings",h)
        if n>max(0,cash[h]-floor):reason="policy_blocked"
        elif cash[h]<n:reason="insufficient_deposit"
        elif savings[h]>I64_MAX-n:reason="destination_overflow"
        elif reserves[a]<n:reason="insufficient_reserves"
        elif reserves[b]>I64_MAX-n:reason="reserve_overflow"
        else:reason=None
        if reason:
            expected.append({"kind":"payment_attempt","id":ident,"status":"pending","reason":reason})
            require(ident not in settlements,"blocked order has settlement event")
            continue
        require(ident in settlements,"eligible order not settled")
        expected.append({"kind":"payment_attempt","id":ident,"status":"settled","sequence":settlements.pop(ident)})
        paid.append({"source":"household","source_id":h,"destination":"savings","destination_id":h,
                     "cents":n,"reason":"savings_deposit"})
        cash[h]-=n;savings[h]+=n;reserves[a]-=n;reserves[b]+=n
        if cohort(o):cohort_settled+=n
        del pending[ident]
    require(not settlements,"unmatched settlement event")
    require(expected==events,"independent savings queue decisions differ")
    require(period.transactions[offset:offset+len(paid)]==paid,"queue transfer sequence differs")
    require(not any(tx["reason"]=="savings_deposit" for tx in period.transactions[offset+len(paid):]),
            "unaccounted savings transfer")
    expected_pending=tuple(sorted(pending.values(),key=lambda o:(o["submitted_step"],o["id"])))
    require(expected_pending==closing.deposit_bridge.pending_orders(),"pending queue snapshot differs")
    m=period.metrics
    require(m["bank_pending_payment_count"]==len(pending)
            and m["bank_pending_payment_cents"]==sum(o["amount"] for o in pending.values())
            and m["bank_queued_payment_submissions"]==sum(e["kind"]=="payment_submitted" for e in expected)
            and m["bank_queued_payment_settlements"]==len(paid)
            and m["household_savings_deposited_cents"]==sum(tx["cents"] for tx in paid),"queue metrics differ")

    if run is not None:
        require(m["bank_run_demand_cents"]==demand
                and m["bank_run_cohort_submitted_cents"]==submitted
                and m["bank_run_cohort_settled_cents"]==cohort_settled
                and m["bank_run_cohort_pending_cents"]==sum(o["amount"] for o in pending.values() if cohort(o)),
                "bank run metrics differ from independent queue replay")
