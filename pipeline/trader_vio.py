# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/trader_vio.py
#  z366 - VIO: cheap US companies where something is forcing the value out (the Trading Floor, build order #10; rules approved
#  by Collin 2026-12-26, TRAPP2-FIRM ROSTER.md; the numbers are data: config/floor/mandates.json).
#    BUYS WHEN ALL ARE TRUE
#              cheap: price to earnings, or company value to operating profit (EV/EBITDA), 20 %+ under the middle of its sector
#              cash: free cash flow of 6 %+ of its market value, the lower of the filing's and Yahoo's
#              led well enough: management score 60 or higher
#              and one thing that can release the value: 2 % fewer shares in a year, an active holder (Schedule 13D), insiders
#              buying, or a new boss
#    BANKS, INSURERS  their cash flow can't be read that way: earnings AND book value have to be cheap, and half the size
#    SIZE      5 %, half size as above; 12 to 20 stocks
#    OUT       the price reaches the middle of its sector · the reason is gone (the buyback ends, the active holder or the new
#              boss leaves, management score under 45) · 25 % down · 18 months
# ============================================================
from floor_book import BUY, num, outside
from floor_pick import aged, close, enter, price_exits, remember, the_day
from floor_read import (activists, activist_now, ago, boss_left, cap1, cap_of, day, filed_ok, guards, insider_trades, insiders_buying, lower_cash, money, months_ago,
                        new_bosses, plural, say_buyers, say_sellers, second_cash, share_change, TOP)

ID = "VIO"
WORDS = {"pe": "price to earnings", "evEbitda": "value to operating profit", "pb": "price to book"}


def one_off(fu):
    """The twelve months' profit is above the operating profit: something was sold or written up, and it won't be earned again.
    (Interest and tax come off the operating profit, so an ordinary company's profit is below it.)"""
    t = (fu or {}).get("t") or {}
    ni, oi = num(t.get("ni")), num(t.get("oi"))
    return ni is not None and oi is not None and ni > max(oi, 0)


def cheap_on(u, m, R, keys):
    """[(measure, its multiple, the sector's middle)] of the measures at least cheapPct under the middle of its sector."""
    mine, mid = m.multiples(u) or {}, m.sector_mid(u.get("sector")) or {}
    line = 1 - R["cheapPct"] / 100
    return [(k, mine[k], mid[k]) for k in keys if num(mine.get(k)) and num(mid.get(k)) and mine[k] <= line * mid[k]]


def cash_yield(t, u, m, files, R):
    """Free cash flow over the market value, the lower of two sources: (fraction, what to say, the period's end), or (None, why, None)."""
    fu = files.fund(t)
    why = filed_ok(fu, m.date, R["maxFigureAgeDays"])
    cash, mc = num(((fu or {}).get("t") or {}).get("fcf")), cap_of(u)
    if why or cash is None or not mc:
        return None, why or "no free cash flow in its filings", None
    if cash / mc * 100 < R["minCashYieldPct"]:
        return cash / mc, "", fu["end"]                      # the filing alone says no: the second source can only lower it
    cash, note = lower_cash(cash, second_cash(files.second(t, u), fu["end"]))
    return cash / mc, f"free cash flow {money(cash)}, {cash / mc * 100:.1f} % of its market value ({note})", fu["end"]


def triggers(t, m, files, R):
    """What can release the value: [{"kind": buyback | activist | insiders | boss, "text", "date", ...}]."""
    out, sec, today = [], files.sec(t), m.date
    ch = share_change(files.fin(t))
    if ch and ch[0] * 100 <= -R["buybackPct"]:
        out.append({"kind": "buyback", "date": ch[1], "text": f"{-ch[0] * 100:.1f} % fewer shares than a year ago (to {day(ch[1])})"})
    for a in activists(sec)[:1]:
        out.append({"kind": "activist", "date": a["filed"], "cik": a["cik"], "text": f"{a['name']} holds {a['pct']:g} % as an active holder (filed {day(a['filed'])})"})
    buys, _ = insider_trades(sec, ago(today, R["insiderDays"]), today, R["minInsiderBuy"])
    got = insiders_buying(buys, R["insiderBuyers"])
    if got:
        out.append({"kind": "insiders", "date": max(b[0] for v in got.values() for b in v), "text": say_buyers(got)})
    boss = new_bosses(sec, months_ago(today, R["bossMonths"]), today)
    if boss:
        k = boss[0]
        ttl = next(x for x in k["titles"] if TOP.match(str(x).strip()))
        out.append({"kind": "boss", "date": k["filed"][:10], "who": k.get("name"), "key": k.get("key"), "text": f"a new {ttl}, {k.get('name')}, filed {day(k['filed'])}"})
    return out


def gone(x, t, m, files, R):
    """Why something the trade was opened on no longer stands, or None (a file that can't be read proves nothing)."""
    tk = t["ticker"]
    if x["kind"] == "buyback":
        ch = share_change(files.fin(tk))
        if ch and ch[1] > str(x.get("date")) and -ch[0] * 100 < R["buybackEndsPct"]:
            return f"the buyback has ended: the share count is {ch[0] * 100:+.1f} % against a year ago (to {day(ch[1])})"
    elif x["kind"] == "activist":
        p = activist_now(files.sec(tk), x.get("cik"))
        if p is not None and p < 5:
            return f"the active holder is down to {p:g} %"
    elif x["kind"] == "boss":
        k = boss_left(files.sec(tk), {"boss": x, "entryDate": t.get("entryDate")})
        if k:
            return f"{k.get('name')} is leaving (8-K filed {day(k.get('filed'))})"
    return None


