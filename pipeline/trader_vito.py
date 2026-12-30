# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/trader_vito.py
#  z366 - VITO: fast movers, for days (the Trading Floor, build order #10; rules approved by Collin 2026-12-26, TRAPP2-FIRM
#  ROSTER.md; the numbers are data: config/floor/mandates.json).
#    BUYS      a US stock, or a 2x / 3x fund, within 5 % of its 52-week high, up 8 %+ in a month and above its 50-day average.
#              A call instead of the shares when an earnings report falls inside his 10 sessions: a stop doesn't hold overnight
#    AGAINST   the mirror image - within 5 % of its low, down 8 %+ in a month, under its average - only with a put he buys, so
#              the loss is capped. He never sells a stock short
#    SIZE      up to 10 % a position, 8 positions; options 0.5 % each and 3 % in all; 2x and 3x funds 15 % in all
#    OUT       6 % against · 5 % off the best price once it was 6 % up · 10 sessions
#    STOPS     no new trades after a 3 % down day; 15 % below his high he adds nothing until Collin says so
#  He looks at every pass: a move that breaks out at noon is not tomorrow's news.
#  What is on file speaks against the style: VAL's own momentum trades won 6 of 20, and buying new 52-week highs failed
#  Valuatio's test (ROSTER.md). His own record will say.
# ============================================================
from floor_book import BUY, kind_of, num, outside
from floor_pick import aged, close, enter, expiring, options_held, price_exits, remember, the_day, waiting
from floor_read import day, guards, levels, next_report, plural, quote_guard

ID = "VITO"


def quiet_or_wild(t, u, m, files, R):
    """Two kinds of stock his stop doesn't work in: one pinned at a takeover price, one that moves more than the stop on an ordinary day."""
    h = [c for _, c in (m.history(t, u.get("repo")) or [])][-5:] if u.get("repo") else []
    if len(h) == 5 and max(h) / min(h) - 1 < R["pinnedPct"] / 100:
        return f"its last 5 closes are within {(max(h) / min(h) - 1) * 100:.1f} % of each other: a price that no longer moves, as after a takeover offer"
    s = num(files.stats(t).get("s20"))
    if s and s / 252 ** 0.5 > R["stopPct"]:
        return f"it moves {s / 252 ** 0.5:.1f} % on an ordinary day, more than his {R['stopPct']:g} % stop"
    return None


def signal(px, lv, R):
    """"up" / "down" when all three of his tests agree, else None; and the three figures."""
    hi, lo = max(px, lv["h52"]), min(px, lv["l52"])
    x = {"offHigh": px / hi - 1, "offLow": px / lo - 1, "month": px / lv["back"] - 1, "vsAverage": px / lv["m50"] - 1}
    near, move = R["nearPct"] / 100, R["monthMovePct"] / 100
    if x["offHigh"] >= -near and x["month"] >= move and px > lv["m50"]:
        return "up", x
    if x["offLow"] <= near and x["month"] <= -move and px < lv["m50"]:
        return "down", x
    return None, x


def geared(book):
    """What the open 2x and 3x funds are worth, as a share of the book."""
    return sum(book.worth(t) for t in book.open() if t.get("geared")) / book.value if book.value > 0 else 0.0


