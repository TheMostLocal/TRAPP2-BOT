# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/trader_van.py
#  z366 - VAN: the mix matters more than any one pick, and keeping capital comes first (the Trading Floor, build order #10;
#  rules approved by Collin 2026-12-26, TRAPP2-FIRM ROSTER.md; the numbers are data: config/floor/mandates.json). Funds only.
#    THE MIX   50 % stock funds (the S&P 500 fund and the 11 sector funds), 35 % bond funds (Treasuries and corporates, half
#              each), 5 % gold, 10 % T-bills. No fund above 25 %
#    CUTS      stock funds to 30 % only while banks and the Fed are BOTH weak - the money goes to T-bills - and goes back when
#              either clears. A reading that is missing or old changes nothing
#    TRADES    when a group is 5 points off its target; at most 10 points of the book in 30 days; what he bought stays 3 months,
#              unless that signal has just turned. The first mix is bought at once: there is nothing to move yet
#    REVIEW    8 % below his high he adds nothing and writes Collin a review
#  plan() is the whole rule and reads nothing but its arguments.
# ============================================================
from floor_book import MIN_TRADE, num
from floor_read import ago, banks_and_fed, day, months_ago
import risk_book as rb

ID = "VAN"
GROUPS = ("stocks", "bonds", "gold", "bills")
WORDS = {"stocks": "stock funds", "bonds": "bond funds", "gold": "gold", "bills": "T-bills"}


def targets(weak, R):
    """What share of the book each group should be."""
    cut = R["stockPct"] - R["weakStockPct"] if weak else 0
    return {"stocks": (R["stockPct"] - cut) / 100, "bonds": R["bondPct"] / 100, "gold": R["goldPct"] / 100, "bills": (R["billPct"] + cut) / 100}


def split(group, share, R, funds):
    """A group's share over its funds: {ticker: share}. funds: {"gold": the gold fund he uses, "bills": [T-bill funds with a quote]}."""
    top = R["maxFundPct"] / 100
    if group == "stocks":
        core = share * R["corePct"] / R["stockPct"]
        return dict({t: (share - core) / len(R["sectorFunds"]) for t in R["sectorFunds"]}, **{R["coreFund"]: core})
    if group == "bonds":
        return {t: share / len(R["bondFunds"]) for t in R["bondFunds"]}
    if group == "gold":
        return {funds["gold"]: share} if funds.get("gold") else {}
    out, left = {}, share
    for t in funds.get("bills") or []:                       # the first one up to the most a fund may be, the rest in the next
        out[t] = min(top, left)
        left -= out[t]
    return {t: v for t, v in out.items() if v > 0}


def plan(have, want, moved, opening, R):
    """What to move today, in shares of the book: {group: + to buy / - to sell}, or {} while every group is inside the band.
    have / want: {group: share}; moved: what he has moved in the last 30 days; opening: the first mix isn't bought yet."""
    off = {g: want[g] - have.get(g, 0.0) for g in GROUPS}
    if opening:
        return {g: v for g, v in off.items() if v > 0}
    if max(abs(v) for v in off.values()) < R["driftPoints"] / 100 - 1e-9:
        return {}
    room = max(0.0, R["maxMovePct"] / 100 - moved)
    over, under = {g: -v for g, v in off.items() if v < 0}, {g: v for g, v in off.items() if v > 0}
    a, b, cash = sum(over.values()), sum(under.values()), max(0.0, 1 - sum(have.values()))
    sell = min(room, a, max(0.0, b - cash)) if a else 0.0
    buy = min(room, b, sell + cash) if b else 0.0
    return {g: v for g, v in dict({g: -v / a * sell for g, v in over.items() if sell > 1e-9}, **{g: v / b * buy for g, v in under.items() if buy > 1e-9}).items()}


# ----------------------------------------------------------------------------------------------------------- the pass ----
def quote_of(m, tk):
    u = m.quote(tk)
    if u:
        return u
    try:
        return m.direct(tk)                                  # BIL and GLD are in the laptop's book only: with that one off, Yahoo's own quote
    except Exception as e:                                   # noqa: BLE001 - then the next fund on the list
        m.log(f"  {tk}: no direct quote ({type(e).__name__})")
        return None


def group_of(tk, R):
    return ("stocks" if tk == R["coreFund"] or tk in R["sectorFunds"] else "bonds" if tk in R["bondFunds"] else "gold" if tk in R["goldFunds"] else "bills")


def shares_of(book, R):
    out = {}
    for t in book.open():
        g = group_of(t["ticker"], R)
        out[g] = out.get(g, 0.0) + book.worth(t) / book.value
    return out


