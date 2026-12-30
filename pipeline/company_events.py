# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/company_events.py
#  z371 - OPEN TRADES WHEN A COMPANY IS BOUGHT, MERGES, CHANGES ITS TICKER, IS DELISTED OR GOES BANKRUPT.
#  Until now such a trade kept its last price for ever and waited for a person (PBRG: bought 10-28, nine days after its
#  fund had stopped trading). Collin 12-30: "if traders are trading these names in our book and there money dissapears it
#  will be a problem". This is bookkeeping: no score, size, limit or exit rule is touched.
#
#  THE RECORD is TRAPP2-ANALYTICS data/symbols/registry.json (pipeline/symbols.py): dated, sourced events per ticker, and
#  the deals announced but not closed ("pending"). An event may carry its terms:
#      deal = {cash: dollars a share, ratio: buyer's shares a share, currency, basis: filing | company | news, source, approved}
#  WHAT HAPPENS to an open trade (apply), whichever trader's book it is in - VAL's journal or a floor book, each a dict with
#  `trades`:
#    a new ticker          the trade carries over: same shares, same entry, the new symbol
#    bought for cash       closed at the deal's price on the closing date. An option: at what it is worth at that price
#    bought for shares     becomes the buyer's shares at the deal's ratio, its cost unchanged
#    cash and shares       the cash part is booked as a sale at the deal's value that day, the rest becomes the buyer's shares
#    an option there       the contract now delivers that package (OCC's rule): marked by the model on the package's price,
#                          no stop or target on it, settled at expiry
#    delisted              frozen and flagged. It carries over to its over-the-counter symbol when that has a real quote
#    a bankruptcy filing   flagged, and managed at its quote while it still trades
#    the ticker is another company's now   frozen and flagged: that price is not this trade's
#  A SHORT goes the same way with its sign turned.
#  NOTHING IS SETTLED ON A GUESS. The terms must come from the filing or the company's own release (basis), be in dollars,
#  and fit the last price the trade was marked at (FIT); anything else leaves the trade frozen at its last mark with the
#  reason on it (trade.companyEvent), every pass, in the log and in the ledger audit (a Review card). The terms go in
#  TRAPP2-ANALYTICS config/symbol_events.json; `approved` there is Collin's word that a price outside FIT is right.
#  NO NEW TRADE in a ticker whose company has stopped trading under it (Events.stopped).
#  Each event is applied once (trade.corporateActions keeps it with the numbers before). Stdlib only.
#  Offline self-test: tests/test_company_events.py.
# ============================================================
import re
from datetime import date, datetime, timezone

import trade_book as tb

BUILD = "z371"
SCHEMA = "valuatio-symbols/v1"
SETTLED_BY = ("filing", "company")            # where the terms must come from
FIT = 0.15                                    # the deal's value against the last mark: a target trades close to its price by the end
RENAME_FIT = 0.35                             # a new ticker nobody checked: its price against the last mark
DEAL = {"acquired", "merged"}
ENDED = {"renamed", "acquired", "merged", "delisted"}                         # its trading under this ticker ended that day
SOFT = {"dropped", "otc", "bankruptcy"}                                       # flagged only: it may still trade, and its quote decides
STOPPED = ENDED | {"dropped", "otc"}                                          # ... or it left the SEC's list / its exchange
QUIET = {"form", "not-listed", "company-renamed", "returned"}                 # nothing happened to a holder
MAX_AGE_DAYS = 10                             # a record older than this is still used, and the log says so
PRICE_KEYS = ("entryPrice", "entryPriceLocal", "stopPrice", "targetPrice", "peakPrice", "troughPrice", "trailStop", "lastPrice", "lastPriceLocal")
_WORDS = {"inc", "incorporated", "corp", "corporation", "co", "company", "companies", "ltd", "limited", "plc", "lp", "l", "p", "llc", "sa", "nv",
          "ag", "the", "holdings", "holding", "group", "trust", "class", "common", "stock", "and", "of", "n", "v", "s", "a", "se"}


def num(v):
    try:
        x = float(v)
        return x if x == x and abs(x) != float("inf") else None
    except (TypeError, ValueError):
        return None


def _core(name):
    return {w for w in re.sub(r"[^a-z0-9]+", " ", str(name or "").lower()).split() if w not in _WORDS}


