# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/trader_vik.py
#  z366 - VIK: the price of an option against how much the stock really moves (the Trading Floor, build order #10; rules
#  approved by Collin 2026-12-26, TRAPP2-FIRM ROSTER.md; the numbers are data: config/floor/mandates.json).
#    TRADES    two-leg spreads only, on names with a full option chain, 2 to 7 weeks out
#              SELLS one when options price in 1.35 times the stock's real swings or more and no earnings report comes before
#              the expiry; BUYS one at 0.9 times or less. Which way: above its 50-day average up, below it down. The list comes from
#              the last session's option summary; the chain he trades on must still say the same (now_iv). Before he calls an option
#              cheap, the day of an earnings report among the 20 sessions is left out of the swings (quiet): that jump is behind,
#              and it makes every option look cheap (12-30: 7 of 96 names, the first on the list among them)
#    SIZE      the most a spread can lose is known when he opens it: 0.5 % of the book. 12 spreads, 6 % in all
#    OUT       sold: half the credit kept, or a loss of twice the credit. Bought: 60 % of the most it can make, or half the cost
#              gone. Either way 7 days before the expiry
#    FILLS     the leg he buys at the ask, the leg he sells at the bid, on a chain read in this session at most 30 minutes ago. A
#              stop needs two independent quotes (VAL's z234)
#  trade_book's own spread picker is made for a bigger risk budget (its spreads cost $800 to $2,000 on a $300 stock), so he has
#  one that starts from what a spread may lose.
# ============================================================
import math
from datetime import date

import trade_book as tb
from floor_book import CREDIT, kind_of, num, outside
from floor_pick import close, in_the_way, last_sold, remember, the_day, told, waiting
from floor_read import day, finished, levels, next_report, plural, quote_guard
import risk_book as rb

ID = "VIK"
# |delta| wanted and allowed: the leg nearer the money first
LEGS = {False: {"near": (0.55, 0.40, 0.68), "far": (0.30, 0.12, 0.45)},          # bought: long near the money, short further out
        True: {"near": (0.30, 0.18, 0.40), "far": (0.18, 0.04, 0.30)}}            # sold: short out of the money, the wing beyond it


def _dte(today, expiry):
    try:
        return (date.fromisoformat(str(expiry)[:10]) - date.fromisoformat(str(today)[:10])).days
    except ValueError:
        return -1


def vertical(chain, up, credit, most, today, R, before=None):
    """The two-leg spread nearest the wanted deltas that can lose at most `most` dollars a contract, the expiry nearest the
    middle of the window first. before: only expiries ahead of that day (the next earnings report). -> (spread, why not)"""
    kind = ("put" if up else "call") if credit else ("call" if up else "put")
    ex = [(d, e) for e in chain.get("expiries") or [] for d in [_dte(today, e.get("expiry"))]
          if R["minDays"] <= d <= R["maxDays"] and (before is None or str(e.get("expiry"))[:10] < before)]
    if not ex:
        return None, f"no expiry {R['minDays']:g} to {R['maxDays']:g} days out" + (f" before its report on {day(before)}" if before else "")
    mid_day, want = (R["minDays"] + R["maxDays"]) / 2, LEGS[credit]
    for d, e in sorted(ex, key=lambda x: (abs(x[0] - mid_day), x[0])):
        rows = [o for o in e.get("calls" if kind == "call" else "puts") or [] if tb._liquid(o) and o.get("delta") is not None and tb.two_sided(o)[0] is not None]
        leg = lambda w: [o for o in rows if w[1] <= abs(o["delta"]) <= w[2]]
        best = None
        for a in leg(want["near"]):
            for b in leg(want["far"]):
                beyond = b["strike"] > a["strike"] if kind == "call" else b["strike"] < a["strike"]
                if not beyond or abs(b["delta"]) >= abs(a["delta"]):
                    continue
                lo, sh = (b, a) if credit else (a, b)
                width, net = abs(a["strike"] - b["strike"]), float(lo["ask"]) - float(sh["bid"])      # + a debit, - a credit
                loss, gain = (width + net, -net) if credit else (net, width - net)
                if gain <= 0 or loss <= 0 or loss * 100 > most:
                    continue
                if credit and gain < tb.CREDIT_MIN_FRACTION * width or not credit and gain < R["minGainOfLoss"] * loss:
                    continue
                score = abs(abs(a["delta"]) - want["near"][0]) + abs(abs(b["delta"]) - want["far"][0])
                if best is None or score < best[0]:
                    best = (score, lo, sh, width, net, loss, gain)
        if best:
            _, lo, sh, width, net, loss, gain = best
            legs = [{"type": kind, "strike": o["strike"], "side": s, "price": round(float(o["ask" if s == "long" else "bid"]), 4), "mid": o.get("mid"), "delta": o.get("delta"), "iv": o.get("iv")}
                    for s, o in (("long", lo), ("short", sh))]
            name = ("bull_put_credit" if up else "bear_call_credit") if credit else ("bull_call_debit" if up else "bear_put_debit")
            be = (sh["strike"] - gain if kind == "put" else sh["strike"] + gain) if credit else (lo["strike"] + loss if kind == "call" else lo["strike"] - loss)
            return {"structure": name, "type": kind, "expiry": e["expiry"], "dte": d, "legs": legs, "net": round(net, 4), "width": round(width, 4), "maxLoss": round(loss, 4), "maxGain": round(gain, 4),
                    "breakeven": round(be, 4), "credit": credit, "delta": round((lo.get("delta") or 0) - (sh.get("delta") or 0), 3), "iv": sh.get("iv"), "chainAsOf": chain.get("asOf"), "spot": chain.get("spot")}, "ok"
    return None, f"no liquid pair of strikes that can lose at most ${most:,.0f}"


