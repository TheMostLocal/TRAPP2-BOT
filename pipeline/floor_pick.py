# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/floor_pick.py
#  z366 - A STOCK PICKER'S DAY, the part that is the same for every one of them (VANCE, VITO, VEX, VIO, VON): take a ranked
#  list and open from it inside every limit, close a position and say why, watch the price at every pass, look at the rest
#  once a session. What to look for, how big, and when it is over stays in each trader's own file.
#    A row of the list: {"t", "u", "how": buy | short | put | call, "size": % of the book, "reason", "setup", "see": [what the
#    trader sees], "wrongIf": [what would prove it wrong], "facts": [...], "extra": {fields for the trade}, "why": None or
#    what stands in the way today, "check": () -> what stands in the way, asked only when its turn comes (it reads a file)}
# ============================================================
from itertools import islice

import risk_book as rb
import trade_book as tb
from floor_book import num
from floor_read import ago, day, files_of, months_ago


def last_sold(book):
    out = {}
    for t in book.trades:
        if t.get("status") == "closed":
            out[t["ticker"]] = max(out.get(t["ticker"], ""), str(t.get("exitDate") or ""))
    return out


def close(book, t, reason, why, keep=()):
    """Sell (or buy back) a position and say why. -> its realized P/L, or None when it can't be done now."""
    if t["id"] in keep or not book.m.quote(t["ticker"]):
        book.say("note", f"{why} - out as soon as there is a price to trade on", t["ticker"])
        return None
    r = book.sell(t, reason, why)
    if r is not None:
        verb = "bought back" if t.get("direction") == "short" and t.get("instrument") == "shares" else "sold"
        book.say("close", f"{verb} at ${t['exitPrice']:,.2f}, {t['returnPct']:+.1f} % (${r:+,.2f}): {why}", t["ticker"])
    return r


def price_exits(book, R, keep, stop, target=None, trail=None):
    """At every pass: `stop` % against the entry; `target` % for it; trail = (from, give back): once it was `from` % up, out when
    it gives back `give back` points from its best. All on the stock's own price, also for an option on it."""
    for t in book.open():
        mv, best = num(t.get("movePct")), num(t.get("bestMovePct")) or 0
        if mv is None or t["id"] in keep or t.get("role") == "balance" or not book.m.quote(t["ticker"]):
            continue
        if mv <= -stop:
            close(book, t, "stop", f"{mv:+.1f} % against the entry; the case said {stop:g} % would prove it wrong")
        elif target is not None and mv >= target:
            close(book, t, "target", f"{mv:+.1f} % the right way; the plan was to take {target:g} %")
        elif trail and best >= trail[0]:
            view = -1 if t.get("direction") == "short" else 1            # its price now and at its best, the entry being 100
            now, top = 100 + view * mv, 100 + view * best
            if (now <= top * (1 - trail[1] / 100)) if view > 0 else (now >= top * (1 + trail[1] / 100)):
                close(book, t, "trail", f"{trail[1]:g} % off its best price, which was {best:+.1f} % the right way")


def aged(m, t, sessions=None, months=None):
    """Why a position's time is up, or None."""
    if sessions is not None and m.sessions(t.get("entryDate"), m.date) >= sessions:
        return f"held {sessions:g} sessions"
    if months is not None and str(t.get("entryDate")) <= months_ago(m.date, months):
        return f"held {months:g} months"
    return None


def option_for(book, r, kind, budget):
    """The call or put trade_book would pick, on a chain read this session. The row may say for how long ("horizon": short, about
    a month; medium, two to four), at least how many days ("minDays") and past which report ("after"). -> (contract, why not)"""
    m, tk = book.m, r["t"]
    c, why = m.live_chain(tk, r["u"]["price"])
    if not c:
        return None, why
    if r.get("minDays"):
        c = dict(c, expiries=[e for e in c.get("expiries") or [] if str(e.get("expiry"))[:10] >= ago(m.date, -r["minDays"])])
    k, why = tb.pick_contract(c, "long" if kind == "call" else "short", r.get("horizon") or "short", m.date, {"date": r["after"]} if r.get("after") else None)
    if not k:
        return None, why
    if k["ask"] * 100 > budget:
        return None, f"one contract costs ${k['ask'] * 100:,.0f}, over its share of the book"
    return k, ""


def expiring(book, keep, days):
    """A bought option this close to its expiry is sold: what is left of it is time, and time runs out."""
    for t in book.open():
        if t.get("instrument") == "option" and not t.get("optionLegs") and t.get("optionExpiry") and str(t["optionExpiry"])[:10] <= ago(book.m.date, -days):
            close(book, t, "expiry", f"it expires on {day(t['optionExpiry'])}", keep)


def in_the_way(r):
    """What stands in the way of a row, its own last check included. That one is asked once."""
    if not r["why"] and r.get("check"):
        r["why"] = r.pop("check")()
    return r["why"]


def told(book, tk, else_):
    """The engine's own words for a trade it cut to nothing (his field, the floor's limits), else `else_`."""
    return next((x for k, t, x in reversed(book.said) if t == tk and k in ("limit", "note")), else_)


def options_held(book):
    """What the open bought options cost, as a share of the book."""
    return sum(num(t.get("notional")) or 0 for t in book.open() if t.get("instrument") == "option") / book.value if book.value > 0 else 0.0


