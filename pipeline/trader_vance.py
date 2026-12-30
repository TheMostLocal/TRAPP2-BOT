# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/trader_vance.py
#  z366 - VANCE: new public information in US stocks (the Trading Floor, build order #10; rules approved by Collin 2026-12-26,
#  TRAPP2-FIRM ROSTER.md; the numbers are data: config/floor/mandates.json).
#    BUYS ON   an earnings beat of 5 %+ in the last 10 sessions with the stock up since · two insiders (or the CEO or CFO) buying
#              on the open market in 90 days · a new activist filing (Schedule 13D) in 30 days
#    SHORTS    after a miss of 5 %+ in the last 10 sessions with the stock down since, in stocks VAL could short
#    SIZE      6 % when two kinds of news agree, 3 % on one kind; at most 12 stocks
#    OUT       8 % against · 30 sessions · the day before the next earnings report · the news reverses: the stock gave the report's
#              move back, the insiders followed are selling, the activist is under 5 %
#  Public information only. He has no earnings-call text, no guidance and no quarterly fund holdings.
# ============================================================
from floor_book import BUY, num, outside
from floor_pick import aged, close, enter, price_exits, remember, the_day
from floor_read import (activist_now, ago, cap1, close_before, day, gap, guards, insider_trades, insiders_buying, last_report, next_report, plural, quote_guard,
                        say_buyers, say_sellers)
import risk_book as rb

ID = "VANCE"


def news_of(t, u, m, files, R):
    """What is new about a company: ([news that speaks for it], [news against it]); each {"kind", "text", "date", ...}."""
    good, bad, today = [], [], m.date
    rep = last_report(m.earnings(t), today, m, R["minEstimate"])
    if rep and rep["sessions"] <= R["newsSessions"] and abs(rep["surprise"]) * 100 >= R["surprisePct"]:
        base = close_before(m.history(t, u.get("repo")) if u.get("repo") else None, rep["date"])
        if base:
            since = u["price"] / base - 1
            x = {"kind": "beat" if rep["surprise"] > 0 else "miss", "date": rep["date"], "base": base,
                 "text": f"earned ${rep['act']:.2f} a share against ${rep['est']:.2f} expected ({rep['surprise'] * 100:+.0f} %), reported {day(rep['date'])}; the stock is {since * 100:+.1f} % since"}
            if x["kind"] == "beat" and since > 0:
                good.append(x)
            elif x["kind"] == "miss" and since < 0:
                bad.append(x)
    ins = (m.filings(t) or {}).get("insider") or {}
    if (ins.get("buyers") or 0) >= R["insiderBuyers"] or ins.get("ceoCfoBuy"):          # the index first: one file instead of a thousand
        buys, _ = insider_trades(files.sec(t), ago(today, R["insiderDays"]), today, R["minInsiderBuy"])
        got = insiders_buying(buys, R["insiderBuyers"])
        if got:
            good.append({"kind": "insiders", "date": max(b[0] for v in got.values() for b in v), "who": sorted(got), "text": say_buyers(got)})
    d13 = (m.filings(t) or {}).get("d13") or []              # TRAPP2-ANALYTICS z381: [filed, who, stake in %, the holder's CIK]
    if len(d13) >= 4 and str(d13[0]) >= ago(today, R["activistDays"]) and 5 <= (num(d13[2]) or 0) < 50:
        f, name, p, cik = d13[:4]
        good.append({"kind": "activist", "date": str(f)[:10], "cik": cik, "text": f"{name} filed as an active holder with {p:g} % on {day(f)}"})
    return good, bad


def reversed_(x, t, m, files):
    """Why a piece of news a trade was opened on no longer stands, or None."""
    if x["kind"] in ("beat", "miss"):
        u = m.universe.get(t["ticker"]) or {}
        h = m.history(t["ticker"], u.get("repo")) if u.get("repo") else None
        last = h[-1][1] if h and h[-1][0] > str(x["date"]) else None
        if last and ((last <= x["base"]) if x["kind"] == "beat" else (last >= x["base"])):
            return f"the stock closed at ${last:,.2f}, back {'under' if x['kind'] == 'beat' else 'over'} the ${x['base']:,.2f} it stood at before the report"
    elif x["kind"] == "insiders":
        _, sells = insider_trades(files.sec(t["ticker"]), str(t.get("entryDate")), m.date, 10000)
        who = [o for o in x.get("who") or [] if o in sells and any(b[0] > str(t.get("entryDate")) for b in sells[o])]
        if who:
            return f"{', '.join(who[:3])} bought and is now selling"
    elif x["kind"] == "activist":
        p = activist_now(files.sec(t["ticker"]), x.get("cik"))
        if p is not None and p < 5:
            return f"the activist is down to {p:g} %"
    return None