def swings(t, u, m, files):
    """(options' 30-day volatility, the stock's own over its last 20 sessions, when the options were read), as fractions."""
    o, s = files.options().get(t) or {}, files.stats(t)
    iv, at = num(o.get("atmIv30")), str(o.get("session") or "")[:10]
    if not iv or at < m.prev_session():
        return None, None, at
    hv = num(s.get("s20")) if str(s.get("d")) == m.prev_session() else None
    if hv is None:
        h = finished(m, t)
        hv = (tb.realized_vol([c for _, c in h]) or 0) * 100 if h else None
    return iv, hv / 100 if hv else None, at


def now_iv(chain, spot, expiry):
    """What the chain he trades on prices in at that expiry: the volatility of the call and the put at the strike nearest the
    stock's price, each with a bid and an ask. None without them."""
    e = next((e for e in chain.get("expiries") or [] if str(e.get("expiry"))[:10] == str(expiry)[:10]), {})
    rows = [o for o in (e.get("calls") or []) + (e.get("puts") or []) if num(o.get("iv")) and tb.two_sided(o)[0] is not None]
    if not rows:
        return None
    k = min(rows, key=lambda o: abs(o["strike"] - spot))["strike"]
    iv = [num(o["iv"]) for o in rows if o["strike"] == k]
    return sum(iv) / len(iv)


def quiet(t, m):
    """A stock's swings over the same 20 sessions without the jump on its earnings report: the biggest move of the report's day and
    the two sessions after it left out. None when no report falls in them, or the history can't say."""
    cal, h = m.earnings(t) or {}, (finished(m, t) or [])[-21:]
    if len(h) < 21:
        return None
    d = max((x for x in (str((cal.get(k) or {}).get(f) or "")[:10] for k, f in (("q", "d"), ("next", "date"))) if h[0][0] <= x <= h[-1][0]), default=None)
    if d is None:
        return None
    r = [(h[i][0], math.log(h[i][1] / h[i - 1][1])) for i in range(1, len(h))]
    after = [i for i, x in enumerate(r) if x[0] >= d][:3]
    out = max(after, key=lambda i: abs(r[i][1])) if after else None
    r = [x for i, (_, x) in enumerate(r) if i != out]
    mean = sum(r) / len(r)
    return math.sqrt(sum((x - mean) ** 2 for x in r) / (len(r) - 1) * 252)


