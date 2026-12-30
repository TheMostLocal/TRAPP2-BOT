# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/trader_von.py
#  z366 - VON: companies whose own filings carry warning signs (the Trading Floor, build order #10; rules approved by Collin
#  2026-12-26, TRAPP2-FIRM ROSTER.md; the numbers are data: config/floor/mandates.json).
#    SHORTS WHEN BOTH ARE TRUE: the stock is under its 50-day average, and its filings show two of these
#              cash from operations under 60 % of profit · what customers owe growing 10 points faster than sales · debt up
#              while profit covers the interest less than 2 times · 5 %+ more shares in a year · an 8-K on withdrawn financials,
#              a change of auditor, a write-down or a debt default
#    HOW       a short sale in stocks VAL could short ($2B, $10, $10M a day, not a crowded short); when a stock can't be shorted,
#              a put he buys for at most 0.5 % of the book
#    SIZE      4 % each, 12 at most, 50 % of the book in all
#    COVERS    up 12 % · down 25 % · a newer filing clears a sign he shorted on · 6 months
#  NEVER a short on the economy, and never a word about fraud: a warning sign is a number in a filing, and it often has an
#  ordinary reason. The bot charges no borrowing fee on shorts, so his results look a little better than real ones.
# ============================================================
from floor_book import SHORT, num, outside
from floor_pick import aged, close, enter, expiring, price_exits, remember, the_day, waiting
from floor_read import ago, cap_of, day, filed_ok, gap, levels, money, plural, quarters, quote_guard, second_cash, share_change, year_before
import risk_book as rb

ID = "VON"
EIGHT_K = {"4.02": "past financial statements withdrawn", "4.01": "a change of auditor", "2.06": "a write-down", "2.04": "a debt default or early repayment"}


def signs(t, u, m, files, R, second=True):
    """{sign: {"on": True / False / None (can't be told), "text", "end": the filing period it rests on}}. The benefit of the
    doubt is the company's: of two sources, or of two ways to measure sales, the kinder one counts."""
    fu, fin, today = files.fund(t), files.fin(t), m.date
    out = {k: {"on": None} for k in ("cash", "receivables", "debt", "shares", "8-K")}
    lender = u.get("sector") in R["noCashSignSectors"]       # a bank's cash flow, customers and interest are its business
    T, end = (fu or {}).get("t") or {}, (fu or {}).get("end")
    ok = filed_ok(fu, today, R["maxFigureAgeDays"], "ni") is None and not lender
    late = (fu or {}).get("te") or {}
    ni, ocf = num(T.get("ni")), num(T.get("ocf"))
    if ok and ni and ni > 0 and ocf is not None and "ocf" not in late and "ni" not in late:
        on = ocf < R["cashOfProfitPct"] / 100 * ni
        if on and second:
            other = second_cash(files.second(t, u), end, capex=False)
            on = on and (other is None or other < R["cashOfProfitPct"] / 100 * ni)
        out["cash"] = {"on": on, "end": end, "text": (f"cash from operations {money(ocf)}, {ocf / ni * 100:.0f} % of" if ocf >= 0 else f"its operations used up {money(-ocf)} of cash, against")
                       + f" its profit of {money(ni)} (twelve months to {day(end)})"}
    bs, inc = quarters((fin or {}).get("balanceQuarterly")), quarters((fin or {}).get("incomeQuarterly"))
    now, ago1 = (bs[0], year_before(bs)) if bs and gap(bs[0]["date"], today) <= R["maxFigureAgeDays"] else (None, None)
    if now and ago1 and not lender:
        r1, r0 = num(now.get("netReceivables")), num(ago1.get("netReceivables"))
        q1 = next((q for q in inc if gap(q["date"], now["date"]) <= 10 and num(q.get("revenue"))), None)
        q0 = next((q for q in inc if gap(q["date"], ago1["date"]) <= 10 and num(q.get("revenue"))), None)
        rev, growth = num(T.get("rev")), num((((fu or {}).get("g") or {}).get("rev") or [None])[0])
        if r1 and r0 and r0 > 0 and q1 and q0 and num(q0["revenue"]) > 0:
            sales = max([num(q1["revenue"]) / num(q0["revenue"]) - 1] + ([growth] if growth is not None and ok else []))
            grew = r1 / r0 - 1
            big = r1 >= R["minReceivablesOfSalesPct"] / 100 * (rev or 4 * num(q1["revenue"]))      # a small line can double and mean nothing
            out["receivables"] = {"on": big and (grew - sales) * 100 >= R["receivablesPoints"], "end": now["date"],
                                  "text": f"customers owe it {grew * 100:.0f} % more than a year ago, sales are up {sales * 100:.0f} % (to {day(now['date'])})" if sales >= 0
                                  else f"customers owe it {grew * 100:+.0f} % against a year ago, sales {sales * 100:+.0f} % (to {day(now['date'])})"}
        d1, d0, ic = num(now.get("totalDebt")), num(ago1.get("totalDebt")), num(((fu or {}).get("m") or {}).get("ic"))
        if d1 is not None and d0 is not None and ic is not None and ok:
            out["debt"] = {"on": d1 > d0 * (1 + R["debtUpPct"] / 100) and d1 > 0 and ic < R["interestCover"], "end": now["date"],
                           "text": f"debt {money(d1)}, up from {money(d0)} a year ago, while " + (f"profit covers the interest {ic:.1f} times" if ic >= 0 else "there is no operating profit to pay the interest from")
                           + f" (to {day(now['date'])})"}
    ch = share_change(fin)
    if ch and gap(ch[1], today) <= R["maxFigureAgeDays"]:
        out["shares"] = {"on": ch[0] * 100 >= R["sharesUpPct"], "end": ch[1], "text": f"{ch[0] * 100:.1f} % more shares than a year ago (to {day(ch[1])})"}
    return out