def same_company(a, b):
    """Two spellings of one company (Brookfield Renewable Partners L.P. / Inc.): every word of the shorter is in the longer."""
    x, y = _core(a), _core(b)
    return bool(x and y and (x <= y or y <= x))


def _days(a, b):
    try:
        return (date.fromisoformat(str(b)[:10]) - date.fromisoformat(str(a)[:10])).days
    except ValueError:
        return None


class Events:
    """The record, read once a pass."""

    def __init__(self, doc=None, today=None):
        ok = isinstance(doc, dict) and doc.get("schema") == SCHEMA
        self.ok, self.asOf, self.by, self.pending = ok, (doc or {}).get("asOf") if ok else None, {}, {}
        self.age = _days(self.asOf, today) if ok and self.asOf and today else None
        for sym, rec in ((doc.get("symbols") or {}).items() if ok else ()):
            evs = [dict(e, symbol=str(sym).upper(), date=str(e["date"])[:10] if len(str(e["date"])) > 7 else str(e["date"]) + "-28")      # only the month is known
                   for e in (rec or {}).get("events") or []
                   if isinstance(e, dict) and e.get("type") and re.match(r"^\d{4}-\d{2}(-\d{2}|$)", str(e.get("date") or ""))]
            if evs:
                self.by[str(sym).upper()] = sorted(evs, key=lambda e: str(e["date"])[:10])
        for p in ((doc.get("pending") or []) if ok else ()):
            if isinstance(p, dict) and p.get("symbol"):
                self.pending[str(p["symbol"]).upper()] = p

    def _live(self, sym, day):
        """A ticker's events up to `day`, without a 'left the SEC's list' that was taken back when it returned."""
        got = [e for e in self.by.get(str(sym or "").upper(), []) if str(e["date"])[:10] <= day]
        back = max((str(e["date"])[:10] for e in got if e["type"] == "returned"), default="")
        return [e for e in got if not (e["type"] in ("dropped", "otc") and str(e["date"])[:10] <= back)]

    def last(self, sym, day):
        """The newest event of a ticker on or before `day` that says whose ticker it is."""
        got = [e for e in self._live(sym, day) if e["type"] not in QUIET and e["type"] != "bankruptcy"]
        return got[-1] if got else None

    def stopped(self, sym, day):
        """Why no new trade can be opened in this ticker on `day`, or None."""
        e = self.last(sym, day)
        return what(e) if e and e["type"] in STOPPED else None

    def during(self, sym, since, day, inclusive):
        """The first event that touches a holder of `sym` from `since` to `day`. One that only flags the trade (a bankruptcy
        filing, a ticker that left the SEC's list) gives way to one that ends its trading, whichever came first."""
        got = [e for e in self._live(sym, day) if e["type"] not in QUIET and str(e["date"])[:10] >= since
               and not (str(e["date"])[:10] == since and (not inclusive or e["type"] == "reassigned"))]
        hard = [e for e in got if e["type"] not in SOFT]
        return (hard or got[-1:] or [None])[0]


def what(e):
    """The event in a few words."""
    n, d, t = e.get("name") or e.get("symbol"), str(e.get("date"))[:10], e.get("type")
    if t == "renamed":
        return f"{n} trades as {e.get('to')} since {d}"
    if t in DEAL:
        who = e.get("by") or e.get("toName") or e.get("to") or "another company"
        return f"{n} {'merged into' if t == 'merged' else 'was bought by'} {who} on {d}"
    if t == "delisted":
        return f"{n} stopped trading on {e.get('exchange') or 'its exchange'} on {d}"
    if t == "reassigned":
        return f"{e.get('symbol')} is {n} since {d}" + (f", it was {e['was']}" if e.get("was") else "")
    if t == "bankruptcy":
        return f"{n} filed for {'Chapter ' + str(e['chapter']) + ' ' if e.get('chapter') else ''}bankruptcy on {d}"
    if t == "otc":
        return f"{n} left its exchange for the over-the-counter market by {d}"
    if t == "dropped":
        return f"{n} left the SEC's list of traded companies by {d}"
    return f"{n}: {t} {d}"


def key(e):
    return f"{e.get('symbol')}:{e.get('type')}:{str(e.get('date'))[:10]}"


