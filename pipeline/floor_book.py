# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/floor_book.py
#  z360 - ONE TRADER'S OWN BOOK (the Trading Floor, build order #10; owner 12-22: "they should all have their own book").
#  VAL's book is the runner's journal and stays as it is. Every other trader keeps one of these:
#  data/floor/books/<ID>.json - its own trades, cash, curve, limits and memory. No book reads another.
#    * PAPER ONLY: a trade is an entry in the file at this pass's quote. Nothing here can send an order anywhere.
#    * the fills and the arithmetic are VAL's: shares at the pass's fresh quote, 5 bps on the way in, the runner's own
#      realized_pnl() at the exit, a spread's long leg at the ask and short leg at the bid, $0.65 a contract a leg a side,
#      and the same ledger rule (trade_sync.ledger_bankroll: start + trims + exits + dividends)
#    * a trade never uses money the book doesn't have. Bought shares, options and spreads can lose what they cost; a sold spread
#      puts up the most it can lose; a short sale puts up its full value, as in VAL's book, and only in a stock VAL could
#      short (risk_book.shortable). No borrowing fee is charged on shorts, as in hers.
#    * EVERY BOOK IS OPEN, EACH TRADER KEEPS TO HIS FIELD (owner 12-30 1414 ET: "Open all books to all of the traders, some
#      should know not to trade what they are not guided into"): z366. A trader may look at every row of every book; outside()
#      holds each trade against his field - what he may do and in what (mandates.json, "field") - in one place, before the
#      money. A rule of his own that strays is refused here and written down.
#    * the floor's limits, when VERA is switched on, are asked before the money too (Market.gate, floor_risk.py)
#    * splits and dividends come from Yahoo's record through VAL's corporate_actions, in a file of the floor's own
#      (data/floor/corporate_actions.json), so her cache is not touched
#    * a held name with a split-like jump nobody confirms, or a quote that isn't trading, is FROZEN: no exit at that price
#    * its limits are its own (config/floor/mandates.json): a day down more than its halt stops new trades until the next
#      session; far enough below its high it adds nothing and writes a review
#    * its memory is its own closed trades, sorted by what opened them. It is a record: no rule reads it back.
#  Closed trades are never removed.
# ============================================================
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import company_events as ce
import corporate_actions as ca
import risk_book as rb
import trade_book as tb
import trade_sync as ts

SCHEMA = "valuatio-floor-book/v1"
MIN_TRADE = 200.0                 # dollars: a smaller order is not worth a line in the book
CHAIN_MAX_MIN = 30                # an option trades on a chain read this session, at most this many minutes ago (the guard for every quote)
# what a trader may do (the "may" of his field)
BUY, SHORT, CALL, PUT, DEBIT, CREDIT = "buy shares", "short shares", "buy calls", "buy puts", "buy spreads", "sell spreads"
MAX_NOTES, MAX_REVIEWS = 60, 40


def num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x and x not in (float("inf"), float("-inf")) else None


def pct(x, nd=1):
    return "-" if x is None else f"{x * 100:.{nd}f} %"


def side_of(t):
    """-1 for a short sale of shares, else 1 (an option's or a spread's own numbers carry its direction)."""
    return -1 if t.get("instrument") != "option" and t.get("direction") == "short" else 1


def kind_of(u):
    """What a row of a book is: "stock", "fund", "leveraged fund", or "other" (a future, a currency, a coin, an index)."""
    if not rb.equity_like(u):
        return "other"
    x = rb.etp_exposure(u)
    if x and abs(x["lev"]) != 1:
        return "leveraged fund"
    return "fund" if x or rb.fund_reason(u) else "stock"


def outside(field, tk, u, how):
    """Why this trade is outside a trader's field, or None. field (config/floor/mandates.json): may - what he may do; kinds -
    stock / fund / leveraged fund; country; of - for a stock: one of these industries or sectors; funds - for a fund: one of
    these tickers; leverage - for a leveraged fund: these multiples, on the stock market only."""
    f = field or {}
    if how not in (f.get("may") or []):
        return f"to {how} is not something this trader does"
    if u.get("repo") and f.get("books") and u["repo"] not in f["books"]:
        return f"the book {u['repo']} is closed to the traders"
    if how in (CREDIT, DEBIT) and f.get("spreadsOn") == "any full chain":
        return None if kind_of(u) != "other" else "not a stock or a fund"
    k = kind_of(u)
    if k not in (f.get("kinds") or []):
        return f"a {k} is outside this trader's field" if k != "other" else "a future, a currency, a coin or an index is outside this trader's field"
    if k == "stock":
        if f.get("country") and str(u.get("country") or "") != f["country"]:
            return f"not a {f['country']} company"
        of = f.get("of")
        if of and not any(all(str(u.get(a) or "") == b for a, b in x.items()) for x in of):
            return f"{u.get('industry') or u.get('sector') or 'its business'} is outside this trader's field"
    elif k == "fund":
        if tk not in (f.get("funds") or []):
            return "a fund that is not on this trader's list"
    else:
        x = rb.etp_exposure(u) or {}
        if x.get("lev") not in (f.get("leverage") or []) or x.get("underlying") != "equity":
            return "a leveraged fund outside this trader's field"
    return None


