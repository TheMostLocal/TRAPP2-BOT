# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/floor_meeting.py
#  z413 - THE FLOOR'S MEETING (the Trading Floor, build order #10; the blueprint's step 4, "floor debate"). Once a session, at the
#  first pass that may open new trades and after everyone has traded, every open position on the floor is put to the other traders.
#  Each answers from the rules he trades by (trader_*.py, config/floor/mandates.json), on this pass's one set of prices and files:
#      VANCE   what is new: an earnings surprise, insiders buying, a new activist, a report that is days away
#      VITO    his three tests: near the high (low), up (down) a month, above (under) its 50-day average
#      VIO     cheap or dear against its sector, the cash it earns, who runs it, what can release the value
#      VON     warning signs in the company's own filings
#      VEX     a tested pattern that fired on the last session
#      VIK     what its options price in against what it has really moved
#      VINCE   his numbers, for a US regional bank or a tech company
#      VIRGIL  the sector (or the country) by its fund: against its 200-day average, and against the S&P 500
#  A view is `for` the position, `against` it, `careful` (a risk that points neither way) or `none` (he looked, his rules say
#  nothing). A trader is asked only about what is in his field. The market itself is VIRGIL's and VAN's, the whole floor VERA's:
#  her limits, and what a fall of 5, 10 and 20 % in the S&P 500 would cost.
#  NOBODY TRADES HERE, on or off, and nothing VAL decides reads it (her rules are locked, STATUS §1d): the traders don't have to be
#  switched on to be heard. The holder's own rules decide; what the others said stays on file beside it, first word included:
#      data/floor/meeting.json            the last meeting, whole
#      data/floor/meetings/<date>.jsonl   what changed since the one before, a line each (append-only)
#      data/floor/views.json              the first view each gave on a trade, and - once it is closed - who was right
#  A position opened later in the day is put to them at the next pass. A meeting that runs out of time goes on at the next pass.
#  THE SWITCH: "meeting" in config/floor/mandates.json. It never fails VAL's pass.
#
#  LOOK WITHOUT WRITING:   python pipeline/floor_meeting.py --preview
# ============================================================
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import floor as fl  # noqa: E402
import floor_risk as fr  # noqa: E402
import floor_traders as ft  # noqa: E402
import trade_book as tb  # noqa: E402
import trader_vance  # noqa: E402
import trader_vex  # noqa: E402
import trader_vik  # noqa: E402
import trader_vince  # noqa: E402
import trader_vio  # noqa: E402
import trader_virgil  # noqa: E402
import trader_vito  # noqa: E402
import trader_von  # noqa: E402
from floor_book import Book, kind_of, num, outside  # noqa: E402
from floor_read import banks_and_fed, cap1, day, files_of, finished, gap, levels, next_report, plural  # noqa: E402

SCHEMA, VIEWS = "valuatio-floor-meeting/v1", "valuatio-floor-views/v1"
FOR, AGAINST, CAREFUL, NONE = "for", "against", "careful", "none"
SHOCKS = (-5, -10, -20, 10)       # % moves of the S&P 500
LINES_MAX = 12                    # new objections said in the session minutes, a meeting
RATE = 0.04                       # the option model's interest rate, as in floor_risk


# ------------------------------------------------------------------------------------------------------- what is on the table ----
def is_up(t):
    """A position that gains when the price rises. An option's direction is its idea (a put bought on a bearish one is "short")."""
    return t.get("direction") != "short"


def words_of(t):
    """"long 4.4 shares", "short 20 shares", "a bought call 92.5, May 21, 2027", "a sold put spread 90/85, ..."."""
    if t.get("instrument") != "option":
        n = num(t.get("shares")) or 0
        return f"{'long' if is_up(t) else 'short'} {n:,.4g} {'contract' if str(t.get('ticker')).endswith('=F') else 'share'}{'' if n == 1 else 's'}"
    legs = t.get("optionLegs") or []
    if len(legs) > 1:
        k = "/".join(f"{x['strike']:g}" for x in sorted(legs, key=lambda x: x["strike"]))
        return f"{'sold' if sold(t) else 'bought'} {legs[0].get('type')} spread {k}, {day(t.get('optionExpiry'))}"
    return f"bought {t.get('optionType')} {num(t.get('optionStrike')) or 0:g}, {day(t.get('optionExpiry'))}"


def sold(t):
    """An option position that took in money."""
    return "credit" in str(t.get("optionStructure") or "")


def view(who, stance, text, facts=()):
    return {"who": who, "stance": stance, "text": cap1(text.strip()), **({"facts": [f for f in facts if f.get("value") is not None][:4]} if facts else {})}