def frozen(t):
    """Is this open trade held still by a company event? (no stop, target, trim or sale at a price that isn't its own)"""
    return bool((t.get("companyEvent") or {}).get("frozen"))


def line(t):
    c = t.get("companyEvent") or {}
    return f"{t.get('ticker')} {t.get('direction') or 'long'} → FROZEN at its last price (${num(t.get('lastPrice')) or num(t.get('entryPrice')) or 0:,.2f}): {c.get('why')}"


def terms(e):
    """The event's terms, or (None, what is missing)."""
    d = e.get("deal")
    if not isinstance(d, dict):
        return None, "its terms are not on record yet"
    if d.get("unclear"):
        return None, str(d["unclear"])
    cash, ratio = num(d.get("cash")), num(d.get("ratio"))
    if (cash is None or cash <= 0) and (ratio is None or ratio <= 0):
        return None, "its terms are not on record yet"
    if d.get("basis") not in SETTLED_BY or not d.get("source"):
        return None, "its terms are only in the news so far, not in a filing or the company's own release"
    if str(d.get("currency") or "USD").upper() != "USD":
        return None, f"its terms are in {d['currency']}, not dollars"
    if d.get("choice") and not d.get("approved"):
        return None, "holders could choose between cash and shares, and nobody has said which this book took"
    to = str(d.get("toTicker") or e.get("to") or e.get("byTicker") or "").upper() or None
    if ratio and not to:
        return None, "the buyer's ticker is not on record"
    return {"cash": cash or 0.0, "ratio": ratio or 0.0, "to": to, "toName": e.get("toName") or e.get("by"), "source": d.get("source"),
            "approved": bool(d.get("approved")), "note": d.get("note")}, None


def _snap(t):
    keep = ("ticker", "name", "shares", "notional", "status", "pnl", "realizedTrim", "optionMark") + PRICE_KEYS
    return {k: t.get(k) for k in keep if t.get(k) is not None}


def _record(t, e, kind, today, before, **more):
    t.setdefault("corporateActions", []).append(dict({"type": kind, "event": key(e), "date": str(e["date"])[:10], "at": today, "what": what(e),
                                                      "source": (e.get("deal") or {}).get("source") or e.get("source"), "before": before}, **more))


def _done(t, e):
    return any(a.get("event") == key(e) for a in t.get("corporateActions") or [])


def _freeze(t, e, why, today, now, hold=True, **more):
    """Hold the trade still (or, hold=False, only flag it). -> a log line when that is new."""
    old = t.get("companyEvent") or {}
    c = dict({"event": key(e), "type": e.get("type"), "date": str(e.get("date"))[:10], "why": f"{what(e)}: {why}" if why else what(e), "frozen": hold,
              "since": old.get("since") if old.get("event") == key(e) else today, "source": (e.get("deal") or {}).get("source") or e.get("source")}, **more)
    if c == old:
        return None
    t["companyEvent"], t["updatedAt"] = c, now
    return f"{t.get('ticker')}: {'frozen' if hold else 'flagged'} - {c['why']}"


def _sign(t):
    return -1 if t.get("direction") == "short" else 1


def _carry(t, e, to, name, today, now, price=None):
    before = _snap(t)
    t.setdefault("formerTickers", []).append({"ticker": t.get("ticker"), "until": str(e["date"])[:10]})
    was, t["ticker"], t["updatedAt"] = t.get("ticker"), to, now
    if name:
        t["name"] = name
    t.pop("companyEvent", None)
    t.pop("unpricedSince", None)
    t.pop("quoteDead", None)
    _record(t, e, "ticker", today, before, **{"from": was, "to": to})
    return f"{was} → {to}: the trade carries over ({what(e)})"