def look(book, m, files, R):
    rows, n, jumped = [], 0, 0
    pool = [(t, m.universe[t]) for t, o in files.options().items() if o.get("ladder") == "full" and t in m.universe and not outside(R["field"], t, m.universe[t], CREDIT)]
    files.warm_levels(pool)
    for t, u in pool:
        iv, hv, at = swings(t, u, m, files)
        if not iv or not hv:
            continue
        n += 1
        x = round(iv / hv, 4)
        credit = x >= R["sellAtRatio"]
        if not credit and x > R["buyAtRatio"]:
            continue
        calm = quiet(t, m) if not credit and R["reportDayOut"] and kind_of(u) == "stock" else None
        if calm and calm < hv:
            hv, x = calm, round(iv / calm, 4)
            if x > R["buyAtRatio"]:
                jumped += 1
                continue
        lv = levels(t, u, m, files)
        why = "held already" if t in book.held() else None if lv else "no 50-day average to the last session"
        nx, _ = next_report(m.earnings(t), m.date, m)
        if credit and not why and not nx and kind_of(u) == "stock":
            why = "its next earnings date isn't known, so nothing is sold"
        if credit and not why and x > R["maxRatio"]:
            why = f"{x:.2f} times: the market knows of something, or a quote is wrong"
        up = bool(lv) and u["price"] > lv["m50"]
        see = [f"Options price in {iv * 100:.0f} % a year, the stock has really moved {hv * 100:.0f} %{', its earnings day left out' if calm == hv else ''}: {x:.2f} times. "
               + (f"At {R['sellAtRatio']:g} or more he sells a spread." if credit else f"At {R['buyAtRatio']:g} or less he buys one.")]
        if lv:
            see.append(f"It is {abs(u['price'] / lv['m50'] - 1) * 100:.1f} % {'above' if up else 'under'} its 50-day average, so the spread points {'up' if up else 'down'}.")
        if credit and nx:
            see.append(f"Its next report is due {day(nx)}, after the expiry he picks.")
        rows.append({"t": t, "u": u, "how": "sell a spread" if credit else "buy a spread", "credit": credit, "up": up, "nx": nx, "hv": hv, "see": see, "why": why, "setup": ("sold" if credit else "bought") + " spread",
                     "facts": [{"what": "options price in, a year", "value": f"{iv * 100:.0f} %", "kind": "model estimate", "asOf": at}, {"what": "the stock's own swings, 20 sessions", "value": f"{hv * 100:.0f} %", "kind": "fact", "asOf": m.prev_session()},
                               {"what": "one over the other", "value": f"{x:.2f}", "kind": "model estimate", "asOf": at}],
                     "check": lambda t=t, u=u: quote_guard(t, u, m, R), "rank": -(x / R["sellAtRatio"] if credit else R["buyAtRatio"] / x)})
    rows.sort(key=lambda r: (r["rank"], r["t"]))
    return rows, n, jumped


def at_risk(book):
    return sum(num(t.get("maxLoss")) or 0 for t in book.open())


