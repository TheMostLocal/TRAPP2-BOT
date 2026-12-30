# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/trader_vex.py
#  z366 - VEX: only patterns that passed a test on data they hadn't seen (the Trading Floor, build order #10; rules approved by
#  Collin 2026-12-26, TRAPP2-FIRM ROSTER.md; the numbers are data: config/floor/mandates.json).
#    TRADES    the patterns TRAPP2-ANALYTICS's signal library marks "supported" (z217: trained to 2017, tested since, net of
#              costs) and whose tested window is 5 sessions, on the session after they fired. US stocks, and the S&P 500 through SPY
#    SIZE      3 % each, at most 20. Longs and shorts stay within 15 % of the book of each other: SPY or the inverse fund SH
#              makes up the difference
#    OUT       at the last pass of the window's 5th session, or 8 % against. The last 60 trades of a pattern add up to a loss:
#              that pattern is off until Collin says otherwise
#  The test bought at the close the pattern fired on. He can only trade the next morning, so his results will differ from the
#  test's by that night. He doesn't read the separate quant book.
# ============================================================
import risk_book as rb
from floor_book import MIN_TRADE, SHORT, BUY, num, outside
from floor_pick import close, enter, price_exits, remember, the_day
from floor_read import day, guards, last_pass, plural, quote_guard

ID = "VEX"
SP500 = ("SPY", "IVV", "VOO", "SPLG", "SPYM")                # one bet: he trades it through SPY
INVERSE = "SH"

# the library's patterns in plain words (TRAPP2-ANALYTICS pipeline/signal_lab.py has their formulas)
NAMES = {"sigma_puke": "a plunge of 4 times its usual day", "sigma_spike": "a jump of 4 times its usual day", "capitulation_volume": "a selling climax", "climax_top": "a buying climax",
         "rsi2_washout": "sold hard for two days in an uptrend", "rsi2_exhaustion": "bought hard for two days in a downtrend", "five_down": "five down closes in a row",
         "stretch_below": "far below its 50-day average", "stretch_above": "far above its 50-day average", "high52_breakout": "a first 52-week high in months", "low52_breakdown": "a first 52-week low in months",
         "golden_cross": "its 50-day average crossed above the 200-day", "death_cross": "its 50-day average crossed below the 200-day", "vix_spike": "a spike in the VIX",
         "vix_term_inversion": "a panic in the 9-day VIX", "panic_breadth": "a day with nine of ten stocks down", "breadth_thrust": "a sudden turn from few to most stocks rising",
         "ninety_up_after_down": "nine of ten stocks up, days after nine of ten were down"}


def name(s):
    return NAMES.get(s) or str(s).replace("_", " ")


def signed(t):
    """A position's market value, longs up, shorts down (the inverse fund is a short)."""
    v = (num(t.get("shares")) or 0) * (num(t.get("lastPrice")) or num(t.get("entryPrice")) or 0)
    return -v if t.get("direction") == "short" or t.get("ticker") == INVERSE else v


def lean(book, picks_only=False):
    """Longs less shorts, as a share of the book."""
    return sum(signed(t) for t in book.open() if not picks_only or t.get("role") != "balance") / book.value if book.value > 0 else 0.0


def switched_off(book, R):
    """{pattern: what its last trades made} for the patterns whose last patternTrades own trades add up to a loss."""
    by, out, again = {}, {}, R.get("patternsFrom") or {}
    for t in sorted((t for t in book.trades if t.get("status") == "closed" and t.get("role") != "balance"), key=lambda t: str(t.get("exitAt"))):
        if str(t.get("exitDate")) >= str(again.get(t.get("setup")) or ""):
            by.setdefault(t.get("setup"), []).append(num(t.get("pnl")) or 0)
    n = int(R["patternTrades"])
    for k, v in by.items():
        if len(v) >= n and sum(v[-n:]) < 0:
            out[k] = round(sum(v[-n:]), 2)
    return out


def fired(files, m, R):
    """(the last session's supported patterns, one a ticker and side, strongest test first; None and why when they can't be read)."""
    d = files.patterns()
    if not isinstance(d, dict) or not isinstance(d.get("events"), list):
        return None, "the signal library can't be read"
    s = str(d.get("session") or "")[:10]
    if s != m.prev_session():
        return None, f"the signal library reaches {day(s)}, not the last session"
    got = {}
    for e in d["events"]:
        x = e.get("exp") or {}
        if e.get("verdict") != "supported" or str(e.get("d"))[:10] != s or e.get("h") != R["windowSessions"] or num(x.get("mean")) is None or x["mean"] <= 0:
            continue
        t = str(e.get("t") or "").upper()
        if e.get("scope") == "index":
            if t not in SP500 or e.get("side") != "buy":
                continue
            e = e if t == "SPY" else dict(e, v={})           # another S&P 500 fund's close is not SPY's
            t = "SPY"
        elif e.get("scope") != "equity":
            continue
        k = (t, e["side"])
        if k not in got or (num(x.get("t")) or 0, bool(e.get("v"))) > (num(got[k]["exp"].get("t")) or 0, bool(got[k].get("v"))):
            got[k] = dict(e, t=t)
    both = {t for t, side in got if (t, "buy") in got and (t, "sell") in got}
    return sorted((e for (t, _), e in got.items() if t not in both), key=lambda e: -(num(e["exp"].get("t")) or 0)), s