def lean(up, good):
    """What a reading that favours a higher price means for this position."""
    return FOR if up == good else AGAINST


# ------------------------------------------------------------------------------------------------------- one trader, one name ----
# ask(m, files, R, t, u, up) -> a view. t: the position; u: its row in the books; up: it gains when the price rises.
def vance(m, files, R, t, u, up):
    tk = t["ticker"]
    good, bad = trader_vance.news_of(tk, u, m, files, R)
    nx, left = next_report(m.earnings(tk), m.date, m)
    facts = [{"what": x["kind"], "value": x["text"], "kind": "sourced", "asOf": x["date"]} for x in good + bad]
    if good and bad:
        return view("VANCE", CAREFUL, "the news points both ways: " + "; ".join(x["text"] for x in good + bad) + ".", facts)
    if good or bad:
        return view("VANCE", lean(up, bool(good)), "; ".join(x["text"] for x in good or bad) + ".", facts)
    if left is not None and left < R["minSessionsToReport"]:
        return view("VANCE", CAREFUL, f"it reports on {day(nx)}, {plural(left, 'session')} away. He holds nothing through a report.",
                    [{"what": "next report", "value": day(nx), "kind": "sourced", "asOf": m.date}])
    return view("VANCE", NONE, f"nothing new: no surprise of {R['surprisePct']:g} % or more in {R['newsSessions']:g} sessions, no insiders buying, no new activist.")


def vito(m, files, R, t, u, up):
    lv = levels(t["ticker"], u, m, files)
    if not lv:
        return view("VITO", NONE, "no closes up to the last session to test.")
    way, x = trader_vito.signal(u["price"], lv, R)
    facts = [{"what": k, "value": f"{x[f] * 100:+.1f} %", "kind": "fact", "asOf": lv["through"]}
             for k, f in (("in a month", "month"), ("from its 52-week high", "offHigh"), ("against its 50-day average", "vsAverage"))]
    say = f"{x['month'] * 100:+.0f} % in a month, {abs(x['offHigh']) * 100:.0f} % off its 52-week high, {abs(x['vsAverage']) * 100:.0f} % {'above' if x['vsAverage'] >= 0 else 'under'} its 50-day average"
    if not way:
        return view("VITO", NONE, say + ": no run he would join.", facts)
    return view("VITO", lean(up, way == "up"), f"{say}: {'rising near its high' if way == 'up' else 'falling near its low'}, a move he would {'join' if way == 'up' else 'bet against'}.", facts)


def vio(m, files, R, t, u, up):
    tk, lender = t["ticker"], u.get("sector") in R["bookValueSectors"]
    keys = ("pe", "pb") if lender else ("evEbitda",) if trader_vio.one_off(files.fund(tk)) else ("pe", "evEbitda")
    mine, mid = m.multiples(u) or {}, m.sector_mid(u.get("sector")) or {}
    have = [(k, mine[k], mid[k]) for k in keys if num(mine.get(k)) and num(mid.get(k))]
    if not have:
        return view("VIO", NONE, "no multiple to compare with its sector.")
    W, score = trader_vio.WORDS, num((m.management(tk) or [None])[0])
    say = "; ".join(f"{W[k]} {v:.1f} against {md:.1f} for the middle of its sector" for k, v, md in have)
    y, cash, end = (None, "", None) if lender else trader_vio.cash_yield(tk, u, m, files, R)
    facts = [{"what": W[k], "value": f"{v:.1f} (sector middle {md:.1f})", "kind": "model estimate", "asOf": m.date} for k, v, md in have]
    if y is not None:
        facts.append({"what": "free cash flow over market value", "value": f"{y * 100:.1f} %", "kind": "sourced", "asOf": end})
    if score is not None:
        facts.append({"what": "management score", "value": f"{score:.0f}", "kind": "model estimate", "asOf": m.date})
    earns = lender or (y is not None and y * 100 >= R["minCashYieldPct"])
    if len(trader_vio.cheap_on(u, m, R, keys)) >= (2 if lender else 1) and earns:
        if score is None or score < R["minManagementScore"]:
            why = "it has no management score" if score is None else f"its management score is {score:.0f}, she asks {R['minManagementScore']:g}"
            return view("VIO", NONE, f"cheap: {say}. But {why}.", facts)
        tr = trader_vio.triggers(tk, m, files, R)
        if tr:
            return view("VIO", lean(up, True), f"cheap: {say}{'; ' + cash if cash else ''}. What can release the value: {tr[0]['text']}.", facts)
        return view("VIO", NONE, f"cheap: {say}. But nothing on file would release the value.", facts)
    if score is not None and score < R["exitManagementScore"]:
        return view("VIO", lean(up, False), f"its management score is {score:.0f}; under {R['exitManagementScore']:g} she sells, whatever the price.", facts)
    if all(v >= md for _, v, md in have) and (lender or (y is not None and not earns)):
        low = "" if y is None else f"; free cash flow is {y * 100:.1f} % of its market value, she asks {R['minCashYieldPct']:g} %"
        return view("VIO", lean(up, False), f"dear: {say}{low}.", facts)
    return view("VIO", NONE, f"not cheap enough: {say}.", facts)


