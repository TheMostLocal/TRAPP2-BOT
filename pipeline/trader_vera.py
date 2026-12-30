# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/trader_vera.py
#  z366 - VERA: no trade is judged alone, only with everything else the floor holds (the Trading Floor, build order #10; rules
#  approved by Collin 2026-12-26, TRAPP2-FIRM ROSTER.md; the numbers are data: config/floor/mandates.json).
#    HER LIMITS on the other traders are floor_risk.py; they are asked before every new trade while she is switched on. She writes
#              down what she stopped and why. She never sells another trader's position, and Collin can overrule her
#    HER BOOK  T-bills, and S&P 500 hedges only. When the floor leans more than 60 % long or short, counting how hard each position
#              moves with the market, she hedges it back to 50 %: S&P 500 put spreads, or the inverse fund SH (against a floor that
#              leans short: call spreads, or the S&P 500 fund). One hedge risks 2 % of her book at most, all of them 10 %
#    CLOSES    every hedge once the floor, without them, leans under 50 %; a spread 7 days before its expiry
#  Both ways, so she isn't a bear. She runs last in a pass, on what the others just did.
# ============================================================
import math

import trade_book as tb
from floor_book import MIN_TRADE, num
from floor_pick import close
from floor_read import ago, day

ID = "VERA"


def is_hedge(who, t):
    return who == ID and t.get("role") == "hedge"


def fund(m, tk):
    u = m.quote(tk)
    if u:
        return u
    try:
        return m.direct(tk)
    except Exception as e:                                   # noqa: BLE001 - then the next way
        m.log(f"  {tk}: no direct quote ({type(e).__name__})")
        return None


def at_risk(t, R):
    """What a hedge can lose by her own rules: a spread's cost; for a fund, its stop."""
    return num(t.get("maxLoss")) or (num(t.get("notional")) or 0) * R["hedgeStopPct"] / 100


def raise_cash(book, m, need):
    """Sell T-bills until there is `need` in cash."""
    for t in sorted((t for t in book.open() if t.get("role") == "bills"), key=lambda t: str(t.get("entryAt"))):
        short, u = need - book.cash, m.quote(t["ticker"])
        if short <= 0:
            return
        if u:
            book.trim(t, short / u["price"], "cash for a hedge")