def enter(book, rows, R, option_pct=None, option_total=None, room=None):
    """Open from the list, best first, inside every limit. Rows already spoken against (why) are left. option_pct: a bought
    option costs at most this % of the book, all of them together option_total %. room(row, dollars): a trader's own last word
    on the size. -> how many were opened."""
    m = book.m
    why = book.halted()
    if why:
        book.say("limit", why)
        for r in rows:
            r["why"] = r["why"] or "no new trades now"
        return 0
    sold, value, n = last_sold(book), book.value, 0
    today = sum(1 for t in book.trades if t.get("entryDate") == m.date and t.get("role") != "balance")
    held = {rb.link_key(t) for t in book.held()}
    for r in rows:
        if r["why"]:
            continue
        if today + n >= R["newPerSession"]:
            break
        if sum(1 for t in book.open() if t.get("role") != "balance") >= R["maxPositions"]:
            book.say("limit", f"{R['maxPositions']:g} positions held, the most this trader may hold")
            break
        t, u = r["t"], m.quote(r["t"])
        if rb.link_key(t) in held:
            r["why"] = "held already"
            continue
        if sold.get(t) and m.sessions(sold[t], m.date) < R["rebuySessions"]:
            r["why"] = f"closed {day(sold[t])}; {R['rebuySessions']:g} sessions pass before it may be opened again"
            continue
        if not u:
            r["why"] = "no quote under 30 minutes old"
            continue
        if in_the_way(r):
            continue
        r["u"], how = u, r["how"]
        side = -1 if how in ("short", "put") else 1
        if R.get("maxPerSector") and sum(1 for x in book.open() if x.get("sector") == u.get("sector") and (x.get("direction") == "short") == (side < 0)) >= R["maxPerSector"]:
            r["why"] = f"{R['maxPerSector']:g} positions the same way in {u.get('sector')} already"
            continue
        size = r["size"]
        extra = dict(setup=r["setup"], style=f"{book.id} {r['setup']}", case={"see": r["see"], "wrongIf": r["wrongIf"]}, facts=r["facts"], minHoldDays=0,
                     rationale=[" ".join(r["see"]), "What would prove it wrong: " + "; ".join(r["wrongIf"]) + "."],
                     mgmtAtEntry=m.management_card(t), filings=m.filings_card(t), catalyst=m.catalyst(t))
        extra.update(r.get("extra") or {})
        if how in ("call", "put"):
            budget = option_pct / 100 * value
            if option_total is not None and options_held(book) + option_pct / 100 > option_total / 100 + 1e-9:
                r["why"] = f"bought options already cost {options_held(book) * 100:.1f} % of the book, {option_total:g} % at most"
                continue
            k, no = option_for(book, r, how, budget)
            r["waits"] = not k and not m.live_chain(t, u["price"])[0]
            tr = book.buy_option(t, u, k, budget, r["reason"], **extra) if k else None
            r["why"] = None if tr else no or told(book, t, "not enough room for one contract")
        else:
            dv = num(u.get("dv20USD"))
            dollars = min(size / 100 * value, book.cash, R["maxPctOfDayVolume"] / 100 * dv if dv else 0)
            if how == "short" and R.get("maxShortPct"):
                left = R["maxShortPct"] / 100 * value - sum(num(x.get("notional")) or 0 for x in book.open() if x.get("direction") == "short" and x.get("instrument") == "shares")
                dollars = min(dollars, left)
            if room:
                dollars = min(dollars, room(r, dollars))
            tr = (book.short if how == "short" else book.buy)(t, u, dollars, r["reason"], **extra)
            r["why"] = None if tr else told(book, t, "not enough room for it now")
        if not tr:
            continue
        r["why"] = "opened"
        n += 1
        held.add(rb.link_key(t))
        what = {"buy": "bought", "short": "sold short", "call": "bought calls for", "put": "bought puts for"}[how]
        book.say("take", f"{what} ${tr['notional']:,.0f} at ${tr['entryPrice']:,.2f}, {tr['allocationPct']:.1f} % of the book. " + " ".join(r["see"][:2]), t)
    return n


def waiting(rows, R):
    """The first names in line for an option or a spread that weren't opened for want of a chain read in this session: TRAPP2-OPTIONS reads
    those chains during the session (data/floor/watch.json). One at a time: a name past the last place isn't looked into."""
    return [r["t"] for r in islice((r for r in rows if r.get("waits") or not in_the_way(r)), int(R["watchNames"]))]


def remember(book, rows, counts, right="right, not opened today"):
    """What the look found, for the book's file and the app: every name whose numbers were right, and what happened to it."""
    m = book.m
    book.doc["look"] = dict(counts, date=m.date, at=m.now_iso, names=[
        {"t": r["t"], "how": r["how"], "setup": r.get("name") or r["setup"], "price": r["u"].get("price"), "facts": [[x.get("what"), str(x.get("value"))] for x in r["facts"][:4]], "state": r["why"] or right} for r in rows[:60]])


def the_day(book, m, R, on, kind, exits_now, exits_daily, look, later=None):
    """One pass of a stock picker. Off with positions open: nothing is opened and the exits keep running.
    exits_now(keep): every pass · exits_daily(files, keep) and look(files): once a session, after 10:00 ET (look says False when
    the figures can't be read: another try at the next pass) · later(files): on the session's later passes."""
    book.settle()
    keep = book.mark(closing=kind == "close")
    if kind == "close":
        return book.finish()
    exits_now(keep)
    book.checkpoint()                                        # a stop is kept, whatever a file does further down
    st = book.state
    if m.entries_open and st.get("looked") != m.date:
        files = files_of(m)
        exits_daily(files, keep)
        book.checkpoint()
        if on and look(files) is False:
            book.say("note", "the figures can't be read this pass - another look at the next one")
            return book.finish()
        st["looked"] = m.date
    elif m.entries_open and on and later:
        later(files_of(m))
    return book.finish()