def _close(t, px, e, reason, note, today, now, stock=None):
    """Close at `px` on the event's date (a share trade), or an option at `px` a share with the stock at `stock`."""
    before, day = _snap(t), str(e["date"])[:10]
    if t.get("instrument") == "option":
        pl = tb.spread_pnl(t, px, fee_sides=2) if t.get("optionLegs") else tb.option_pnl(t, px, fee_sides=2)
        t.update(optionExit=round(px, 4), optionMark=round(px, 4), optionMarkAt=day, optionMarkSource="the deal's terms",
                 exitPrice=stock, returnPct=round(pl / (num(t.get("notional")) or 1) * 100, 2))
        total = pl
    else:
        sh, entry = num(t.get("shares")) or 0, num(t.get("entryPrice")) or 0
        pl = round(_sign(t) * (px - entry) * sh * (num(t.get("leverage")) or 1) - (num(t.get("fees")) or 0), 2)
        total = round(pl + (num(t.get("realizedTrim")) or 0), 2)
        t.update(exitPrice=px, sharesAtExit=round(sh, 6), lastPrice=px, returnPct=round(pl / (sh * entry) * 100, 2) if sh and entry else 0)
    for k in ("companyEvent", "unpricedSince", "quoteDead", "frozen", "stopPending", "pendingDeal"):
        t.pop(k, None)
    t.update(status="closed", exitDate=max(day, str(t.get("entryDate") or day)[:10]), exitAt=now, exitReason=reason, exitNote=note, pnl=total, realizedPL=total,
             won=total > 0, updatedAt=now)
    _record(t, e, "settled", today, before, price=px, pnl=total)
    return f"{t.get('ticker')}: closed at ${px:,.2f} a share on {t['exitDate']}, {total:+,.2f} - {note}"


def _intrinsic(t, stock):
    """What an option (or a spread, signed) is worth a share with the stock at `stock` and no time left."""
    def leg(kind, k):
        return max(0.0, (stock - k) if kind == "call" else (k - stock))
    if t.get("optionLegs"):
        return round(sum((1 if lg.get("side") == "long" else -1) * leg(lg.get("type"), num(lg.get("strike")) or 0) for lg in t["optionLegs"]), 4)
    return round(leg(t.get("optionType"), num(t.get("optionStrike")) or 0), 4)


def _swap(t, e, x, value, today, now):
    """The deal's cash part sold at the deal's value, the rest turned into the buyer's shares. The cost basis is unchanged."""
    before, was, day = _snap(t), t.get("ticker"), str(e["date"])[:10]
    sh, entry = num(t.get("shares")) or 0, num(t.get("entryPrice")) or 0
    part = x["cash"] / value if x["cash"] else 0.0
    got = 0.0
    if part:
        sold = round(sh * part, 6)
        got = round(_sign(t) * (value - entry) * sold * (num(t.get("leverage")) or 1), 2)
        t.setdefault("trims", []).append({"date": day, "at": now, "shares": sold, "price": round(value, 6), "realized": got,
                                          "reason": f"the ${x['cash']:g} a share in cash of the merger with {x['to']}",
                                          "atReturnPct": round(_sign(t) * (value / entry - 1) * 100, 2) if entry else None})
        t["realizedTrim"] = round((num(t.get("realizedTrim")) or 0) + got, 2)
    k = x["ratio"] / (1 - part)                                       # the buyer's shares for each share that was not sold
    t["shares"] = round(sh * x["ratio"], 6)
    for f in PRICE_KEYS:
        if num(t.get(f)) is not None:
            t[f] = round(num(t[f]) / k, 6)
    t["notional"] = round(t["shares"] * t["entryPrice"], 2)
    t["pnl"] = round(_sign(t) * ((num(t.get("lastPrice")) or t["entryPrice"]) - t["entryPrice"]) * t["shares"], 2)
    t.setdefault("formerTickers", []).append({"ticker": was, "until": day})
    t.update(ticker=x["to"], tickerSince=day, updatedAt=now)
    if x["toName"]:
        t["name"] = x["toName"]
    for f in ("companyEvent", "unpricedSince", "quoteDead", "frozen", "stopPending", "pendingDeal", "lastMarketCap", "priceAnomaly"):
        t.pop(f, None)
    _record(t, e, "swap", today, before, **{"from": was, "to": x["to"], "cash": x["cash"] or None, "ratio": x["ratio"], "value": round(value, 6), "realized": got or None})
    return (f"{was} → {x['to']}: {sh:g} shares became {t['shares']:g} at {x['ratio']:g} a share"
            + (f", and ${x['cash']:g} a share in cash booked {got:+,.2f}" if part else "") + f" ({what(e)})")