def look(book, m, files, R):
    pool, right = [], []
    for t, u in m.universe.items():
        mc = cap_of(u)
        if mc and mc >= R["minMarketCap"] and not outside(R["field"], t, u, BUY):
            pool.append((t, u))
    if not pool or not files.get("TRAPP2-ANALYTICS", "data/derived/fundamentals.json"):
        return None
    for t, u in pool:
        lender = u.get("sector") in R["bookValueSectors"]
        on = cheap_on(u, m, R, ("pe", "pb") if lender else ("evEbitda",) if one_off(files.fund(t)) else ("pe", "evEbitda"))
        if len(on) < (2 if lender else 1) or t in book.held():
            continue
        g = num((m.management(t) or [None])[0])
        if g is None or g < R["minManagementScore"]:
            continue
        if lender:
            right.append((t, u, on, g, None, "its cash flow can't be read like another company's: earnings and book value are both cheap", ""))
            continue
        y, say, end = cash_yield(t, u, m, files, R)
        if y is not None and y * 100 >= R["minCashYieldPct"]:
            right.append((t, u, on, g, y, say, end))
    files.warm("fin", "sec", names=[x[0] for x in right])
    rows = []
    for t, u, on, g, y, say, end in right:
        tr = triggers(t, m, files, R)
        if not tr:
            continue
        size = min(R["sizePct"], R["maxLossPerTradePct"] / R["stopPct"] * 100) / (1 if y is not None else 2)
        cheap = "; ".join(f"{WORDS[k]} {v:.1f} against {md:.1f} for the middle of its sector ({(v / md - 1) * 100:.0f} %)" for k, v, md in on)
        sold = say_sellers(insider_trades(files.sec(t), ago(m.date, R["insiderDays"]), m.date, R["minInsiderBuy"])[1], R["insiderDays"])
        see = [f"Cheap: {cheap}.", f"{cap1(say)}.", "What can release the value: " + "; ".join(x["text"] for x in tr) + "."]
        see += ([f"Against it: {sold}."] if sold else []) + [f"Management score {g:.0f}. {size:g} % of the book{'' if y is not None else ', half size'}."]
        rows.append({"t": t, "u": u, "how": "buy", "size": size, "reason": " + ".join(x["kind"] for x in tr), "setup": "cheap, " + tr[0]["kind"], "see": see,
                     "wrongIf": [f"the price at ${u['price'] * (1 - R['stopPct'] / 100):,.2f}, {R['stopPct']:g} % lower"]
                     + [{"buyback": "the buyback ends", "activist": "the active holder leaves", "boss": "the new boss leaves"}[x["kind"]] for x in tr if x["kind"] != "insiders"]
                     + [f"the management score under {R['exitManagementScore']:g}", f"{R['maxMonths']:g} months without being right"],
                     "facts": [{"what": WORDS[k], "value": f"{v:.1f} (sector middle {md:.1f})", "kind": "model estimate", "asOf": m.date} for k, v, md in on]
                     + ([{"what": "free cash flow yield", "value": f"{y * 100:.1f} %", "kind": "sourced", "asOf": end}] if y is not None else [])
                     + [{"what": x["kind"], "value": x["text"], "kind": "sourced", "asOf": x["date"]} for x in tr],
                     "extra": {"cheapOn": [k for k, _, _ in on], "triggers": tr, "stopPrice": round(u["price"] * (1 - R["stopPct"] / 100), 4),
                               "horizonClass": "long", "horizonReason": f"6 to {R['maxMonths']:g} months",
                               "risk": {"riskPct": round(size * R["stopPct"] / 100, 3), "sizedBy": "cash flow" if y is not None else "earnings and book value", "effStopPct": R["stopPct"]}},
                     "why": guards(t, u, m, R), "rank": (-len(tr), min(v / md for _, v, md in on), t)})
    rows.sort(key=lambda r: r["rank"])
    return rows, len(pool), len(right)


def run(book, m, R, on=True, kind="session"):
    def daily(files, keep):
        for t in book.open():
            tk, u, g = t["ticker"], m.universe.get(t["ticker"]) or {}, num((m.management(t["ticker"]) or [None])[0])
            mine, mid = m.multiples(u) or {}, m.sector_mid(t.get("sector")) or {}
            keys = [k for k in t.get("cheapOn") or [] if num(mine.get(k)) and num(mid.get(k))]
            lost = [gone(x, t, m, files, R) for x in t.get("triggers") or []]
            if g is not None and g < R["exitManagementScore"]:
                close(book, t, "management", f"the management score fell to {g:.0f}, under {R['exitManagementScore']:g}", keep)
            elif lost and all(lost):
                close(book, t, "reason-gone", cap1(lost[0]), keep)
            elif keys and len(keys) == len(t["cheapOn"]) and all(mine[k] >= mid[k] for k in keys):
                close(book, t, "target", "it has reached the middle of its sector: " + "; ".join(f"{WORDS[k]} {mine[k]:.1f} against {mid[k]:.1f}" for k in keys), keep)
            elif aged(m, t, months=R["maxMonths"]):
                close(book, t, "time", aged(m, t, months=R["maxMonths"]), keep)

    def search(files):
        got = look(book, m, files, R)
        if got is None:
            return False
        rows, pool, right = got

        def room(r, dollars):
            there = sum(book.worth(t) for t in book.open() if t.get("sector") == r["u"].get("sector"))
            return max(0.0, min(dollars, R["maxSectorPct"] / 100 * book.value - there))
        k = enter(book, rows, R, room=room)
        remember(book, rows, {"looked": pool, "numbersRight": right})
        book.say("scan", f"{pool} US companies looked at; {right} are cheap, well enough led and have the cash; {len(rows)} of them have something that can release the value; {plural(k, 'stock')} bought")
    return the_day(book, m, R, on, kind, lambda keep: price_exits(book, R, keep, R["stopPct"]), daily, search)