def von(m, files, R, t, u, up):
    tk = t["ticker"]
    s = trader_von.signs(tk, u, m, files, R)
    s["8-K"] = trader_von.eight_k(tk, m, files, R)
    on, told = {k: x for k, x in s.items() if x["on"]}, [k for k, x in s.items() if x["on"] is not None]
    facts = [{"what": k, "value": x["text"], "kind": "sourced", "asOf": x["end"]} for k, x in on.items()]
    say, lv = "; ".join(x["text"] for x in on.values()), levels(tk, u, m, files)
    under = lv and u["price"] < lv["m50"]
    if len(on) >= R["minSigns"] and under:
        return view("VON", lean(up, False), f"{len(on)} warning signs in its filings, and the stock is under its 50-day average: {say}.", facts)
    if on:
        return view("VON", CAREFUL if up else NONE, f"{plural(len(on), 'warning sign')} in its filings: {say}." + (" He waits for the price to fall under its 50-day average." if len(on) >= R["minSigns"] else ""), facts)
    if len(told) < 2:
        return view("VON", NONE, "too few figures on file to look for warning signs.")
    return view("VON", NONE if up else AGAINST, f"no warning sign in its filings ({len(told)} looked at)." + ("" if up else " He would not be short."))


def vex(m, files, R, t, u, up):
    ev, why = m.meeting_patterns
    if ev is None:
        return None                                          # said once, for the whole meeting
    e = next((e for e in ev if e["t"] == t["ticker"]), None)
    if e is None:
        return None                                          # no pattern on this name: nothing to say
    x = e["exp"]
    return view("VEX", lean(up, e["side"] != "sell"), f"the pattern '{trader_vex.name(e['s'])}' fired on {day(why)}: {'up' if e['side'] != 'sell' else 'down'}, {x['mean'] / 100:+.2f} % over "
                f"{R['windowSessions']:g} sessions better than the stock's own average in his test, right {x.get('hit')} % of the time.",
                [{"what": f"tested edge over {R['windowSessions']:g} sessions", "value": f"{x['mean'] / 100:+.2f} %", "kind": "model estimate", "asOf": why}])


def vik(m, files, R, t, u, up):
    iv, hv, at = trader_vik.swings(t["ticker"], u, m, files)
    if not iv or not hv:
        return None                                          # no options read for the last session
    x, option = iv / hv, t.get("instrument") == "option"
    say = f"its options price in {iv * 100:.0f} % a year, the stock has moved {hv * 100:.0f} %: {x:.2f} times"
    facts = [{"what": "priced in, 30 days", "value": f"{iv * 100:.0f} % a year", "kind": "model estimate", "asOf": at}, {"what": "moved, 20 sessions", "value": f"{hv * 100:.0f} % a year", "kind": "fact", "asOf": m.prev_session()}]
    if x >= R["sellAtRatio"]:
        nx, _ = next_report(m.earnings(t["ticker"]), m.date, m)
        if nx and gap(nx, m.date) <= 35:                     # the 30-day price holds the report's jump: nothing out of line in that
            return view("VIK", NONE, f"{say}. It reports on {day(nx)}, and that is in the price.", facts)
        if option:
            return view("VIK", FOR if sold(t) else AGAINST, f"{say}. Options on it are dear, and this position {'sold' if sold(t) else 'bought'} one.", facts)
        return view("VIK", CAREFUL, f"{say}. The option market expects a bigger move than usual, and no report is near.", facts)
    if x <= R["buyAtRatio"] and option:
        return view("VIK", AGAINST if sold(t) else FOR, f"{say}. Options on it are cheap, and this position {'sold' if sold(t) else 'bought'} one.", facts)
    return view("VIK", NONE, f"{say}. Nothing out of line.", facts)