def moved_lately(book, m):
    """The points of the book moved in the last 30 days (the first mix doesn't count)."""
    return sum(x["points"] for x in book.state.get("moves") or [] if x["date"] > ago(m.date, 30)) / 100


def choose_funds(book, m, R):
    """The gold and T-bill funds to use: the one he holds, else the first on the list with a quote."""
    held = book.held()
    gold = next((t for t in R["goldFunds"] if t in held), None) or next((t for t in R["goldFunds"] if quote_of(m, t)), None)
    return {"gold": gold, "bills": [t for t in R["billFunds"] if t in held or quote_of(m, t)]}


def in_fund(book, tk):
    return sum(book.worth(t) for t in book.open() if t["ticker"] == tk) / book.value


def sell_down(book, m, g, share, R, turned, why):
    """Sell `share` of the book out of a group, each fund towards its size in what is left, the oldest lots first. -> the share sold."""
    old, got = months_ago(m.date, R["minHoldMonths"]), 0.0
    names = sorted({t["ticker"] for t in book.open() if group_of(t["ticker"], R) == g})
    after = split(g, max(0.0, sum(in_fund(book, tk) for tk in names) - share), R, choose_funds(book, m, R))
    over = {tk: max(0.0, in_fund(book, tk) - after.get(tk, 0.0)) for tk in names}
    total = sum(over.values())
    for tk in sorted((tk for tk in names if over[tk] > 0), key=lambda x: -over[x]):
        u, left = m.quote(tk), over[tk] / total * share
        if left * book.value < MIN_TRADE:
            continue
        if not u:
            book.say("note", "no quote under 30 minutes old: sold at the next session's look", tk)
            continue
        for t in sorted((t for t in book.open() if t["ticker"] == tk), key=lambda t: str(t.get("entryAt"))):
            if str(t.get("entryDate")) > old and not turned:
                book.say("note", f"bought {day(t['entryDate'])}: what he buys stays {R['minHoldMonths']:g} months, unless the banks-and-Fed signal turns", tk)
                break                                        # the lots after it are younger still
            cut = min(left, book.worth(t) / book.value)
            if cut * book.value < 1:
                break
            r = book.trim(t, cut * book.value / u["price"], why)
            if r is None:
                break
            got, left = got + cut, left - cut
            book.say("trim" if t["status"] == "open" else "close", f"sold {cut * 100:.1f} % of the book at ${u['price']:,.2f} (${r:+,.2f}): {why}", tk)
    return got


def buy_up(book, m, g, share, R, sig, why):
    """Buy `share` of the book into a group, each fund towards its size. -> (the share bought, whether everything had a quote)."""
    funds, target = choose_funds(book, m, R), targets(book.state.get("weak"), R)[g]
    now = sum(in_fund(book, t) for t in book.held() if group_of(t, R) == g)
    after = split(g, now + share, R, funds)
    if not after:
        book.say("note", f"no fund for {WORDS[g]} has a quote: tried again later")
        return 0.0, False
    short = {tk: max(0.0, min(w, R["maxFundPct"] / 100) - in_fund(book, tk)) for tk, w in after.items()}
    while sum(1 for v in short.values() if v > 0) > 1 and min(v for v in short.values() if v > 0) / sum(short.values()) * share * book.value < MIN_TRADE:
        short.pop(min((tk for tk in short if short[tk] > 0), key=lambda x: short[x]))          # too little for all of them: the ones furthest under
    total, got, whole = sum(short.values()), 0.0, True
    for tk in sorted((tk for tk in short if short[tk] > 0), key=lambda x: -short[x]):
        part = min(short[tk] / total * share, R["maxFundPct"] / 100 - in_fund(book, tk))
        if part * book.value < MIN_TRADE:
            continue
        u = quote_of(m, tk)
        if not u or rb.dead_quote(u):
            whole = False
            book.say("note", "no quote under 30 minutes old: bought at the next pass that has one", tk)
            continue
        dv = num(u.get("dv20USD")) or (num(u.get("volumeAvg")) or 0) * u["price"]
        see = [f"{WORDS[g][0].upper() + WORDS[g][1:]} are {target * 100:.0f} % of the mix, {after[tk] * 100:.1f} % of the book in this fund.", f"The signal: {sig['why']}."]
        wrong = [f"nothing about one fund: he trades when a group is {R['driftPoints']:g} points off its target", f"banks and the Fed both weak: stock funds go down to {R['weakStockPct']:g} %"]
        t = book.buy(tk, u, min(part * book.value, book.cash, R["maxPctOfDayVolume"] / 100 * dv if dv else 0), why, group=g, setup=WORDS[g], style=f"VAN {WORDS[g]}",
                     minHoldDays=round(R["minHoldMonths"] * 30.44), case={"see": see, "wrongIf": wrong}, rationale=[" ".join(see)], horizonClass="long", horizonReason="months to years",
                     facts=[{"what": "its place in the mix", "value": f"{after[tk] * 100:.1f} %", "kind": "fact", "asOf": m.date}])
        if t:
            got += t["notional"] / book.value
            book.say("take", f"bought ${t['notional']:,.0f} at ${t['entryPrice']:,.2f}, to {in_fund(book, tk) * 100:.1f} % of the book ({WORDS[g]})", tk)
    return got, whole