def look(book, m, files, R):
    ev, s = fired(files, m, R)
    if ev is None:
        return None, s, 0
    off, rows = switched_off(book, R), []
    for k, v in off.items():
        book.say("limit", f"the pattern '{name(k)}' ({k}) is off: its last {R['patternTrades']:g} trades here lost ${-v:,.0f}")
    for e in ev:
        t, u, x, short = e["t"], m.universe.get(e["t"]), e["exp"], e["side"] == "sell"
        if not u or outside(R["field"], t, u, SHORT if short else BUY):
            continue
        c, y, stop = num((e.get("v") or {}).get("close")), num(u.get("closeYest")), R["stopPct"]
        why = f"the pattern '{name(e['s'])}' is off" if e["s"] in off else None
        if not why and c and y and abs(y / c - 1) > 0.02:
            why = f"the pattern fired on a close of ${c:,.2f}, the book's last close is ${y:,.2f}"
        if not why and (num(u.get("dv20USD")) or 0) < R["minDollarVolume"]:
            why = f"under ${R['minDollarVolume'] / 1e6:g}M traded a day, the least the test looked at"
        if not why and short:
            ok, no = rb.shortable(u, covering=m.covering)
            why = None if ok else f"can't be sold short: {no}"
        why = why or (quote_guard(t, u, m, R) if short else guards(t, u, m, R))
        sg = -1 if short else 1
        see = [f"The pattern '{name(e['s'])}' fired on {day(s)}" + (f" at a close of ${c:,.2f}." if c else "."),
               f"Tested since 2018 on data the pattern was not fitted to, net of costs: {x['mean'] / 100:+.2f} % over {R['windowSessions']:g} sessions better than the stock's own average, right {x.get('hit')} % of the time (t {x.get('t')}).",
               f"{R['sizePct']:g} % of the book, out after the window's {R['windowSessions']:g}th session whatever the price."]
        rows.append({"t": t, "u": u, "how": "short" if short else "buy", "size": min(R["sizePct"], R["maxLossPerTradePct"] / stop * 100), "reason": e["s"], "setup": e["s"], "name": name(e["s"]), "see": see,
                     "wrongIf": [f"the price at ${u['price'] * (1 - sg * stop / 100):,.2f}, {stop:g} % against", f"the {R['windowSessions']:g} sessions are over"],
                     "facts": [{"what": f"tested edge over {R['windowSessions']:g} sessions", "value": f"{x['mean'] / 100:+.2f} %", "kind": "model estimate", "asOf": s},
                               {"what": "right", "value": f"{x.get('hit')} % of the time", "kind": "model estimate", "asOf": s}],
                     "extra": {"firedOn": s, "stopPrice": round(u["price"] * (1 - sg * stop / 100), 4), "horizonReason": f"the tested window, {R['windowSessions']:g} sessions",
                               "risk": {"riskPct": round(R["sizePct"] * stop / 100, 3), "sizedBy": "equal size", "effStopPct": stop}},
                     "why": "held already" if t in book.held() else why, "rank": (-(num(x.get("t")) or 0), -(num(u.get("dv20USD")) or 0))})
    return in_turn(rows, lean(book, picks_only=True), R), s, len(ev)


def in_turn(rows, now, R):
    """The strongest test first, but from the side he has less of while there is one: a book of longs and shorts needs less of the
    S&P 500 fund than a book of shorts alone."""
    rows = sorted(rows, key=lambda r: r["rank"])
    todo = {h: [r for r in rows if r["how"] == h and not r["why"]] for h in ("buy", "short")}
    out = []
    while todo["buy"] or todo["short"]:
        side = ("short" if now > 1e-9 else "buy" if now < -1e-9 else min((h for h in todo if todo[h]), key=lambda h: todo[h][0]["rank"]))
        side = side if todo[side] else ("buy" if side == "short" else "short")
        out.append(todo[side].pop(0))
        now += (1 if side == "buy" else -1) * R["sizePct"] / 100
    return out + [r for r in rows if r["why"]]


def fund_quote(m, tk):
    u = m.quote(tk)
    if u:
        return u
    try:
        return m.direct(tk)                                  # SH: only the laptop's book has it; with that off, Yahoo's own quote
    except Exception as e:                                   # noqa: BLE001 - then the difference stays inside the band another way
        m.log(f"  {tk}: no direct quote ({type(e).__name__})")
        return None