def vince(m, files, R, t, u, up):
    tk, grp = t["ticker"], trader_vince.group_of(u, R)
    if not grp:
        return None
    f, score = trader_vince.figures(tk, u, grp, files, m.date, R), num((m.management(tk) or [None])[0])
    facts = f.get("facts") or []
    broke = f"its tangible book fell two quarters in a row (to {day(f.get('end'))})" if f.get("falling") else \
        f"its sales {'grew' if f['growth'] >= 0 else 'fell'} {abs(f['growth']) * 100:.0f} %; under {R['techExitGrowthPct']:g} % growth he sells" if grp == "tech" and num(f.get("growth")) is not None and f["growth"] * 100 < R["techExitGrowthPct"] else \
        f"its management score is {score:.0f}; under {R['minManagementScore']:g} he sells" if score is not None and score < R["minManagementScore"] else None
    if broke:
        return view("VINCE", lean(up, False), broke + ".", facts)
    if not f["ok"]:
        return view("VINCE", NONE, f"not one he would buy: {f['why']}.", facts)
    top = trader_vince.reason_at_top(files.sec(tk), m, R)
    return view("VINCE", lean(up, True), "his numbers are right: " + "; ".join(f"{x['what']} {x['value']}" for x in facts[:3]) + (f". And {top['text']}." if top["kind"] else ". No reason at the top on file."), facts)


def virgil(m, files, R, t, u, up):
    """The sector, or for a foreign company the country, by its fund. One company is not his field, its market is."""
    fund, name = m.meeting_funds["of"](u)
    x = m.meeting_funds["read"].get(fund) if fund else None
    if not x or x.get("leadPts") is None:
        return None
    pts, n, k = x["leadPts"], int(R["trendSessions"]), int(R["leadSessions"])
    say = f"{name} ({fund}) is {'above' if x['aboveAverage'] else 'under'} its {n}-day average and {abs(pts):.0f} points {'ahead of' if pts > 0 else 'behind'} the S&P 500 over {k} sessions"
    facts = [{"what": f"{fund} against the S&P 500, {k} sessions", "value": f"{pts:+.1f} points", "kind": "fact", "asOf": m.meeting_funds["through"]}]
    if x["qualifies"]:
        return view("VIRGIL", lean(up, True), f"{say}: a market he would own.", facts)
    if not x["aboveAverage"] and pts < 0:
        return view("VIRGIL", lean(up, False), f"{say}: a market he would not own.", facts)
    return view("VIRGIL", NONE, f"{say}.", facts)


ASK = {"VANCE": vance, "VITO": vito, "VIO": vio, "VON": von, "VEX": vex, "VIK": vik, "VINCE": vince, "VIRGIL": virgil}
ANY_FIELD = ("VIK", "VIRGIL")     # they read a name's options or its market: their own field check says what they TRADE


def in_field(who, R, tk, u):
    """He knows this kind of thing: the engine's own check on what he may trade, whatever the direction."""
    if who in ANY_FIELD:
        return kind_of(u) in ("stock", "fund", "leveraged fund") if who == "VIK" else kind_of(u) == "stock"
    f = R["field"]
    return any(outside(f, tk, u, how) is None for how in f["may"])


# ------------------------------------------------------------------------------------------------------- the market, the floor ----
def country_of(u):
    return str(u.get("country") or "")


def funds_read(m, R):
    """VIRGIL's funds: {"read": {fund: {aboveAverage, leadPts, qualifies}}, "of": row -> (fund, name), "through"}."""
    spy = finished(m, R["coreFund"])
    out = {"read": {}, "through": None, "of": lambda u: (None, None), "spy": spy}
    if not spy or len(spy) <= max(R["trendSessions"], R["leadSessions"]):
        return out
    names = list(R["sectorFunds"]) + list(R["countryFunds"])
    files_of(m).warm_history([(t, m.universe[t]) for t in names if t in m.universe])
    _, out["read"] = trader_virgil.rank_funds(lambda t: finished(m, t) if t in m.universe else None, spy, names, R)
    sector, country = {v: k for k, v in fr.SECTOR_FUNDS.items()}, {}
    for t, c in R["countryFunds"].items():
        if (out["read"].get(t) or {}).get("leadPts") is not None:
            country.setdefault(c, t)

    def of(u):
        c = country_of(u)
        if c == "United States":
            return sector.get(u.get("sector")), f"{u.get('sector')}"
        return (country[c], c) if c in country else (None, None)
    out.update(through=spy[-1][0], of=of)
    return out