def look(book, m, files, R):
    rows = []
    pool = [(t, u) for t, u in m.universe.items() if (num(u.get("dv20USD")) or 0) >= R["minDollarVolume"] and not outside(R["field"], t, u, BUY)]
    files.warm_levels(pool)
    for t, u in pool:
        lv = levels(t, u, m, files)
        way, x = signal(u["price"], lv, R) if lv else (None, None)
        lev = kind_of(u) == "leveraged fund"
        if not way or (way == "down" and lev):
            continue
        nx, left = next_report(m.earnings(t), m.date, m)
        soon = left is not None and left <= R["maxSessions"]
        how = "put" if way == "down" else "call" if soon else "buy"
        up = way == "up"
        see = [f"{abs(x['month']) * 100:.0f} % {'up' if up else 'down'} in a month, {abs(x['offHigh' if up else 'offLow']) * 100:.1f} % off its 52-week {'high' if up else 'low'}, "
               f"{abs(x['vsAverage']) * 100:.1f} % {'above' if up else 'under'} its 50-day average."]
        if how == "call":
            see.append(f"It reports on {day(nx)}, inside his {R['maxSessions']:g} sessions: a call, so the most he can lose is what it costs.")
        elif how == "put":
            see.append("He bets against a stock only with a put: the most he can lose is what it costs.")
        sg = 1 if up else -1
        wrong = [f"the price at ${u['price'] * (1 - sg * R['stopPct'] / 100):,.2f}, {R['stopPct']:g} % against",
                 f"{R['trailPct']:g} % off its best price once it was {R['trailFromPct']:g} % the right way", f"{R['maxSessions']:g} sessions"]
        size = min(R["sizePct"], R["maxLossPerTradePct"] / R["stopPct"] * 100)
        rows.append({"t": t, "u": u, "how": how, "size": size, "reason": "near its high, rising" if up else "near its low, falling",
                     "setup": ("2x / 3x fund, up" if lev else "breakout") + (", call" if how == "call" else "") if up else "breakdown, put", "see": see, "wrongIf": wrong,
                     "facts": [{"what": "in a month", "value": f"{x['month'] * 100:+.1f} %", "kind": "fact", "asOf": lv["through"]},
                               {"what": "from its 52-week " + ("high" if up else "low"), "value": f"{x['offHigh' if up else 'offLow'] * 100:+.1f} %", "kind": "fact", "asOf": lv["through"]},
                               {"what": "against its 50-day average", "value": f"{x['vsAverage'] * 100:+.1f} %", "kind": "fact", "asOf": lv["through"]}],
                     "extra": {"geared": True} if lev else {}, "after": nx if soon else None, "minDays": R["optionMinDays"],
                     "why": "held already" if t in book.held() else None, "rank": -abs(x["month"]),
                     "check": lambda t=t, u=u, up=up: (guards if up else quote_guard)(t, u, m, R) or quiet_or_wild(t, u, m, files, R)})
        if how == "buy":
            rows[-1]["extra"].update(stopPrice=round(u["price"] * (1 - R["stopPct"] / 100), 4),
                                     risk={"riskPct": round(size * R["stopPct"] / 100, 3), "sizedBy": "the stop", "effStopPct": R["stopPct"]})
        rows[-1]["extra"]["horizonReason"] = f"1 to {R['maxSessions']:g} sessions"
    rows.sort(key=lambda r: (r["rank"], r["t"]))
    return rows, len(pool)


def run(book, m, R, on=True, kind="session"):
    def now(keep):
        price_exits(book, R, keep, R["stopPct"], trail=(R["trailFromPct"], R["trailPct"]))
        expiring(book, keep, 5)
        for t in book.open():
            old = aged(m, t, sessions=R["maxSessions"])
            if old:
                close(book, t, "time", old, keep)

    def search(files):
        rows, n = look(book, m, files, R)
        if not n:
            return False

        def room(r, dollars):
            return max(0.0, min(dollars, (R["maxGearedPct"] / 100 - geared(book)) * book.value)) if r["extra"].get("geared") else dollars
        first = book.state.get("looked") != m.date
        k = enter(book, rows, R, option_pct=R["optionPct"], option_total=R["optionsTotalPct"], room=room)
        book.doc["watch"] = waiting([r for r in rows if r["how"] in ("call", "put")], R)
        remember(book, rows, {"looked": n})
        c = lambda h: sum(1 for r in rows if r["how"] == h)
        if first or k:
            book.say("scan", f"{n} US stocks and 2x / 3x funds looked at: {plural(c('buy'), 'breakout')}, {c('call')} more with a report inside {R['maxSessions']:g} sessions, {c('put')} breaking down; {k} opened. "
                     f"Bought options cost {options_held(book) * 100:.1f} % of the book")
    return the_day(book, m, R, on, kind, now, lambda files, keep: None, search, later=search)