def _package(t, x, e, price, today, now, day_price=None):
    """An option whose stock was swapped: it delivers the package now. -> a log line when it settles or is new."""
    exp = str(t.get("optionExpiry") or "")[:10]
    over = bool(exp and today >= exp)
    buyer = price(x["to"], exp if over else None) if price else None
    if buyer is None:
        return _freeze(t, e, f"its option delivers {x['ratio']:g} {x['to']}" + (f" and ${x['cash']:g}" if x["cash"] else "") + f" a share now, and {x['to']} has no price this pass", today, now)
    spot = x["cash"] + x["ratio"] * buyer
    if over:
        return _close(t, _intrinsic(t, spot), e, "expiry", f"expired on the merger's package, {x['ratio']:g} {x['to']}"
                      + (f" and ${x['cash']:g}" if x["cash"] else "") + f" a share, worth ${spot:,.2f}", today, now, stock=round(spot, 4))
    v, _, _ = tb.spread_value(t, None, spot, today) if t.get("optionLegs") else tb.option_mark(t, None, spot, today)
    if v is not None:
        t.update(optionMark=round(v, 4), optionMarkAt=today, optionMarkSource="model on the merger's package", lastPrice=round(spot, 4))
        t["pnl"] = tb.spread_pnl(t, v) if t.get("optionLegs") else tb.option_pnl(t, v)
        t["returnPct"] = round(t["pnl"] / (num(t.get("notional")) or 1) * 100, 2)
    return _freeze(t, e, f"its option delivers {x['ratio']:g} {x['to']}" + (f" and ${x['cash']:g}" if x["cash"] else "")
                   + " a share now; marked by the model on that, settled at expiry", today, now, settles=exp or None)


def _deal(t, e, today, now, price):
    x, missing = terms(e)
    if missing:
        return _freeze(t, e, missing, today, now)
    if str(t.get("currency") or "USD").upper() != "USD":
        return _freeze(t, e, f"the trade is in {t['currency']} and the terms are in dollars", today, now)
    inst, day = t.get("instrument") or "shares", str(e["date"])[:10]
    if inst not in ("shares", "option"):
        return _freeze(t, e, f"a {inst} line is not settled by itself", today, now)
    if inst == "option" and x["ratio"]:
        return _package(t, x, e, price, today, now)
    value = x["cash"]
    if x["ratio"]:
        buyer = price(x["to"], day) if price else None
        if buyer is None:
            return _freeze(t, e, f"{x['to']}'s price on {day} is not known yet", today, now)
        value = x["cash"] + x["ratio"] * buyer
    last = num(t.get("lastPrice")) or num(t.get("entryPrice"))
    if last and not x["approved"] and abs(value / last - 1) > FIT:
        return _freeze(t, e, f"the terms are worth ${value:,.2f} a share and the last price was ${last:,.2f}, too far apart to settle without a look", today, now)
    if x["ratio"]:
        return _swap(t, e, x, value, today, now)
    note = f"{what(e)} for ${x['cash']:g} a share in cash"
    if inst == "option":
        return _close(t, _intrinsic(t, x["cash"]), e, "bought out", note, today, now, stock=x["cash"])
    return _close(t, x["cash"], e, "bought out", note, today, now)


def _one(t, e, today, now, price):
    kind = e["type"]
    if kind == "reassigned":
        if same_company(e.get("was"), e.get("name")):
            return None                                               # one company, re-registered: its price is still this trade's
        return _freeze(t, e, "that price is another company's, and what happened to this one is not on record", today, now)
    if kind == "renamed":
        to = str(e.get("to") or "").upper()
        if not to:
            return _freeze(t, e, "the new ticker is not on record", today, now)
        if terms(e)[0] and terms(e)[0]["ratio"]:
            return _deal(t, e, today, now, price)
        if not e.get("checked"):                                      # only the SEC's list says so: the price must agree
            last, px = num(t.get("lastPrice")) or num(t.get("entryPrice")), price(to, None) if price else None
            if px is None:
                return _freeze(t, e, f"{to} has no price yet to check it against", today, now)
            if (t.get("instrument") or "shares") == "shares" and last and abs(px / last - 1) > RENAME_FIT:
                return _freeze(t, e, f"{to} trades at ${px:,.2f} and the last price was ${last:,.2f}: a split or another class of shares, to be looked at", today, now)
        return _carry(t, e, to, e.get("toName"), today, now)
    if kind in DEAL:
        return _deal(t, e, today, now, price)
    if kind == "delisted":
        if terms(e)[0]:                                               # a fund that paid out its holders
            return _deal(t, e, today, now, price)
        otc = str(e.get("otc") or "").upper()
        if otc and price and price(otc, None) is not None and (t.get("instrument") or "shares") == "shares":
            return _carry(t, e, otc, None, today, now)
        return _freeze(t, e, "there is no market price to mark it at" + (f" ({otc} has no quote either)" if otc else ""), today, now)
    if kind == "bankruptcy":                                          # its shares can go on trading: managed at their quote
        return _freeze(t, e, "still managed at its quote; its shares are often worth nothing in the end", today, now, hold=False)
    return _freeze(t, e, "what happened to it is not confirmed yet", today, now, hold=False)      # dropped, otc: the quote still decides