class Market:
    """What a pass hands every trader: the prices VAL just traded on and the runner's own readers. Filled by
    bot_runner.run_traders(); a test fills it by hand."""

    def __init__(self, **kw):
        self.universe, self.fresh, self.sess, self.date = {}, {}, {}, None
        self.now = None                          # datetime, UTC
        self.raw = ""                            # https://raw.githubusercontent.com/<owner>
        self.log = print
        self.fetch_json = lambda url, timeout=30: None
        self.history = lambda ticker, repo: None               # [(date, close)] oldest first
        self.chain = lambda ticker: None                       # the option chain, as VAL reads it
        self.filings = lambda ticker: {}                       # data/sec/index.json's row (red30, insider ...)
        self.filings_card = lambda ticker: None
        self.management = lambda ticker: None                  # [score, label, evidence] - None when stale or unknown
        self.management_card = lambda ticker: None
        self.catalyst = lambda ticker: None
        self.earnings = lambda ticker: None                    # the calendar's row: {"next": ..., "q": the last report ...}
        self.multiples = lambda u: {}                          # a company's {pe, ps, pb, evEbitda}, as VAL reads them
        self.sector_mid = lambda sector: {}                    # the same four: the middle of a sector's prices
        self.files = None                                      # floor_read.files_of(): what was read this pass, for everyone
        self.covering = False                                  # the tape shows shorts being covered (VAL's z206 reading)
        self.val = None                                        # () -> VAL's journal as it is on disk: read, never written
        self.gate = None                                       # VERA's limits: (book, ticker, row, dollars, signed exposure) -> (dollars, why)
        self.floor = None                                      # floor_risk.Floor: every book added up
        self.no_long_items = {}
        self.renamed = lambda u: False
        self.realized_pnl = None
        self.fee_bps = 0.0005
        self.day_status = None
        self.price_missing = lambda doc: None                  # held names no book priced: Yahoo's own quote (price only)
        self.direct = lambda ticker: None                      # one fund no book prices: Yahoo's own quote and dollar volume
        self.fx_of = lambda ccy: 1.0
        self.actions = None                                    # corporate_actions.Store (the floor's own file)
        self.company = None                                    # company_events.Events: bought, merged, renamed, delisted (z371)
        self.company_price = None                              # price(ticker, day) for it
        self.entries_open, self.entries_why = False, ""
        self.__dict__.update(kw)

    @property
    def now_iso(self):
        return self.now.isoformat(timespec="seconds")

    def quote(self, ticker, closing=False):
        """The row a trade may use now (a quote at most 30 minutes old); closing: the day's last price, to mark with."""
        t = str(ticker or "").upper()
        return self.fresh.get(t) or (self.universe.get(t) if closing else None)

    def live_chain(self, ticker, price):
        """The option chain, when it was read in this session, at most CHAIN_MAX_MIN minutes ago, and belongs to today's price:
        the only kind a new option trade may use. -> (chain or None, why not)"""
        c = self.chain(ticker)
        if not isinstance(c, dict):
            return None, "no option chain on file"
        at = read_iso(c.get("asOf"))
        if tb.chain_day(c) != self.date or at is None:
            return None, "its option quotes are from an earlier session"
        old = (self.now - at).total_seconds() / 60
        if old > CHAIN_MAX_MIN:
            return None, f"its option quotes are {old:.0f} minutes old"
        return (c, "") if tb.chain_usable(c, price) else (None, "its option chain doesn't match the stock's price")

    def sessions(self, d0, d1):
        """NYSE sessions after d0 up to and including d1."""
        return tb.sessions_between(d0, d1, self.day_status)

    def prev_session(self):
        """The session before today (ISO)."""
        d = date.fromisoformat(self.date)
        for _ in range(15):
            d -= timedelta(days=1)
            if d.weekday() < 5 and (self.day_status is None or self.day_status(d)[0]):
                break
        return d.isoformat()