def balance(book, m, R, on):
    """Longs and shorts within the band: an S&P 500 fund, or its inverse, makes up the difference and goes again when the picks
    don't need it. It is brought to two thirds of the band, not to its edge, so a small move doesn't trade it every day."""
    band, inner = R["maxLeanPct"] / 100, R["maxLeanPct"] / 150
    pure, now = lean(book, picks_only=True), lean(book)
    have = now - pure                                        # + = the S&P 500 fund, - = the inverse one
    if abs(now) <= band and have * pure <= 0 and now * pure >= 0 and (abs(pure) > inner or not have):
        return
    want = 0.0 if abs(pure) <= band else (abs(pure) - inner) * (-1 if pure > 0 else 1)
    for t in [t for t in book.open() if t.get("role") == "balance"]:
        side, mine, u = (-1 if t["ticker"] == INVERSE else 1), abs(signed(t)) / book.value, m.quote(t["ticker"])
        cut = mine if want * side <= 0 else min(mine, max(0.0, abs(have) - abs(want)))
        if cut * book.value < MIN_TRADE and cut < mine:
            continue
        if not u:
            book.say("note", "no quote under 30 minutes old: the balance is put right at the next pass that has one", t["ticker"])
            continue
        r = book.sell(t, "balance", "the picks no longer need it") if cut >= mine else book.trim(t, cut * book.value / u["price"], "balance")
        if r is not None:
            have -= side * cut
            book.say("close" if cut >= mine else "trim", f"balance cut by {cut * 100:.1f} % of the book (${r:+,.2f}): the picks lean {pure * 100:+.0f} %", t["ticker"])
    need = abs(want) - abs(have) if want * have >= 0 else 0.0
    if not on or need * book.value < MIN_TRADE:
        return
    tk = "SPY" if want > 0 else INVERSE
    u = fund_quote(m, tk)
    if not u:
        book.say("limit", f"longs and shorts are {abs(pure + have) * 100:.0f} % of the book apart and {tk} has no fresh quote to balance them with", tk)
        return
    t = book.buy(tk, u, need * book.value, "balance", role="balance", setup="balance", style="VEX balance", minHoldDays=0, horizonReason="as long as the picks need it",
                 rationale=[f"The picks lean {pure * 100:+.0f} % of the book; longs and shorts stay within {R['maxLeanPct']:g} % of each other."],
                 case={"see": [f"The picks lean {pure * 100:+.0f} % of the book; longs and shorts stay within {R['maxLeanPct']:g} % of each other."], "wrongIf": ["the picks are back inside the band"]})
    if t:
        book.say("take", f"bought ${t['notional']:,.0f} at ${t['entryPrice']:,.2f} to balance the picks, which lean {pure * 100:+.0f} % of the book", tk)


def room_for(book, m, R, r, dollars):
    """What the band leaves for one more pick, counting the fund that would have to balance it and the cash that takes."""
    band, inner, v = R["maxLeanPct"] / 100, R["maxLeanPct"] / 150, book.value
    side = -1 if r["how"] == "short" else 1
    pure = lean(book, picks_only=True) * side                # the lean on this pick's own side
    if pure + dollars / v <= band:
        return dollars
    if not fund_quote(m, INVERSE if side > 0 else "SPY"):
        return max(0.0, (band - pure) * v)
    fund = sum(abs(signed(t)) for t in book.open() if t.get("role") == "balance")
    return max(0.0, min(dollars, (book.cash + fund - (pure - inner) * v) / 2))


def run(book, m, R, on=True, kind="session"):
    def even(_=None):
        balance(book, m, R, on and m.entries_open and not book.halted())

    def now(keep):
        price_exits(book, R, keep, R["stopPct"])
        for t in [t for t in book.open() if t.get("firedOn")]:
            n = m.sessions(t["firedOn"], m.date)
            if n > R["windowSessions"] or (n == R["windowSessions"] and last_pass(m)):
                close(book, t, "time", f"the tested window of {R['windowSessions']:g} sessions is over", keep)
        even()

    def search(files):
        rows, s, n = look(book, m, files, R)
        if rows is None:
            book.say("note", s)
            return False
        k = enter(book, rows, R, room=lambda r, dollars: room_for(book, m, R, r, dollars))
        even()
        remember(book, rows, {"looked": n, "session": s, "off": sorted(switched_off(book, R))})
        side = lambda h: sum(1 for r in rows if r["how"] == h)
        book.say("scan", f"{plural(n, 'supported pattern')} fired on {day(s)}, {len(rows)} in US stocks or the S&P 500: {side('buy')} to buy, {side('short')} to short; {k} opened. "
                 f"Longs less shorts: {lean(book) * 100:+.0f} % of the book")
    return the_day(book, m, R, on, kind, now, lambda files, keep: None, search)