def apply(doc, events, today, price=None, log=print, now_iso=None):
    """Every open trade in doc["trades"] against the record. price(ticker, day): the last close on or before `day`; with None,
    the price now; None when there is none. -> the log lines of what changed (nothing changed: an empty list)."""
    now = now_iso or datetime.now(timezone.utc).isoformat(timespec="seconds")
    out = []
    if events is None or not events.ok:
        return out
    for t in doc.get("trades") or []:
        if t.get("status") != "open" or not t.get("ticker"):
            continue
        n0 = len(out)
        try:
            for _ in range(6):                                        # PARA → PSKY → SKYD
                sym, since = str(t["ticker"]).upper(), str(t.get("tickerSince") or t.get("entryDate") or "")[:10]
                moved = bool(t.get("formerTickers"))
                if moved:
                    since = max(since, str(t["formerTickers"][-1].get("until") or "")[:10])
                gone = None if moved else events.last(sym, since)
                if gone and gone["type"] in ENDED and str(gone["date"])[:10] < since:
                    ln = _freeze(t, gone, f"the trade was opened on {since}, after that: no such fill was possible", today, now, dead=True)
                    if ln:
                        out.append(ln)
                    break
                e = events.during(sym, since, today, inclusive=not moved)
                while e is not None and (_done(t, e) or (e["type"] == "reassigned" and same_company(e.get("was"), e.get("name")))):
                    e = events.during(sym, str(e["date"])[:10], today, inclusive=False)
                if e is None:
                    if t.get("companyEvent"):                         # taken back or corrected in the record
                        out.append(f"{sym}: no company event on record any more - managed as usual")
                        t.pop("companyEvent")
                        t["updatedAt"] = now
                    break
                ln = _one(t, e, today, now, price)
                if ln:
                    out.append(ln)
                if t.get("status") != "open" or t.get("companyEvent"):
                    break
        except Exception as x:                                        # noqa: BLE001 - one odd record never stops the others
            log(f"::warning::company events: {t.get('ticker')} not looked at ({type(x).__name__}: {x})")
        p = events.pending.get(str(t.get("ticker") or "").upper()) if t.get("status") == "open" else None
        want = {k: p.get(k) for k in ("by", "byTicker", "cash", "ratio", "announced", "expected", "form", "text", "source") if p.get(k) is not None} if p else None
        if want != t.get("pendingDeal"):
            if want:
                t["pendingDeal"] = want
                out.append(f"{t['ticker']}: a deal is announced and not closed - {want.get('text') or want.get('by') or 'see the filing'}")
            else:
                t.pop("pendingDeal", None)
            t["updatedAt"] = now
        for ln in out[n0:]:
            log("  company event: " + ln)
    return out


def summary(events, doc):
    """The pass's line on the held names."""
    op = [t for t in doc.get("trades") or [] if t.get("status") == "open"]
    fz, pend = [t for t in op if frozen(t)], [t for t in op if t.get("pendingDeal")]
    if events is None or not events.ok:
        return "company events: the record could not be read this pass - open trades are managed as before"
    old = f" · the record is {events.age} days old" if (events.age or 0) > MAX_AGE_DAYS else ""
    return (f"company events: {len(events.by)} tickers with a history, {len(events.pending)} deals announced · {len(op)} open trades: "
            f"{len(fz)} frozen" + (f" ({', '.join(str(t['ticker']) for t in fz)})" if fz else "")
            + f", {len(pend)} with a deal announced" + (f" ({', '.join(str(t['ticker']) for t in pend)})" if pend else "") + old)