def market_views(m, rules, F):
    """What VIRGIL and VAN say about the market, and VERA about the floor. A reading that can't be made says why."""
    out = []
    V, A = rules.get("VIRGIL"), rules.get("VAN")
    sig = banks_and_fed(m, V or A) if V or A else {}
    both = {"what": "banks and the Fed", "value": sig.get("why"), "kind": "model estimate", "asOf": str(sig.get("asOf") or "")[:10]}
    spy = m.meeting_funds["spy"]
    if V and spy and len(spy) > V["trendSessions"]:
        _, plan = trader_virgil.decide({}, spy, sig.get("weak"), V["longAbovePct"] / 100, V)
        out.append(view("VIRGIL", {"long": FOR if plan["above"] else CAREFUL, "short": AGAINST}.get(plan["mode"], CAREFUL), " ".join(plan["why"][:-1] if plan["mode"] == "long" else plan["why"]) + (f" He would be {plan['long'] * 100:.0f} % long." if plan["mode"] == "long" else "") + f" The crash signal: {sig.get('why')}.",
                        [{"what": "S&P 500 fund against its average", "value": f"{(plan['close'] / plan['average'] - 1) * 100:+.1f} %", "kind": "fact", "asOf": plan["through"]}, both]))
    if A:
        want = A["weakStockPct"] if sig.get("weak") is True else A["stockPct"]
        money = F.money
        have = sum(fr.rb.position_exposure(t, num(F._row(t).get("price")))[1] for _, t in F.positions() if kind_of(F._row(t)) != "other") / money * 100 if money > 0 else None
        if have is not None:
            say = f"the floor has {have:.0f} % of its money in stocks, longs less shorts. He would hold {want:g} %" + (", the smaller share, while banks and the Fed are both weak" if sig.get("weak") is True else "") + "."
            out.append(view("VAN", CAREFUL if have > want + A["driftPoints"] else NONE, say, [{"what": "in stocks, longs less shorts", "value": f"{have:.0f} %", "kind": "fact", "asOf": m.date}, both]))
    return out


def reprice(t, px, new, today):
    """What an option position gains, in dollars, when the stock goes from px to `new` at once: the model at each leg's own volatility
    for both prices, so a rise in volatility (which a fall brings) is not in it."""
    try:
        T = max(1, (tb._d(t.get("optionExpiry")) - tb._d(today)).days) / 365
        legs = t.get("optionLegs") or [{"type": t["optionType"], "strike": t["optionStrike"], "side": "long", "iv": t.get("optionIV")}]
        v = sum((tb.bs_price(x["type"], new, x["strike"], T, RATE, x.get("iv") or t.get("optionIV") or 0.4) - tb.bs_price(x["type"], px, x["strike"], T, RATE, x.get("iv") or t.get("optionIV") or 0.4))
                * (1 if x.get("side") == "long" else -1) for x in legs)
        return v * 100 * (num(t.get("optionContracts")) or 0)
    except (TypeError, ValueError, KeyError, AttributeError):
        return None


def stress(F):
    """What each shock of the S&P 500 does to the floor at once: every stock and fund moves by its beta (at most to zero), options are
    repriced, a future, a currency or a coin stays where it is. -> {"shocks": [...], "left": what isn't in it, "note"}"""
    out, money, left = [], F.money, []
    rows = []
    for who, t in F.positions():
        u, tk = F._row(t), str(t.get("ticker") or "").upper()
        px = num(u.get("price")) or num(t.get("lastPrice")) or num(t.get("entryPrice"))
        b = F.beta(tk, u)
        if not px or not b:
            left.append(tk)
            continue
        rows.append((who, t, tk, px, b))
    for s in SHOCKS:
        got = []
        for who, t, tk, px, b in rows:
            new = max(0.01 * px, px * (1 + b * s / 100))
            g = reprice(t, px, new, F.m.date) if t.get("instrument") == "option" else (num(t.get("shares")) or 0) * (new - px) * (1 if is_up(t) else -1)
            if g is None:
                if tk not in left:
                    left.append(tk)
                continue
            got.append((g, who, tk))
        total, by = sum(g for g, _, _ in got), {}
        for g, who, _ in got:
            by[who] = by.get(who, 0.0) + g
        worst = sorted(got)[:5] if s < 0 else sorted(got, reverse=True)[:5]
        out.append({"spx": s, "dollars": round(total), "pct": round(total / money * 100, 2) if money > 0 else None, "books": {k: round(v) for k, v in by.items()},
                    "most": [{"who": w, "ticker": k, "dollars": round(g)} for g, w, k in worst]})
    return {"shocks": out, "left": sorted(set(left)), "note": "model estimate: each stock by its beta over a year, options repriced at today's volatility, all at once and before any stop"}