def look(book, m, files, R):
    rows, n = [], 0
    pool = [(t, u) for t, u in m.universe.items() if (num(u.get("dv20USD")) or 0) >= R["minDollarVolume"] and not outside(R["field"], t, u, BUY)]
    if not pool:
        return None
    want = [t for t, u in pool if ((m.filings(t) or {}).get("insider") or {}).get("ceoCfoBuy") or (((m.filings(t) or {}).get("insider") or {}).get("buyers") or 0) >= R["insiderBuyers"]]
    files.warm("sec", names=want)
    files.warm_history([(t, u) for t, u in pool if (last_report(m.earnings(t), m.date, m) or {}).get("sessions", 99) <= R["newsSessions"]])
    for t, u in pool:
        good, bad = news_of(t, u, m, files, R)
        if not good and not bad:
            continue
        n += 1
        side, news = ("short", bad) if bad else ("buy", good)
        why = "the news points both ways" if good and bad else None
        nx, left = next_report(m.earnings(t), m.date, m)
        why = why or (f"the next report is due {day(nx)}, {plural(left, 'session')} away" if left is not None and left < R["minSessionsToReport"] else None)
        if not why and side == "short":
            ok, no = rb.shortable(u, covering=m.covering)
            why = None if ok else f"can't be sold short: {no}"
        why = why or (guards(t, u, m, R) if side == "buy" else quote_guard(t, u, m, R)) if t not in book.held() else "held already"
        size = min(R["sizePct"] if len(news) > 1 else R["sizeOneKindPct"], R["maxLossPerTradePct"] / R["stopPct"] * 100)
        see = ["What is new: " + "; ".join(x["text"] for x in news) + "."]
        if side == "buy" and any(x["kind"] == "insiders" for x in news):
            sold = say_sellers(insider_trades(files.sec(t), ago(m.date, R["insiderDays"]), m.date, R["minInsiderBuy"])[1], R["insiderDays"])
            see += [f"Against it: {sold}."] if sold else []
        see.append(f"{'Two kinds of news agree' if len(news) > 1 else 'One kind of news, so half size'}: {size:g} % of the book." + (f" The next report is due {day(nx)}." if nx else ""))
        sg = -1 if side == "short" else 1
        wrong = [f"the price at ${u['price'] * (1 - sg * R['stopPct'] / 100):,.2f}, {R['stopPct']:g} % against", "the news reverses", f"{R['maxSessions']:g} sessions"]
        wrong += ["the day before the next report, whatever the price"] if nx else []
        rows.append({"t": t, "u": u, "how": side, "size": size, "reason": " + ".join(x["kind"] for x in news), "setup": " + ".join(x["kind"] for x in news), "see": see, "wrongIf": wrong,
                     "facts": [{"what": {"beat": "earnings beat", "miss": "earnings miss", "insiders": "insiders buying", "activist": "new activist holder"}[x["kind"]],
                                "value": x["text"], "kind": "sourced", "asOf": x["date"]} for x in news],
                     "extra": {"news": news, "stopPrice": round(u["price"] * (1 - sg * R["stopPct"] / 100), 4), "horizonReason": f"days to {R['maxSessions']:g} sessions",
                               "risk": {"riskPct": round(size * R["stopPct"] / 100, 3), "sizedBy": plural(len(news), "kind") + " of news", "effStopPct": R["stopPct"]}},
                     "why": why, "rank": (-len(news), min(gap(x["date"], m.date) for x in news), -(num(u.get("dv20USD")) or 0))})
    rows.sort(key=lambda r: r["rank"])
    return rows, n, len(pool)


def run(book, m, R, on=True, kind="session"):
    def now(keep):
        price_exits(book, R, keep, R["stopPct"])

    def daily(files, keep):
        for t in book.open():
            nx, left = next_report(m.earnings(t["ticker"]), m.date, m)
            gone = [reversed_(x, t, m, files) for x in t.get("news") or []]
            if left is not None and left <= 1:
                close(book, t, "report-due", f"the next earnings report is due {day(nx)}", keep)
            elif gone and all(gone):
                close(book, t, "news-reversed", cap1(gone[0]), keep)
            elif aged(m, t, sessions=R["maxSessions"]):
                close(book, t, "time", aged(m, t, sessions=R["maxSessions"]), keep)

    def search(files):
        got = look(book, m, files, R)
        if got is None:
            return False
        rows, n, pool = got
        k = enter(book, rows, R)
        remember(book, rows, {"looked": pool, "withNews": n})
        kinds = lambda x: sum(1 for r in rows if x in r["setup"])
        book.say("scan", f"{pool} US stocks looked at; something new at {n}: {plural(kinds('beat'), 'beat')}, {kinds('miss')} missed, insiders buying at {kinds('insiders')}, "
                 f"a new activist at {kinds('activist')}; {k} opened")
    return the_day(book, m, R, on, kind, now, daily, search)