def hedge(book, m, F, R, lean):
    """One hedge towards `backTo` %: an S&P 500 spread on a chain read today, else a fund with a stop. -> the trade or None."""
    down, spy = lean > 0, m.quote(R["marketFund"])           # down: the floor leans long, so she needs what gains when the market falls
    need = (abs(lean) - R["backToPct"] / 100) * F.money
    left = R["hedgesTotalPct"] / 100 * book.value - sum(at_risk(t, R) for t in book.open() if t.get("role") == "hedge")
    risk = min(R["hedgePct"] / 100 * book.value, left)
    see = [f"The floor leans {lean * 100:+.0f} % with the market, counting how hard each position moves with it; {R['leanPct']:g} % is the most.",
           f"It takes about ${need:,.0f} of the S&P 500 the other way to bring it back to {R['backToPct']:g} %."]
    fields = dict(role="hedge", setup="hedge", style="VERA hedge", minHoldDays=0, horizonReason="until the floor is back inside its limits",
                  case={"see": see, "wrongIf": [f"the floor leans under {R['backToPct']:g} % without the hedge"]}, rationale=[" ".join(see)],
                  facts=[{"what": "the floor's lean", "value": f"{lean * 100:+.0f} %", "kind": "model estimate", "asOf": m.date}])
    if risk < MIN_TRADE:
        book.say("limit", f"the floor leans {lean * 100:+.0f} % and her hedges already risk {R['hedgesTotalPct']:g} % of her book: she adds none")
        return None
    why = "no fresh quote for the S&P 500 fund"
    if spy:
        c, why = m.live_chain(R["marketFund"], spy["price"])
        if c:
            sp, why = tb.pick_spread(c, "bear_put_debit" if down else "bull_call_debit", "medium", m.date)
            if sp:
                per = abs(sp["delta"]) * 100 * spy["price"]
                n = min(int(risk // (sp["maxLoss"] * 100)), max(1, math.ceil(need / per)) if per else 0)
                if n >= 1:
                    raise_cash(book, m, n * sp["maxLoss"] * 100)
                    t = book.buy_spread(R["marketFund"], spy, sp, n, "the floor leans too far", **fields)
                    if t:
                        k = "/".join(f"{x['strike']:g}" for x in sorted(sp["legs"], key=lambda x: x["strike"]))
                        book.say("take", f"bought {n} S&P 500 {sp['type']} spread{'s' if n > 1 else ''} {k}, {day(sp['expiry'])}, for ${t['notional']:,.0f} - the most it can lose. {see[0]}", R["marketFund"])
                        return t
                why = f"one spread costs ${sp['maxLoss'] * 100:,.0f}, over {R['hedgePct']:g} % of her book"
    tk = R["inverseFund"] if down else R["marketFund"]
    u = fund(m, tk)
    if u:
        dollars = min(need, risk / (R["hedgeStopPct"] / 100))
        raise_cash(book, m, dollars)
        t = book.buy(tk, u, dollars, "the floor leans too far", stopPrice=round(u["price"] * (1 - R["hedgeStopPct"] / 100), 4), **fields)
        if t:
            book.say("take", f"bought ${t['notional']:,.0f} of {tk} at ${t['entryPrice']:,.2f} ({why}). {see[0]}", tk)
            return t
        why = "not enough cash for it"
    book.say("limit", f"the floor leans {lean * 100:+.0f} % and can't be hedged now: {why}, and {tk} {'has no fresh quote' if not u else 'was not bought'}")
    return None


def bills(book, m, R):
    """What the hedges don't need sits in T-bills."""
    want = book.value * (1 - R["cashPct"] / 100) - sum(num(t.get("notional")) or 0 for t in book.open() if t.get("role") == "hedge")
    have = sum(book.worth(t) for t in book.open() if t.get("role") == "bills")
    if want - have < R["billStepPct"] / 100 * book.value:
        return
    held = [t["ticker"] for t in book.open() if t.get("role") == "bills"]
    for tk in dict.fromkeys(held + list(R["billFunds"])):
        u = fund(m, tk)
        if not u:
            continue
        dv = num(u.get("dv20USD")) or (num(u.get("volumeAvg")) or 0) * u["price"]
        t = book.buy(tk, u, min(want - have, book.cash, R["maxPctOfDayVolume"] / 100 * dv if dv else 0), "T-bills", role="bills", setup="T-bills", style="VERA T-bills", minHoldDays=0,
                     horizonReason="until a hedge needs the cash", rationale=["Money no hedge needs sits in T-bills."], case={"see": ["Money no hedge needs sits in T-bills."], "wrongIf": ["a hedge needs the cash"]})
        if t:
            book.say("take", f"put ${t['notional']:,.0f} in T-bills at ${t['entryPrice']:,.2f}", tk)
            return


def run(book, m, R, on=True, kind="session"):
    """One pass, after everyone else's. Off with hedges open: nothing is bought, and the hedges go when the floor doesn't need them."""
    if m.floor is None:
        raise ValueError("the floor can't be added up")
    book.settle()
    keep, F, st = book.mark(closing=kind == "close"), m.floor, book.state
    if kind == "close":
        book.doc["floor"] = F.summary()
        return book.finish()
    bare = F.lean(without=is_hedge)
    for t in [t for t in book.open() if t.get("role") == "hedge"]:
        wrong_way = (bare > 0) != (t.get("direction") == "short" or t["ticker"] == R["inverseFund"])
        if abs(bare) * 100 < R["backToPct"] or wrong_way:
            close(book, t, "back-inside", f"without her hedges the floor leans {bare * 100:+.0f} %, inside its limits", keep)
        elif t.get("instrument") == "option" and str(t.get("optionExpiry"))[:10] <= ago(m.date, -R["exitDays"]):
            close(book, t, "expiry", f"it expires on {day(t['optionExpiry'])}", keep)
        elif t.get("instrument") == "shares" and (num(t.get("returnPct")) or 0) <= -R["hedgeStopPct"]:
            close(book, t, "stop", f"{t['returnPct']:+.1f} % from the entry: one hedge may lose {R['hedgePct']:g} % of her book", keep)
    book.checkpoint()
    lean = F.lean()
    if on and m.entries_open:
        if abs(lean) * 100 > R["leanPct"]:
            hedge(book, m, F, R, lean)
        bills(book, m, R)
    if F.stops:
        old = {(x["date"], x["trader"], x["ticker"], x["why"].split(" % ")[0]) for x in book.doc.get("stops") or []}
        new = {(x["date"], x["trader"], x["ticker"], x["why"].split(" % ")[0]): x for x in F.stops}
        book.doc["stops"] = ((book.doc.get("stops") or []) + [x for k, x in new.items() if k not in old])[-120:]
        n = sum(1 for k in new if k not in old)
        if n:
            book.say("limit", f"{n} new trade{'s' if n > 1 else ''} stopped or made smaller: " + "; ".join(f"{x['trader']} {x['ticker']} ({x['why'][6:]})" for k, x in list(new.items())[:6] if k not in old))
    s = book.doc["floor"] = F.summary()
    if m.entries_open and st.get("looked") != m.date:
        st["looked"] = m.date
        top = lambda d: next(iter(d.items()), None)
        c, x = top(s["companiesPct"]), top(s["sectorsPct"])
        book.say("scan", f"The floor: {s['books']} books, ${s['money']:,.0f}, leaning {s['leanPct']:+.0f} % with the market"
                 + (f"; the most in one company {c[0]} {c[1]:.1f} %" if c else "") + (f", in one sector {x[0]} {x[1]:+.1f} %" if x else "")
                 + f". Limits: {R['companyPct']:g} % a company, {R['sectorPct']:g} % a sector, {R['leanPct']:g} % lean")
    return book.finish()