def vera(m, F, R):
    """The floor added up, against her limits. They are in force only while she is switched on."""
    s = F.summary()
    x = stress(F)
    ten = next(z for z in x["shocks"] if z["spx"] == -10)
    top = [(k, v) for k, v in s["sectorsPct"].items() if abs(v) > R["sectorPct"]]
    say = f"the floor leans {s['leanPct']:+.0f} % with the market (her limit: {R['leanPct']:g} %). If the S&P 500 fell 10 % at once it would lose about ${-ten['dollars']:,.0f}, {-ten['pct']:.1f} % of its money." \
        if ten["dollars"] < 0 else f"the floor leans {s['leanPct']:+.0f} % with the market (her limit: {R['leanPct']:g} %). A 10 % fall of the S&P 500 at once would make it about ${ten['dollars']:,.0f}."
    if top:
        say += " Over her limit of " + f"{R['sectorPct']:g} % a sector: " + ", ".join(f"{k} {v:+.0f} %" for k, v in top) + "."
    over = bool(top) or abs(s["leanPct"]) > R["leanPct"]
    return view("VERA", CAREFUL if over else NONE, say, [{"what": "lean with the market", "value": f"{s['leanPct']:+.0f} %", "kind": "model estimate", "asOf": m.date},
                                                         {"what": "S&P 500 down 10 %", "value": f"{ten['pct']:+.1f} % of the floor's money", "kind": "model estimate", "asOf": m.date}]), s, x


# ------------------------------------------------------------------------------------------------------- the meeting ----
def positions(F):
    """[(trader, trade)] every open position with an id, the biggest first."""
    return sorted(((w, t) for w, t in F.positions() if t.get("id") and t.get("ticker")), key=lambda x: -fr.rb.position_exposure(x[1], num(F._row(x[1]).get("price")))[0])


def put(m, files, rules, F, who, t):
    """One position to everyone but its holder. -> its record. A trader whose files fail is left out and named."""
    tk = str(t["ticker"]).upper()
    u, up = m.universe.get(tk), is_up(t)
    row = F._row(t)
    px = num(row.get("price")) or num(t.get("lastPrice"))
    e, rev = num(t.get("entryPrice")), t.get("lastReview") or {}
    out = {"id": t["id"], "who": who, "ticker": tk, "name": t.get("name") or row.get("name"), "sector": t.get("sector"), "up": up, "what": words_of(t), "since": t.get("entryDate"),
           "price": px, "move": round((px / e - 1) * 100, 2) if px and e else None, "pct": round(fr.rb.position_exposure(t, px)[0] / F.books_value(who) * 100, 2) if F.books_value(who) else None,
           "holder": {k: v for k, v in (("decision", rev.get("decision")), ("reason", rev.get("reason")), ("score", t.get("scoreNow"))) if v is not None}, "views": []}
    if not u or not num(u.get("price")):
        return dict(out, note="no price in the books this pass: nobody was asked")
    failed = []
    for name, ask in ASK.items():
        R = rules.get(name)
        if name == who or R is None or not in_field(name, R, tk, u):
            continue
        try:
            v = ask(m, files, R, dict(t, ticker=tk), u, up)
        except TimeoutError:
            raise
        except Exception as e:                               # noqa: BLE001 - one voice's fault silences that voice, on this name
            failed.append(f"{name} ({type(e).__name__})")
            continue
        if v:
            out["views"].append(v)
    if failed:
        out["failed"] = failed
    if not out["views"]:
        out["note"] = "nobody else trades this kind of thing"
    return out


def tally(views):
    n = {s: sum(1 for v in views if v["stance"] == s) for s in (FOR, AGAINST, CAREFUL, NONE)}
    return {k: v for k, v in n.items() if v}


def compare(old, new):
    """What changed on one position since the last meeting: [{who, was, now, text}]. A trader heard for the first time counts when he
    takes a side."""
    was = {v["who"]: v["stance"] for v in (old or {}).get("views") or []}
    return [{"who": v["who"], "was": was.get(v["who"]), "now": v["stance"], "text": v["text"]} for v in new["views"]
            if v["stance"] != was.get(v["who"], NONE)] + [{"who": w, "was": s, "now": None, "text": "nothing to say any more"} for w, s in was.items()
                                                          if s != NONE and w not in {v["who"] for v in new["views"]}]


def keep_first(book, rec, m):
    """The first view each gave on a trade stays: what he said then is what he is judged by."""
    t = book["trades"].setdefault(rec["id"], {"who": rec["who"], "ticker": rec["ticker"], "up": rec["up"], "from": m.date, "price": rec["price"], "views": {}})
    for v in rec["views"]:
        if v["stance"] in (FOR, AGAINST) and v["who"] not in t["views"]:
            t["views"][v["who"]] = {"stance": v["stance"], "on": m.date, "price": rec["price"]}