def run(book, m, R, on=True, kind="session"):
    """One pass; he looks once a session. Off with funds held: nothing is bought, and stock funds are still cut when the signal says so."""
    book.settle()
    book.mark(closing=kind == "close")
    st = book.state
    if kind == "close" or not m.entries_open or st.get("looked") == m.date:
        return book.finish()
    sig = banks_and_fed(m, R)
    if sig["weak"] is not None and bool(sig["weak"]) != bool(st.get("weak")):
        st.update(weak=bool(sig["weak"]), turnedOn=m.date)
        book.say("limit", f"the banks-and-Fed signal turned: {sig['why']}. Stock funds go to {targets(st['weak'], R)['stocks'] * 100:.0f} % of the book, at most {R['maxMovePct']:g} points in 30 days")
    want, have = targets(st.get("weak"), R), shares_of(book, R)
    opening = not st.get("opened")
    if st.get("turnedOn") and all(abs(want[g] - have.get(g, 0)) < R["driftPoints"] / 100 for g in GROUPS):
        st.pop("turnedOn")                                   # the mix is where the signal wants it
    turned, stop = bool(st.get("turnedOn")) and not opening, book.halted()
    todo = plan(have, want, moved_lately(book, m), opening, R)
    protect = turned and st.get("weak")
    if (stop or not on) and not protect:                     # nothing may be bought, so nothing is sold to pay for it either
        if todo and stop:
            book.say("limit", f"{stop}: the mix stays as it is")
        todo = {}
    why = "the first mix" if opening else "the banks-and-Fed signal turned" if turned else "back to the mix"
    sold, bought, whole = 0.0, 0.0, True
    for g in sorted((g for g in todo if todo[g] < 0), key=lambda g: todo[g]):                  # sales first: they pay for the buys
        sold += sell_down(book, m, g, -todo[g], R, turned, why)
    if sold:
        book.checkpoint()
    if on and not stop:
        buys = {g: v for g, v in todo.items() if v > 0}
        free = max(0.0, book.cash / book.value)
        size = min(sum(buys.values()), free)
        for g in sorted(buys, key=lambda g: -buys[g]):
            b, ok = buy_up(book, m, g, buys[g] / sum(buys.values()) * size, R, sig, why)
            bought, whole = bought + b, whole and ok
        idle = book.cash / book.value - R["cashPct"] / 100
        if not opening and not todo and idle > 0:            # dividends pile up as cash: into the group furthest under its size
            buy_up(book, m, max(GROUPS, key=lambda g: want[g] - have.get(g, 0)), idle, R, sig, "dividends put to work")
        if opening and (whole or st.setdefault("openingSince", m.date) < m.date):
            st["opened"] = m.date                            # a fund that had no quote for a day is bought by the rule from now on
    if not opening and max(sold, bought) > 0:
        st["moves"] = [x for x in st.get("moves") or [] if x["date"] > ago(m.date, 90)] + [{"date": m.date, "points": round(max(sold, bought) * 100, 3)}]
    if st.get("opened") or not on or stop:
        st["looked"] = m.date                                # until the first mix is whole he tries at every pass
    now = shares_of(book, R)
    book.doc["mix"] = {"date": m.date, "want": {g: round(want[g] * 100, 2) for g in GROUPS}, "have": {g: round(now.get(g, 0) * 100, 2) for g in GROUPS}, "signal": sig,
                       "movedLast30Days": round(moved_lately(book, m) * 100, 2)}
    book.say("scan", "The mix: " + " · ".join(f"{WORDS[g]} {now.get(g, 0) * 100:.1f} % (wants {want[g] * 100:.0f} %)" for g in GROUPS) + f". The signal: {sig['why']}. "
             + ("The first mix is bought" if opening and bought else f"Moved {max(sold, bought) * 100:.1f} points: {why}" if max(sold, bought) > 0 else "Nothing to move"))
    return book.finish()