def eight_k(t, m, files, R):
    """The 8-K sign: {"on", "text", "end"} from its filings of the last filingDays days."""
    since = ago(m.date, R["filingDays"])
    got = sorted(((str(e["date"])[:10], x) for e in (files.sec(t) or {}).get("events") or [] if isinstance(e, dict) and str(e.get("date")) >= since for x in e.get("items") or [] if x in EIGHT_K), reverse=True)
    if not got:
        return {"on": None}
    return {"on": True, "end": got[0][0], "text": "; ".join(f"an 8-K on {EIGHT_K[x]} ({day(d)})" for d, x in got[:2])}


def look(book, m, files, R, only=None):
    pool = []
    big = [(t, u) for t, u in m.universe.items() if (only is None or t in only) and not outside(R["field"], t, u, SHORT) and (num(u.get("price")) or 0) >= R["minPrice"] and (cap_of(u) or 0) >= R["minMarketCap"]
           and (num(u.get("dv20USD")) or 0) >= R["minDollarVolume"]]
    files.warm_levels(big)
    for t, u in big:
        lv = levels(t, u, m, files)
        if lv and u["price"] < lv["m50"]:
            pool.append((t, u, lv))
    if not big or not files.get("TRAPP2-ANALYTICS", "data/derived/fundamentals.json"):
        return None
    files.warm("fin", names=[t for t, _, _ in pool])
    got = {}
    for t, u, lv in pool:
        got[t] = signs(t, u, m, files, R, second=False)
    near = [t for t, u, lv in pool if any(x["on"] for x in got[t].values())]       # the 8-K is one more sign: only where there is one already
    files.warm("sec", names=near)
    rows = []
    for t, u, lv in pool:
        if t not in near:
            continue
        s = got[t]
        s["8-K"] = eight_k(t, m, files, R)
        if sum(1 for x in s.values() if x["on"]) < R["minSigns"]:
            continue
        if s["cash"]["on"]:
            s = signs(t, u, m, files, R)                     # the second source has its say before he does
            s["8-K"] = got[t]["8-K"]
        on = {k: x for k, x in s.items() if x["on"]}
        if len(on) < R["minSigns"]:
            continue
        ok, no = rb.shortable(u, covering=m.covering)
        how = "short" if ok else "put"
        see = [f"${u['price']:,.2f}, {abs(u['price'] / lv['m50'] - 1) * 100:.1f} % under its 50-day average.", "Warning signs in its filings: " + "; ".join(x["text"] for x in on.values()) + "."]
        see.append(f"{R['sizePct']:g} % of the book, sold short." if ok else f"It can't be sold short ({no}): a put, for at most {R['optionPct']:g} % of the book.")
        rows.append({"t": t, "u": u, "how": how, "size": min(R["sizePct"], R["maxLossPerTradePct"] / R["stopPct"] * 100), "reason": " + ".join(on), "setup": " + ".join(on) + ("" if ok else ", put"), "see": see,
                     "wrongIf": [f"the price at ${u['price'] * (1 + R['stopPct'] / 100):,.2f}, {R['stopPct']:g} % higher", "a newer filing clears one of these signs", f"{R['maxMonths']:g} months without being right"],
                     "facts": [{"what": k, "value": x["text"], "kind": "sourced", "asOf": x["end"]} for k, x in on.items()], "horizon": "medium",
                     "extra": {"signs": {k: x["end"] for k, x in on.items()}, "stopPrice": round(u["price"] * (1 + R["stopPct"] / 100), 4), "targetPrice": round(u["price"] * (1 - R["targetPct"] / 100), 4),
                               "horizonReason": f"weeks to {R['maxMonths']:g} months"},
                     "why": "held already" if t in book.held() else quote_guard(t, u, m, R), "rank": (-len(on), u["price"] / lv["m50"], t)})
    rows.sort(key=lambda r: r["rank"])
    return rows, len(big), len(pool)