def settle(book, closed):
    """The trades that are over: was he right? For = the price went the position's way from the day he spoke; against = it did not.
    Judged on the price of the thing itself, so a stop or an option's time value is not held against anyone."""
    for tid, t in book["trades"].items():
        x = closed.get(tid)
        if t.get("over") or not x:
            continue
        end = num(x.get("exitPrice")) if x.get("instrument") != "option" else num(x.get("lastPrice"))
        t["over"] = {"on": x.get("exitDate"), "price": end}
        for v in t["views"].values():
            if end and num(v.get("price")):
                mv = (end / v["price"] - 1) * (1 if t["up"] else -1)
                v["after"] = round(mv * 100, 2)
                v["right"] = mv > 0 if v["stance"] == FOR else mv < 0
    score = {}
    for t in book["trades"].values():
        for w, v in t["views"].items():
            if "right" in v:
                s = score.setdefault(w, {FOR: [0, 0], AGAINST: [0, 0]})[v["stance"]]
                s[0] += 1
                s[1] += bool(v["right"])
    book["score"] = {w: {k: {"said": n, "right": r} for k, (n, r) in s.items() if n} for w, s in sorted(score.items())}
    return book


def settings(path=None):
    """{"on", "maxSeconds"} of the rules file's "meeting"; off when it can't be read."""
    try:
        d = json.loads(Path(path or ft.MANDATES).read_text())["meeting"]
        return {"on": d.get("on") is True, "maxSeconds": min(300.0, max(5.0, float(d.get("maxSeconds") or 90)))}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {"on": False, "maxSeconds": 0.0}


def _read(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}


def due(folder, date_, ids):
    """Why a pass should open the meeting: "today's" (none yet), "more" (a position nobody was asked about), or None."""
    d = _read(Path(folder) / "meeting.json")
    if d.get("date") != date_:
        return "today's"
    return "more" if set(ids) - {p["id"] for p in d.get("positions") or []} else None


class Table(fr.Floor):
    """The floor, with what each book is worth."""

    def books_value(self, who):
        return next((v for w, _, _, v in self._docs() if w == who), None)