class Book:
    kept = False                                                     # a checkpoint was saved this pass

    def __init__(self, trader, m, doc=None, start=100000.0, limits=None):
        self.id, self.m, self.start, self.limits = trader, m, float(start), dict(limits or {})
        self.fresh_book = not isinstance(doc, dict)
        self.doc = doc if isinstance(doc, dict) else {
            "schema": SCHEMA, "trader": trader, "paperOnly": True, "openedAt": m.now_iso, "startingMoney": self.start,
            "trades": [], "transactions": [], "equityCurve": [], "state": {}, "reviews": [], "notes": []}
        self.start = float(self.doc.get("startingMoney") or start)
        for k, v in (("trades", []), ("transactions", []), ("equityCurve", []), ("state", {}), ("reviews", []), ("notes", [])):
            self.doc.setdefault(k, v)
        self.opened, self.closed, self.trimmed, self.said = [], [], [], []
        self.path, self._told = None, 0                              # path: where checkpoint() may save (None: a dry run)
        self.field, self.refused = None, []                          # his field (None: no guard - a test), what it refused this pass

    # ------------------------------------------------------------------------------------------------ file
    @classmethod
    def load(cls, path, trader, m, start=100000.0, limits=None):
        """The book on disk, a new one when there is none. An unreadable file raises: never start over on top of a book."""
        p = Path(path)
        doc = None
        if p.exists():
            doc = json.loads(p.read_text())
            if not isinstance(doc, dict) or doc.get("trader") != trader or not isinstance(doc.get("trades"), list):
                raise ValueError(f"{p.name} is not {trader}'s book")
        return cls(trader, m, doc, start, limits)

    def save(self, path):
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.doc, indent=1, ensure_ascii=False, allow_nan=False))
        tmp.replace(p)

    # ------------------------------------------------------------------------------------------------ what it says
    def say(self, kind, text, ticker=None):
        """One line under the trader's own name. It reaches the log, and so the session minutes, with the save that makes it
        true (tell): a pass that fails half-way must not leave "bought" behind for a trade nobody kept."""
        self.said.append((kind, ticker, text))

    def tell(self):
        for kind, ticker, text in self.said[self._told:]:
            self.m.log(f"{self.id} · {kind}{' ' + ticker if ticker else ''}: {text}")
        self._told = len(self.said)

    def checkpoint(self):
        """Keep what was sold so far, whatever happens to the rest of the pass."""
        if self.path is not None and (self.closed or self.trimmed):
            self.finish()
            self.save(self.path)
            self.tell()
            self.kept = True

    # ------------------------------------------------------------------------------------------------ money
    @property
    def trades(self):
        return self.doc["trades"]

    @property
    def state(self):
        return self.doc["state"]

    def open(self):
        return [t for t in self.trades if t.get("status") == "open"]

    def held(self):
        return {str(t.get("ticker") or "").upper() for t in self.open()}

    @property
    def bankroll(self):
        return ts.ledger_bankroll(self.doc, self.start)

    @property
    def cash(self):
        return round(self.bankroll - sum(num(t.get("notional")) or 0 for t in self.open()), 2)

    @staticmethod
    def worth(t):
        """What an open position is worth now: its cost plus its P/L (a debit spread: the same)."""
        return (num(t.get("notional")) or 0) + (num(t.get("pnl")) or 0)

    @property
    def value(self):
        return round(self.bankroll + sum(num(t.get("pnl")) or 0 for t in self.open()), 2)

    def day_change(self):
        return rb.day_change(self.doc["equityCurve"], self.value, self.m.date)

    def drawdown(self):
        """How far the book is below its high, as a fraction, and the high. limits['highFrom'] (a date, set on Collin's word)
        starts the high again from that day."""
        frm = str(self.limits.get("highFrom") or "")[:10]
        pts = [p["value"] for p in self.doc["equityCurve"] if num(p.get("value")) and str(p.get("date") or "") >= frm]
        high = max(pts + ([] if frm else [self.start]) + [self.value])
        return max(0.0, 1 - self.value / high), high

    def halted(self):
        """Why this book opens nothing now, or ''. A 2 % down day: until the next session. Far below its high: until it is
        back above the line, or Collin says otherwise."""
        chg = self.day_change()
        halt = (num(self.limits.get("dayHaltPct")) or 0) / 100
        if halt and chg is not None and chg <= -halt:
            return f"the book is {chg * 100:+.1f} % today (the limit is -{halt * 100:.0f} %) - no new trades until the next session"
        dd, high = self.drawdown()
        line = (num(self.limits.get("pauseDrawdownPct")) or 0) / 100
        if line and dd >= line:
            return f"the book is {dd * 100:.1f} % below its high of ${high:,.0f} (the limit is {line * 100:.0f} %) - it adds nothing"
        if self.held_back():
            return f"the book was {line * 100:.0f} % below its high on {self.state['pausedOn']} - it adds nothing until Collin lifts the pause"
        return ""

    def held_back(self):
        """A pause that stays once it began (limits' pauseHolds), until highFrom is set to that day or later."""
        on = self.state.get("pausedOn")
        return bool(self.limits.get("pauseHolds") and on and str(self.limits.get("highFrom") or "")[:10] < on)

    # ------------------------------------------------------------------------------------------------ marking
    def settle(self):
        """Splits and dividends on every trade, before anything is marked (VAL's rule, the floor's own cache). z371: first the
        companies that were bought, merged, renamed or delisted; a trade settled there is closed before anything looks at it."""
        if self.m.company is not None and self.open():
            was = {t["id"] for t in self.open()}
            ce.apply(self.doc, self.m.company, self.m.date, self.m.company_price, log=lambda s: self.say("note", str(s).strip()), now_iso=self.m.now_iso)
            self.closed += [t for t in self.trades if t["id"] in was and t.get("status") == "closed"]
            self._strays()
        if self.m.actions is not None and self.trades:
            ca.process(self.doc, self.m.actions, self.m.date, restate_fn=ts.arith_exit_pl, fx_of=self.m.fx_of,
                       log=lambda s: self.say("note", str(s).strip()))

    def _strays(self):
        """A merger or a new ticker can turn a position into something outside his field (a regional bank bought by a national one):
        it is sold at the first live quote. He holds only what he may trade."""
        for t in self.open():
            tk = str(t.get("ticker") or "").upper()
            u = self.m.quote(tk) if t.get("formerTickers") and self.field is not None and t.get("instrument") != "option" else None
            px = num((u or {}).get("price"))
            why = outside(self.field, tk, u, SHORT if t.get("direction") == "short" else BUY) if px and not ce.frozen(t) and not self._frozen(t, u, px) else None
            if why:
                r = self.sell(t, "not his field", f"{t['formerTickers'][-1].get('ticker')} became {tk}: {why}")
                if r is not None:
                    self.say("close", f"{'bought back' if side_of(t) < 0 else 'sold'} at ${px:,.2f}, {t['returnPct']:+.1f} % (${r:+,.2f}): {t['exitNote']}", tk)

    def mark(self, closing=False):
        """Every open position at this pass's quote. A position with no quote keeps its last mark and says so in `unpricedSince`
        (written by the runner's price_missing). -> the trade ids that must not be sold at today's price."""
        m = self.m
        try:
            m.price_missing(self.doc)
        except Exception as e:                                       # noqa: BLE001 - a quote service never stops the book
            m.log(f"  {self.id}: held names without a book not priced ({type(e).__name__})")
        no_exit = set()
        for t in self.open():
            tk = str(t.get("ticker") or "").upper()
            if ce.frozen(t):                                         # z371: no price here is this trade's
                no_exit.add(t["id"])
                continue
            u = m.quote(tk, closing)
            px = num((u or {}).get("price"))
            if px is None or px <= 0:
                no_exit.add(t["id"])
                continue
            why = self._frozen(t, u, px)
            if why:
                if (t.get("frozen") or {}).get("why") != why:
                    self.say("note", f"{why} - frozen: nothing is sold at that price", tk)
                t["frozen"] = {"since": (t.get("frozen") or {}).get("since") or m.date, "why": why, "price": px}
                no_exit.add(t["id"])
                continue
            t.pop("frozen", None)
            t["lastPrice"], t["lastPriceAt"] = px, u.get("asOf") or m.now_iso
            e = num(t.get("entryPrice")) or px
            if t.get("instrument") == "option":
                v, _, src = self.option_value(t, px)
                if v is None:
                    no_exit.add(t["id"])
                    continue
                t["optionMark"], t["optionMarkAt"], t["optionMarkSource"] = v, m.date, src
                t["pnl"] = self.option_gain(t, v)
                t["returnPct"] = round(t["pnl"] / (num(t.get("notional")) or 1) * 100, 2)
                view = -1 if t.get("direction") == "short" else 1
            else:
                view, sh = side_of(t), num(t.get("shares")) or 0
                t["pnl"] = round(view * (px - e) * sh, 2)
                t["returnPct"] = round(view * (px / e - 1) * 100, 2)
            t["movePct"] = round(view * (px / e - 1) * 100, 2)      # the stock's own move his way since the entry
            t["bestMovePct"] = max(num(t.get("bestMovePct")) or 0.0, t["movePct"])
        return no_exit

    def option_value(self, t, px, live=False):
        """(mark, what an exit would get, source) per share of an option or a spread. live: for an exit - a chain from an earlier
        session is not traded on, the model at today's price stands in (VAL's z234)."""
        c = self.m.chain(t["ticker"])
        c = tb.chain_for_exit(c, self.m.date) if live and c else c
        if not t.get("optionLegs"):
            return tb.option_mark(t, c, px, self.m.date)
        v, out, src = tb.spread_value(t, c, px, self.m.date)
        w = num(t.get("optionWidth"))
        if out is not None and w:                            # two legs' bid-ask spreads can add up to more than the strikes are apart; the legs
            out = max(-w, min(0.0, out)) if t.get("optionCredit") else max(0.0, min(w, out))          # can be exercised against each other for that
        return v, out, src

    @staticmethod
    def option_gain(t, per_share, sides=1):
        return (tb.spread_pnl if t.get("optionLegs") else tb.option_pnl)(t, per_share, fee_sides=sides)

    def option_exit(self, t, decide):
        """An exit rule on an option, with VAL's two safeguards: it acts on this session's quotes only, and a stop needs a second,
        independent quote. decide(value per share) -> a reason or None. -> the reason when it is time to go."""
        m = self.m
        px = num((m.quote(t["ticker"]) or {}).get("price"))
        if px is None:
            return None
        v, _, src = self.option_value(t, px, live=True)
        if v is None:
            return None
        why = decide(v)
        chain = m.chain(t["ticker"])
        qid, agrees = tb.quote_id(src, chain, m.now_iso), None
        if why and str(why).startswith(tb.STOP_EXITS) and (t.get("stopPending") or {}).get("quote") == qid:
            mv = (tb.spread_value if t.get("optionLegs") else tb.option_mark)(t, None, px, m.date)[0]
            agrees = mv is not None and str(decide(mv) or "").startswith(tb.STOP_EXITS)
        fire, _ = tb.stop_gate(t, why, qid, m.now_iso, agrees)
        return why if why and fire else None

    def _frozen(self, t, u, px):
        """Why today's price is not one to sell a held position at, or None (VAL's z166 and z234 rules)."""
        if t.get("instrument") == "option":
            return None
        m, tk, last = self.m, str(t.get("ticker") or "").upper(), num(t.get("lastPrice"))
        if last and ca.split_like(px / last):
            if m.actions is not None:
                m.actions.get(tk, force=True)
                ca.process({"trades": [t]}, m.actions, m.date, restate_fn=ts.arith_exit_pl, fx_of=m.fx_of, log=m.log)
                last = num(t.get("lastPrice"))
            if last and ca.split_like(px / last):
                return f"${last:,.2f} to ${px:,.2f} in one pass, like a split nobody has confirmed"
        dead = rb.dead_quote(u, m.history(tk, u.get("repo")) if u.get("repo") else None, m.date)
        return f"the quote isn't trading ({dead})" if dead else None

    # ------------------------------------------------------------------------------------------------ fills
    def _id(self, tk, tail=""):
        base = f"{tk}-{self.m.date}-{self.id.lower()}-{int(self.m.now.timestamp())}{tail}"
        ids, k = {t.get("id") for t in self.trades}, 2
        out = base
        while out in ids:
            out, k = f"{base}-{k}", k + 1
        return out

    def _entry(self, tk, u, tail=""):
        m = self.m
        return {"id": self._id(tk, tail), "ticker": tk, "name": u.get("name") or tk, "sector": u.get("sector"), "desk": self.id,
                "status": "open", "direction": "long", "placedBy": "runner", "mode": "rules", "leverage": 1,
                "entryDate": m.date, "entryAt": m.now_iso, "entryQuoteAt": u.get("asOf"), "entrySession": m.sess.get("label"),
                "entryPrice": u["price"], "priceBasis": "USD", "currency": u.get("currency") or "USD",
                "entryPriceLocal": u.get("priceLocal"), "fxAtEntry": u.get("fxRate"), "lastPrice": u["price"],
                "exitDate": None, "exitPrice": None, "exitReason": "open", "pnl": 0, "realizedPL": 0, "returnPct": 0, "won": False,
                "trims": [], "updatedAt": m.now_iso}

    def _gone(self, tk):
        """z371: no new trade in a ticker its company no longer trades under."""
        why = self.m.company.stopped(tk, self.m.date) if self.m.company is not None else None
        if why:
            self.say("note", f"not opened - {why}", tk)
        return why

    def _allowed(self, tk, u, how, dollars, exposure):
        """The one gate of every new trade: the company still trades under this ticker (z371), it is in his field, and the floor's
        limits have room. -> how much of `dollars` this trade may be (0: none, and it is said once)."""
        if self._gone(tk):
            return 0.0
        why = outside(self.field, tk, u, how) if self.field is not None else None
        if why:
            self.refused.append((tk, how, why))
            self.say("limit", f"refused, {how}: {why}", tk)
            return 0.0
        if self.m.gate:
            dollars, why = self.m.gate(self, tk, u, dollars, exposure)
            if why:
                self.say("limit", why, tk)
        return dollars

    def _shares(self, tk, u, dollars, reason, direction, extra):
        px = num(u.get("price"))
        room = min(float(dollars), self.cash)
        if not px or px <= 0 or room < MIN_TRADE:
            return None
        room = min(room, self._allowed(tk, u, SHORT if direction == "short" else BUY, room, -room if direction == "short" else room))
        shares = int(room / px * 1e4) / 1e4                          # cut, not rounded: never a cent over the cash
        notional = round(shares * px, 2)
        if shares <= 0 or notional < MIN_TRADE:
            return None
        value = self.value
        t = self._entry(tk, u)
        t.update({"instrument": "shares", "direction": direction, "shares": shares, "notional": notional, "dollars": notional,
                  "fees": round(notional * self.m.fee_bps, 2), "allocationPct": round(notional / value * 100, 2) if value else None,
                  "entryReason": reason, "primaryTrigger": reason})
        t.update(extra)
        dv = num(u.get("dv20USD"))
        if dv:
            t["liquidity"] = {"dv20": round(dv), "pctOfDay": round(100 * notional / dv, 3), "a63": num(u.get("a63"))}
        self.trades.append(t)
        self.opened.append(t)
        return t

    def buy(self, tk, u, dollars, reason, **extra):
        """Buy shares for at most `dollars` (never more than the cash there is) at this pass's quote. -> the trade or None."""
        return self._shares(tk, u, dollars, reason, "long", extra)

    def short(self, tk, u, dollars, reason, **extra):
        """Sell short, in a stock VAL could short today: big and liquid enough, not a fund, not already a crowded short."""
        ok, why = rb.shortable(u, covering=self.m.covering)
        if not ok:
            self.say("note", f"can't be sold short: {why}", tk)
            return None
        return self._shares(tk, u, dollars, reason, "short", extra)

    def buy_option(self, tk, u, c, budget, reason, **extra):
        """Buy calls or puts (trade_book.pick_contract's c) at the ask, for at most `budget`: the premium is all it can lose."""
        view, unit = 1 if c["type"] == "call" else -1, c["ask"] * 100
        room = min(float(budget), self.cash)
        n = int(room // unit)
        n = min(n, int(self._allowed(tk, u, CALL if view > 0 else PUT, n * unit, view * n * unit) // unit)) if n else 0
        cost = round(n * unit, 2)
        if n < 1:
            return None
        value = self.value
        t = self._entry(tk, u, "-opt")
        t.update({"instrument": "option", "direction": "long" if view > 0 else "short", "optionStructure": f"long_{c['type']}", "optionType": c["type"],
                  "optionStrike": c["strike"], "optionExpiry": c["expiry"], "optionContracts": n, "optionPremium": c["ask"], "optionMark": c.get("mid"),
                  "optionMarkAt": self.m.date, "optionDelta": c.get("delta"), "optionIV": c.get("iv"), "optionChainAsOf": c.get("chainAsOf"), "multiplier": 100,
                  "shares": 0, "notional": cost, "dollars": cost, "maxLoss": cost, "fees": round(tb.OPT_FEE * n, 2),
                  "allocationPct": round(cost / value * 100, 2) if value else None, "entryReason": reason, "primaryTrigger": reason})
        t.update(extra)
        self.trades.append(t)
        self.opened.append(t)
        return t

    def buy_spread(self, tk, u, sp, contracts, reason, **extra):
        """Open a two-leg spread: the long leg at the ask, the short leg at the bid. Bought (a debit) or sold (a credit), it puts
        up the most it can lose."""
        view, unit = {"bull_call_debit": 1, "bull_put_credit": 1}.get(sp["structure"], -1), sp["maxLoss"] * 100
        n = min(int(contracts), int(self.cash // unit)) if unit > 0 else 0
        n = min(n, int(self._allowed(tk, u, CREDIT if sp.get("credit") else DEBIT, n * unit, view * n * unit) // unit + 1e-9)) if n else 0
        contracts, cost = n, round(n * unit, 2)
        if contracts < 1:
            return None
        value = self.value
        t = self._entry(tk, u, "-opt")
        lo, sh = (next(x for x in sp["legs"] if x["side"] == s) for s in ("long", "short"))
        t.update({"instrument": "option", "direction": "long" if view > 0 else "short", "optionStructure": sp["structure"], "optionLegs": sp["legs"],
                  "optionType": sp["type"], "optionStrike": (sh if sp.get("credit") else lo)["strike"], "optionExpiry": sp["expiry"], "optionContracts": contracts,
                  "optionNet": sp["net"], "optionPremium": round(abs(sp["net"]), 4), "optionCredit": bool(sp.get("credit")), "multiplier": 100,
                  "optionMark": round((lo.get("mid") or lo["price"]) - (sh.get("mid") or sh["price"]), 4), "optionMarkAt": self.m.date,
                  "optionDelta": sp.get("delta"), "optionIV": sp.get("iv"), "optionWidth": sp["width"], "maxLossPerShare": sp["maxLoss"],
                  "maxGainPerShare": sp["maxGain"], "maxGain": round(sp["maxGain"] * 100 * contracts, 2), "breakeven": sp["breakeven"],
                  "optionChainAsOf": sp.get("chainAsOf"), "shares": 0, "notional": cost, "dollars": cost, "maxLoss": cost,
                  "fees": round(tb.OPT_FEE * contracts * 2, 2), "allocationPct": round(cost / value * 100, 2) if value else None,
                  "entryReason": reason, "primaryTrigger": reason})
        t.update(extra)
        self.trades.append(t)
        self.opened.append(t)
        return t

    def sell(self, t, reason, note=None):
        """Close a position at this pass's quote (buy a short back). -> its realized P/L, or None when there is no price."""
        m, tk = self.m, str(t.get("ticker") or "").upper()
        u = m.quote(tk)
        px = num((u or {}).get("price"))
        if px is None or ce.frozen(t):
            return None
        if t.get("instrument") == "option":
            _, out, src = self.option_value(t, px, live=True)
            if out is None:
                return None
            r = self.option_gain(t, out, sides=2)
            t.update(optionExit=round(out, 4), optionMarkSource=src, returnPct=round(r / (num(t.get("notional")) or 1) * 100, 2))
            total = r
        else:
            r = m.realized_pnl(t, px)
            total = round(r + (num(t.get("realizedTrim")) or 0), 2)
            sh, e = num(t.get("shares")) or 0, num(t.get("entryPrice")) or 0
            t.update(sharesAtExit=round(sh, 4), returnPct=round(r / (sh * e) * 100, 2) if sh and e else 0)
        t.update(status="closed", exitDate=m.date, exitAt=m.now_iso, exitQuoteAt=u.get("asOf"), exitPrice=px, exitReason=reason,
                 pnl=total, realizedPL=total, won=total > 0, updatedAt=m.now_iso)
        if note:
            t["exitNote"] = note
        t.pop("frozen", None)
        t.pop("stopPending", None)
        self.closed.append(t)
        return total

    def trim(self, t, shares, reason):
        """Sell part of a share position (VAL's trim arithmetic: 5 bps on what is sold)."""
        px = num((self.m.quote(t.get("ticker")) or {}).get("price"))
        have, e = num(t.get("shares")) or 0, num(t.get("entryPrice"))
        shares = round(min(shares, have), 4)
        if px is None or shares <= 0 or t.get("instrument") == "option" or ce.frozen(t):
            return None
        if have - shares < 1e-4 or (have - shares) * px < 1.0:
            return self.sell(t, reason)
        got = round(side_of(t) * (px - e) * shares - px * shares * self.m.fee_bps, 2)
        t["shares"] = round(have - shares, 4)
        t["notional"] = round(t["shares"] * e, 2)
        t.setdefault("trims", []).append({"date": self.m.date, "at": self.m.now_iso, "shares": shares, "price": px, "realized": got, "reason": reason})
        t["realizedTrim"] = round((num(t.get("realizedTrim")) or 0) + got, 2)
        t["pnl"] = round(side_of(t) * (px - e) * t["shares"], 2)
        t["updatedAt"] = self.m.now_iso
        self.trimmed.append((t, shares, got))
        return got

    # ------------------------------------------------------------------------------------------------ the end of a pass
    def review_if_low(self):
        """Past its drawdown line the trader writes Collin a review - once per fall, again only 2 points lower."""
        dd, high = self.drawdown()
        line = (num(self.limits.get("pauseDrawdownPct")) or 0) / 100
        st = self.state
        if line and dd >= line and self.limits.get("pauseHolds") and not self.held_back():
            st["pausedOn"] = self.m.date
        if not line or dd < line:
            if st.get("reviewedAt") is not None and dd < line * 0.8:
                st.pop("reviewedAt", None)
            return None
        if st.get("reviewedAt") is not None and dd < st["reviewedAt"] + 0.02:
            return None
        st["reviewedAt"] = round(dd, 4)
        done = [t for t in self.trades if t.get("status") == "closed"]
        worst = sorted(done + self.open(), key=lambda t: num(t.get("pnl")) or 0)[:5]
        by = sorted(self.memory()["bySetup"].items(), key=lambda kv: kv[1]["pl"])
        text = [f"{self.id}'s book is ${self.value:,.0f}, {dd * 100:.1f} % below its high of ${high:,.0f}. Nothing is added "
                + ("until " if self.limits.get("pauseHolds") else f"until it is back above the {line * 100:.0f} % line, or until ")
                + "Collin lifts the pause (highFrom in config/floor/mandates.json: the day the high counts from). What it holds keeps its exits.",
                "What cost the most: " + ("; ".join(f"{t['ticker']} ${num(t.get('pnl')) or 0:,.0f} ({t.get('entryReason')}, {t.get('exitReason')})"
                                                  for t in worst if (num(t.get("pnl")) or 0) < 0) or "no single trade - it is spread out") + ".",
                "By what opened them (closed trades): " + ("; ".join(f"{k}: {v['won']} of {v['n']} won, ${v['pl']:,.0f}" for k, v in by) or "none closed yet") + ".",
                f"Held now: {', '.join(sorted(self.held())) or 'nothing'}; cash ${self.cash:,.0f}."]
        rec = {"date": self.m.date, "at": self.m.now_iso, "kind": "drawdown", "drawdownPct": round(dd * 100, 2), "text": text}
        self.doc["reviews"] = (self.doc["reviews"] + [rec])[-MAX_REVIEWS:]
        self.say("limit", " ".join(text))
        return rec

    def memory(self):
        """What this trader's own closed trades say, by what opened them. A record: no rule reads it back."""
        out = {}
        for t in self.trades:
            if t.get("status") != "closed":
                continue
            r = out.setdefault(str(t.get("setup") or t.get("entryReason") or "other"), {"n": 0, "won": 0, "pl": 0.0, "_r": []})
            pl = ts.exit_realized(t) + ts.trim_total(t) + ts.dividend_total(t)
            r["n"] += 1
            r["won"] += pl > 0
            r["pl"] = round(r["pl"] + pl, 2)
            if num(t.get("returnPct")) is not None:
                r["_r"].append(num(t["returnPct"]))
        for r in out.values():
            x = r.pop("_r")
            r["avgReturnPct"] = round(sum(x) / len(x), 2) if x else None
        exits = {}
        for t in self.trades:
            if t.get("status") == "closed":
                exits[str(t.get("exitReason"))] = exits.get(str(t.get("exitReason")), 0) + 1
        return {"bySetup": out, "exits": exits, "note": "this trader's own closed trades only; a record - no rule reads it back yet"}

    def finish(self, note=None):
        """The day's point on the curve, the counts, the limits as they stand. Called once at the end of a pass."""
        m, d = self.m, self.doc
        if note:
            d["notes"] = (d["notes"] + [{"at": m.now_iso, "text": note}])[-MAX_NOTES:]
        v = self.value
        d["equityCurve"] = [p for p in d["equityCurve"] if p.get("date") != m.date] + [{"date": m.date, "value": v}]
        self.review_if_low()
        done = [t for t in self.trades if t.get("status") == "closed"]
        pls = [ts.exit_realized(t) + ts.trim_total(t) + ts.dividend_total(t) for t in done]
        won, lost = sum(1 for x in pls if x > 0), sum(1 for x in pls if x < 0)
        dd, high = self.drawdown()
        chg = self.day_change()
        d.update(asOf=m.now_iso, build="z366", bankroll=self.bankroll, cash=self.cash, value=v,
                 returnPct=round((v / self.start - 1) * 100, 2) if self.start else None,
                 counts={"total": len(self.trades), "open": len(self.open()), "closed": len(done), "wins": won, "losses": lost},
                 performance={"winRate": round(won / (won + lost), 3) if won + lost else None, "totalPnl": round(sum(pls), 2)},
                 risk={"at": m.now_iso, "drawdownPct": round(dd * 100, 2), "high": round(high, 2),
                       "dayChangePct": None if chg is None else round(chg * 100, 2), "opensNothing": self.halted() or None,
                       "limits": {k: self.limits[k] for k in sorted(self.limits)}},
                 memory=self.memory())
        d["lastPass"] = {"at": m.now_iso, "opened": len(self.opened), "closed": len(self.closed), "trimmed": len(self.trimmed)}
        if self.refused:
            d["refused"] = (d.get("refused") or [])[-39:] + [{"at": m.now_iso, "ticker": a, "what": b, "why": c} for a, b, c in self.refused]
        return d

    def exposure(self):
        """(long, short) at today's prices, as shares of the book: options at the money they put up, on the side of their view."""
        v, lo, sh = self.value, 0.0, 0.0
        for t in self.open():
            x = max(0.0, self.worth(t)) if t.get("instrument") == "option" else (num(t.get("shares")) or 0) * (num(t.get("lastPrice")) or num(t.get("entryPrice")) or 0)
            if t.get("direction") == "short":
                sh += x
            else:
                lo += x
        return (lo / v, sh / v) if v > 0 else (0.0, 0.0)


def read_iso(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