def enter(book, m, rows, R):
    """Open spreads, the clearest price first, on chains read in this session. -> how many."""
    why = book.halted()
    if why:
        book.say("limit", why)
        return 0
    n, v, sold = sum(1 for t in book.trades if t.get("entryDate") == m.date), book.value, last_sold(book)
    first = n
    held = {rb.link_key(t) for t in book.held()}
    for r in rows:
        if r["why"]:
            continue
        t, u = r["t"], m.quote(r["t"])
        if n >= R["newPerSession"]:
            break
        if len(book.open()) >= R["maxPositions"]:
            book.say("limit", f"{R['maxPositions']:g} spreads held, the most he may hold")
            break
        most = min(R["riskPct"] / 100 * v, R["maxRiskPct"] / 100 * v - at_risk(book), book.cash)
        if rb.link_key(t) in held:
            r["why"] = "held already"
        elif sold.get(t) and m.sessions(sold[t], m.date) < R["rebuySessions"]:
            r["why"] = f"closed {day(sold[t])}; {R['rebuySessions']:g} sessions pass before it may be opened again"
        elif not u:
            r["why"] = "no quote under 30 minutes old"
        elif sum(1 for x in book.open() if x.get("sector") == u.get("sector") and kind_of(u) == "stock") >= R["maxPerSector"]:
            r["why"] = f"{R['maxPerSector']:g} spreads in {u.get('sector')} already"
        if r["why"]:
            continue
        c, no = m.live_chain(t, u["price"])
        if c and in_the_way(r):
            continue
        sp, no = vertical(c, r["up"], r["credit"], most, m.date, R, before=r["nx"] if r["credit"] else None) if c else (None, no)
        if not sp:
            r["why"], r["waits"] = no, c is None
            continue
        iv = now_iv(c, u["price"], sp["expiry"])                     # the summary is the last session's; what he trades on decides
        x = round(iv / r["hv"], 4) if iv else None
        if x is None or not (R["sellAtRatio"] <= x <= R["maxRatio"] if r["credit"] else x <= R["buyAtRatio"]):
            r["why"] = "the chain read now has no two-sided quote at the money" if x is None else f"on the chain read now it is {x:.2f} times: not {'dear' if r['credit'] else 'cheap'} enough any more" \
                if x <= R["maxRatio"] else f"on the chain read now it is {x:.2f} times: a quote is wrong, or the market knows of something"
            continue
        k = "/".join(f"{x['strike']:g}" for x in sorted(sp["legs"], key=lambda x: x["strike"]))
        cost, gain = sp["maxLoss"] * 100, sp["maxGain"] * 100
        see = r["see"] + [f"The chain he trades on says {iv * 100:.0f} %: {x:.2f} times."] + [f"{'Sold' if r['credit'] else 'Bought'}: {k} {sp['type']}s to {day(sp['expiry'])}. At most ${cost:,.0f} lost or ${gain:,.0f} made a contract; it breaks even at ${sp['breakeven']:,.2f}."]
        wrong = ([f"it costs twice the ${gain:,.0f} he was paid"] if r["credit"] else ["half of what it cost is gone"]) + [f"{R['exitDays']:g} days before the expiry, whatever the price"]
        tr = book.buy_spread(t, u, sp, int(most // cost), r["setup"], setup=r["setup"], style=f"VIK {r['setup']}", case={"see": see, "wrongIf": wrong}, facts=r["facts"], minHoldDays=0,
                             rationale=[" ".join(see), "What would prove it wrong: " + "; ".join(wrong) + "."], horizonReason="2 to 7 weeks", catalyst=m.catalyst(t),
                             risk={"riskPct": round(int(most // cost) * cost / v * 100, 3), "sizedBy": "the most it can lose"})
        r["why"] = "opened" if tr else told(book, t, "not enough room for it now")
        if tr:
            n += 1
            held.add(rb.link_key(t))
            book.say("take", f"{'sold' if r['credit'] else 'bought'} {plural(tr['optionContracts'], 'spread')} {k} {sp['type']}, {day(sp['expiry'])}: at most ${tr['maxLoss']:,.0f} lost, ${tr['maxGain']:,.0f} made. " + see[0], t)
    return n - first


def run(book, m, R, on=True, kind="session"):
    def now(keep):
        for t in book.open():
            dte = _dte(m.date, t.get("optionExpiry"))
            why = book.option_exit(t, lambda v: tb.spread_exit(t, v, dte, "short") or ("time (expiry near)" if dte <= R["exitDays"] else None))
            if why:
                close(book, t, str(why).split(" (")[0], str(why), keep)

    def search(files):
        rows, n, jumped = look(book, m, files, R)
        if not n:
            book.say("note", "the option summary can't be read, or it is older than the last session")
            return False
        first = book.state.get("looked") != m.date
        k = enter(book, m, rows, R)
        book.doc["watch"] = waiting(rows, R) if len(book.open()) < R["maxPositions"] else []
        remember(book, rows, {"looked": n})
        if first or k:
            c = sum(1 for r in rows if r["credit"])
            book.say("scan", f"{n} names with a full option chain looked at: options are dear at {c}, cheap at {len(rows) - c}{f' ({jumped} more only because of an earnings day)' if jumped else ''}; {plural(k, 'spread')} opened, "
                     f"{sum(1 for r in rows if r.get('waits'))} wait for a chain read today. At risk: {at_risk(book) / book.value * 100:.1f} % of the book")
    return the_day(book, m, R, on, kind, now, lambda files, keep: None, search, later=search)