def cleared(t, m, files, R):
    """The sign of an open short that a newer filing has cleared, in words, or None."""
    u = m.universe.get(t["ticker"]) or {}
    s = signs(t["ticker"], u, m, files, R) if u else {}
    for k, end in (t.get("signs") or {}).items():
        x = s.get(k) or {}
        if k != "8-K" and x.get("on") is False and str(x.get("end")) > str(end):
            return f"a newer filing clears a sign he was short on: {x['text']}"
    return None


def run(book, m, R, on=True, kind="session"):
    def now(keep):
        price_exits(book, R, keep, R["stopPct"], target=R["targetPct"])
        expiring(book, keep, R["optionExitDays"])

    def daily(files, keep):
        for t in book.open():
            why = cleared(t, m, files, R)
            if why:
                close(book, t, "sign-cleared", why, keep)
            elif aged(m, t, months=R["maxMonths"]):
                close(book, t, "time", aged(m, t, months=R["maxMonths"]), keep)

    def search(files):
        got = look(book, m, files, R)
        if got is None:
            return False
        rows, n, under = got
        k = enter(book, rows, R, option_pct=R["optionPct"])
        book.doc["watch"] = waiting([r for r in rows if r["how"] == "put"], R)
        remember(book, rows, {"looked": n, "underAverage": under})
        puts = sum(1 for r in rows if r["how"] == "put")
        book.say("scan", f"{n} US stocks looked at, {under} under their 50-day average; {len(rows)} of those carry {R['minSigns']:g} warning signs or more in their filings"
                 f"{f', {puts} of them can only be traded with a put' if puts else ''}; {plural(k, 'position')} opened")

    def later(files):
        """The puts that waited for a chain read in this session."""
        want = [t for t in book.doc.get("watch") or [] if t not in book.held() and m.quote(t)]
        got = look(book, m, files, R, only=want) if any(m.live_chain(t, m.quote(t)["price"])[0] for t in want) else None
        if got:
            enter(book, got[0], R, option_pct=R["optionPct"])
            book.doc["watch"] = waiting([r for r in got[0] if r["how"] == "put"], R)
    return the_day(book, m, R, on, kind, now, daily, search, later=later)