def hold(m, folder, mandates=None, dry=False):
    """One meeting, or what is left of today's. -> the document, or None when there was nothing to put to anyone."""
    folder, cfg = Path(folder), settings(mandates)
    if not cfg["on"]:
        return None
    t0, rules = time.monotonic(), ft.load_mandates(mandates)[0]
    books = {}
    for p in sorted((folder / "books").glob("*.json")) if (folder / "books").exists() else []:
        if p.stem in ft.TRADERS:
            books[p.stem] = Book.load(p, p.stem, m)
    journal = m.val() if m.val else {}
    F = Table(m, books, journal, rules.get("VERA") or {}, None)
    old = _read(folder / "meeting.json")
    today = old.get("date") == m.date
    done = {p["id"]: p for p in old.get("positions") or []} if today else {}
    todo = [(w, t) for w, t in positions(F) if t["id"] not in done]
    if not todo:
        return None
    readers, until = {k: getattr(m, k) for k in ("fetch_json", "history")}, t0 + cfg["maxSeconds"]
    for k, f in readers.items():
        setattr(m, k, ft._within(f, until))
    before, late, recs = {p["id"]: p for p in old.get("positions") or []}, False, []
    try:
        files = files_of(m)
        names = sorted({str(t["ticker"]).upper() for _, t in todo})
        m.meeting_funds, m.meeting_patterns = {"read": {}, "of": lambda u: (None, None), "through": None, "spy": None}, (None, "")
        try:
            files.warm("fin", "sec", names=[n for n in names if n in m.universe and kind_of(m.universe[n]) == "stock"])
            if rules.get("VIRGIL"):
                m.meeting_funds = funds_read(m, rules["VIRGIL"])
            if rules.get("VEX"):
                m.meeting_patterns = trader_vex.fired(files, m, rules["VEX"])
            for w, t in todo:
                recs.append(put(m, files, rules, F, w, t))
        except TimeoutError:
            late = True                                      # the rest is put to them at the next pass
        market = old.get("market") or [] if today else []
        risk, shocks = old.get("floor"), old.get("stress")
        if not today or not market:
            for k, f in readers.items():                     # one small file (the banks-and-Fed reading) and what is read already
                setattr(m, k, f)
            market = market_views(m, rules, F)
            if rules.get("VERA"):
                v, risk, shocks = vera(m, F, rules["VERA"])
                market.append(v)
    finally:
        for k, f in readers.items():
            setattr(m, k, f)
    if not recs and not today:
        m.log("::warning::the floor's meeting ran out of time before the first position - the next pass tries again")
        return None
    changes = [dict(c, id=r["id"], ticker=r["ticker"], holder=r["who"], up=r["up"]) for r in recs for c in compare(before.get(r["id"]), r)]
    ids = {t["id"] for _, t in positions(F)}
    all_ = [p for p in done.values() if p["id"] in ids] + recs
    doc = {"schema": SCHEMA, "asOf": m.now_iso, "date": m.date, "openedAt": old.get("openedAt") if today else m.now_iso,
           "note": "Every open position put to the other traders, on or off. Each answers from the rules he trades by; nobody trades here and VAL's decisions don't read it. for / against = for or against the "
                   "position as it is held; careful = a risk that points neither way; none = he looked and his rules say nothing.",
           "before": old.get("before") if today else old.get("date"), "market": market, "floor": risk, "stress": shocks, "patterns": None if m.meeting_patterns[0] is not None else m.meeting_patterns[1] or None,
           "positions": all_, "waiting": len(ids - {p["id"] for p in all_}), "changes": (old.get("changes") or [] if today else []) + changes}
    n = {s: sum(1 for p in all_ for v in p["views"] if v["stance"] == s) for s in (FOR, AGAINST, CAREFUL)}
    doc["counts"] = {"positions": len(all_), **n, "argued": sum(1 for p in all_ if tally(p["views"]).get(AGAINST, 0) >= 2), "backed": sum(1 for p in all_ if tally(p["views"]).get(FOR, 0) >= 2 and not tally(p["views"]).get(AGAINST))}
    if dry:
        return doc
    trades = {t["id"]: t for _, ts_, _, _ in F._docs() for t in ts_ if t.get("id")}
    kept = _read(folder / "views.json")
    kept = {"schema": VIEWS, "note": "the first view each trader gave on a trade, and who was right once it was closed: for = the price went the position's way from that day on, against = it did not.",
            "asOf": m.now_iso, "trades": kept.get("trades") or {}, "score": kept.get("score") or {}}
    for r in recs:
        if r["price"]:
            keep_first(kept, r, m)
    settle(kept, {i: t for i, t in trades.items() if t.get("status") == "closed"})
    fl.write(doc, folder / "meeting.json")
    fl.write(kept, folder / "views.json")
    if changes or not today:
        p = folder / "meetings" / f"{m.date}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            if not today:
                f.write(json.dumps({"t": m.now_iso, "meeting": m.date, "counts": doc["counts"], "market": [{k: v[k] for k in ("who", "stance", "text")} for v in market], "stress": [[x["spx"], x["pct"]] for x in (shocks or {}).get("shocks") or []]},
                                   ensure_ascii=False, separators=(",", ":")) + "\n")
            for c in changes:
                f.write(json.dumps(dict({"t": m.now_iso}, **c), ensure_ascii=False, separators=(",", ":")) + "\n")
    tell(m, doc, changes, today, late, time.monotonic() - t0)
    return doc


def tell(m, doc, changes, more, late, took):
    """The lines for the session minutes: one for the meeting, then the new objections, the holder named."""
    c, wait = doc["counts"], f", {doc['waiting']} wait for the next pass" if doc["waiting"] else ""
    m.log(f"the floor's meeting: {plural(c['positions'], 'position')} put to the others{' (more of them)' if more else ''} - {c[FOR]} views for, {c[AGAINST]} against, {c[CAREFUL]} careful; "
          f"{c['argued']} with two or more against, {c['backed']} backed by two or more{wait}")
    new = [x for x in changes if x["now"] == AGAINST]
    for x in new[:LINES_MAX]:
        m.log(f"{x['who']} · note {x['ticker']}: against {x['holder']}'s {'long' if x['up'] else 'short'}. {x['text']}")
    if not more:
        for v in doc["market"]:
            m.log(f"{v['who']} · scan: {v['text']}")
    if late:
        m.log(f"  the meeting's {took:.0f} s are used up")


def preview():
    """The meeting on today's data and the journal in this repo. Prints it; writes nothing."""
    import bot_runner as br
    now = br.NOW_UTC or br.datetime.now(br.timezone.utc)
    sess, universe = br.mh.session_now(now), br.load_universe()
    for load in (br.load_filings_and_short, br.load_management, br.load_catalysts):
        load()
    m = br.trader_market(universe, br.fresh_universe(universe, now) if sess["open"] else universe, sess, now)
    m.log = lambda *a: None
    doc = hold(m, ROOT / "data" / "floor", dry=True)
    print(json.dumps(doc, indent=1, ensure_ascii=False) if doc else "nothing to put to anyone (or the meeting is switched off)")


ROOT = ft.ROOT
if __name__ == "__main__":
    preview() if "--preview" in sys.argv else print("python pipeline/floor_meeting.py --preview")
