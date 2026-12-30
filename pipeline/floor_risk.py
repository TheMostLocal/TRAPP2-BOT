# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/floor_risk.py
#  z366 - THE FLOOR ADDED UP, and the limits VERA holds the other traders to (the Trading Floor, build order #10; approved by
#  Collin 2026-12-26, TRAPP2-FIRM ROSTER.md). Every book, VAL's included: what is held in one company, in one sector, how hard
#  it all moves with the market, how the floor's money did today and since VERA was switched on.
#    ONE COMPANY    3 % of the floor's money (longs and shorts added up, an option at the most it can lose)
#    ONE SECTOR     20 % net (a sector fund counts in its sector)
#    A 2 % DOWN DAY no new trades for anyone until the next session
#    10 % BELOW ITS HIGH every new trade at half size. The high counts from the day she is switched on: VAL's own fall before
#                   that is not the new traders' doing
#  The limits exist only while VERA is switched on. They stop or shrink NEW trades and write down why; nothing here sells
#  another trader's position. VAL's trades COUNT, but nothing here holds her back: her rules are locked (STATUS §1d) and she
#  trades before the others in a pass. Collin can overrule VERA for a day (overruled in config/floor/mandates.json).
#  A book enters the floor's day and its curve from its second close on, so switching a trader on is not a gain.
# ============================================================
import risk_book as rb
import trade_book as tb
import trade_sync as ts
from floor_book import kind_of, num

SECTOR_FUNDS = {"XLK": "Technology", "XLY": "Consumer Cyclical", "XLI": "Industrials", "XLF": "Financial Services", "XLE": "Energy", "XLP": "Consumer Defensive",
                "XLV": "Healthcare", "XLU": "Utilities", "XLRE": "Real Estate", "XLB": "Basic Materials", "XLC": "Communication Services"}


def option_delta(t, px, today):
    """The shares a bought option or a spread behaves like now, by the model at each leg's own volatility (its delta x 100 x
    contracts); its delta at the entry when the model can't say."""
    try:
        days = max(1, (tb._d(t.get("optionExpiry")) - tb._d(today)).days)
        legs = t.get("optionLegs") or [{"type": t.get("optionType"), "strike": t.get("optionStrike"), "side": "long", "iv": t.get("optionIV")}]
        d = 0.0
        for x in legs:
            v = [tb.bs_price(x["type"], px * k, x["strike"], days / 365, 0.04, x.get("iv") or t.get("optionIV") or 0.4) for k in (0.995, 1.005)]
            d += (v[1] - v[0]) / (0.01 * px) * (1 if x["side"] == "long" else -1)
    except (TypeError, ValueError, AttributeError, ZeroDivisionError, KeyError):
        d = num(t.get("optionDelta")) or 0.0
    return d * 100 * (num(t.get("optionContracts")) or 0)


class Floor:
    """books: {trader: floor_book.Book}, the ones this pass works on; val: VAL's journal, a copy. since: the day the floor's high counts from."""

    def __init__(self, m, books=None, val=None, R=None, since=None):
        self.m, self.books, self.val, self.R, self.since = m, dict(books or {}), val if isinstance(val, dict) else {}, R or {}, since
        self.stops = []

    # ------------------------------------------------------------------------------------------------ the money
    def _docs(self):
        """[(trader, trades, curve, value now)]"""
        out = [(t, b.trades, b.doc["equityCurve"], b.value) for t, b in self.books.items()]
        if self.val.get("trades") is not None:
            tr = self.val["trades"] if isinstance(self.val["trades"], list) else []
            v = ts.ledger_bankroll(self.val, num(self.val.get("startingBankroll")) or 100000.0) + sum(num(t.get("pnl")) or 0 for t in tr if t.get("status") == "open")
            out.insert(0, ("VAL", tr, self.val.get("equityCurve") or [], v))
        return out

    @property
    def money(self):
        return sum(v for *_, v in self._docs())

    def index(self):
        """The floor's curve, chain-linked: [(date, level)], each day the change of the books that already had a close the day
        before, today at the value now. Starts at 1 on `since` (or the first close there is)."""
        today, curves = self.m.date, []
        for _, _, curve, v in self._docs():
            c = {str(p["date"])[:10]: num(p.get("value")) for p in curve if isinstance(p, dict) and p.get("date") and num(p.get("value"))}
            curves.append(dict(c, **{today: v}))
        days = sorted({d for c in curves for d in c if d <= today and d >= (self.since or "")})
        out, level = [], 1.0
        for i, d in enumerate(days):
            if i:
                pair = []
                for c in curves:
                    prev = max((x for x in c if x < d), default=None)
                    if d in c and prev is not None:
                        pair.append((c[prev], c[d]))
                was = sum(a for a, _ in pair)
                level *= sum(b for _, b in pair) / was if was > 0 else 1.0
            out.append((d, level))
        return out

    def day_change(self):
        """What the floor made today, on the books that had a close before today; None without one."""
        was = now = 0.0
        for _, _, curve, v in self._docs():
            prev = [p["value"] for p in curve if isinstance(p, dict) and num(p.get("value")) and str(p.get("date") or "") < self.m.date]
            if prev:
                was, now = was + prev[-1], now + v
        return now / was - 1 if was > 0 else None

    def drawdown(self):
        ix = self.index()
        return max(0.0, 1 - ix[-1][1] / max(x for _, x in ix)) if ix else 0.0

    # ------------------------------------------------------------------------------------------------ what is held
    def positions(self):
        for who, trades, _, _ in self._docs():
            for t in trades:
                if t.get("status") == "open":
                    yield who, t

    def _row(self, t):
        tk = str(t.get("ticker") or "").upper()
        return self.m.universe.get(tk) or {"ticker": tk, "name": t.get("name"), "sector": t.get("sector")}

    def sector_of(self, tk, u):
        if tk in SECTOR_FUNDS:
            return SECTOR_FUNDS[tk]
        s = u.get("sector")
        return s if kind_of(u) == "stock" and s and s != "Unknown" else None

    def company(self, tk):
        """What the floor has in one company, longs and shorts added up, in dollars."""
        k = rb.link_key(tk)
        return sum(rb.position_exposure(t, num(self._row(t).get("price")))[0] for _, t in self.positions() if rb.link_key(t.get("ticker")) == k)

    def sector(self, s):
        """Longs less shorts in one sector, in dollars."""
        return sum(rb.position_exposure(t, num(self._row(t).get("price")))[1] for _, t in self.positions() if self.sector_of(str(t.get("ticker")).upper(), self._row(t)) == s)

    def beta(self, tk, u):
        """How hard it moves with the S&P 500: its own year of daily returns, a stock's pulled a third of the way to 1; a leveraged or
        inverse fund's multiple when there is no history; 1 for a stock without one, 0 for a future, a currency or a coin."""
        from floor_read import files_of
        k, b = kind_of(u), files_of(self.m).stats(tk).get("b1") or []
        if len(b) > 1 and num(b[0]) is not None and (num(b[1]) or 0) >= 120:
            return 2 / 3 * num(b[0]) + 1 / 3 if k == "stock" else num(b[0])
        x = rb.etp_exposure(u)
        return x["lev"] if x and x["underlying"] == "equity" else 1.0 if k in ("stock", "fund") else 0.0

    def moves_with(self, t):
        """A position in S&P 500 dollars: what it moves like."""
        u = self._row(t)
        px = num(u.get("price")) or num(t.get("lastPrice")) or num(t.get("entryPrice")) or 0
        if t.get("instrument") == "option":
            d = option_delta(t, px, self.m.date) * px
        else:
            d = (num(t.get("shares")) or 0) * px * (-1 if t.get("direction") == "short" else 1)
        return d * self.beta(str(t.get("ticker")).upper(), u)

    def lean(self, without=None):
        """The floor's lean with the market, in shares of its money: + long, - short. without(trader, trade): positions left out."""
        got, money = sum(self.moves_with(t) for who, t in self.positions() if not (without and without(who, t))), self.money
        return got / money if money > 0 else 0.0

    # ------------------------------------------------------------------------------------------------ the limits
    def gate(self, book, tk, u, dollars, exposure):
        """How much of a new trade the floor's limits leave: (dollars, why it is less - or None). Asked by floor_book before any
        money moves; VERA's own hedges and T-bills are not asked."""
        R, m = self.R, self.m
        if book.id == "VERA" or str(R.get("overruled") or "")[:10] >= m.date:
            return dollars, None
        asked, money, why, sign = dollars, self.money, None, (1 if exposure >= 0 else -1)
        chg = self.day_change()
        if chg is not None and chg * 100 <= -R["floorDayHaltPct"]:
            return self._stop(book, tk, asked, 0.0, f"VERA: the floor is {chg * 100:+.1f} % today (the limit is -{R['floorDayHaltPct']:g} %): no new trades for anyone until the next session")
        dd = self.drawdown()
        if dd * 100 >= R["halfSizeDrawdownPct"]:
            dollars, why = dollars / 2, f"VERA: the floor is {dd * 100:.1f} % below its high: every new trade at half size"
        if kind_of(u) == "stock":
            room = R["companyPct"] / 100 * money - self.company(tk)
            if dollars > room:
                dollars, why = max(0.0, room), f"VERA: one company is at most {R['companyPct']:g} % of the floor's money, all books added up"
        s = self.sector_of(tk, u)
        if s:
            room = R["sectorPct"] / 100 * money - sign * self.sector(s)
            if dollars > room:
                dollars, why = max(0.0, room), f"VERA: {s} is at most {R['sectorPct']:g} % of the floor's money, longs less shorts"
        return self._stop(book, tk, asked, dollars, why) if why else (dollars, None)

    def _stop(self, book, tk, asked, left, why):
        self.stops.append({"at": self.m.now_iso, "date": self.m.date, "trader": book.id, "ticker": tk, "asked": round(asked), "left": round(left), "why": why})
        return left, why + (f" - ${asked:,.0f} asked, ${left:,.0f} left" if left else " - not opened")

    def summary(self):
        """The floor as it stands, for VERA's book and the app."""
        money, by_c, by_s = self.money, {}, {}
        lo = sh = 0.0
        for _, t in self.positions():
            u, tk = self._row(t), str(t.get("ticker")).upper()
            g, x = rb.position_exposure(t, num(u.get("price")))
            lo, sh = lo + max(0.0, x), sh + max(0.0, -x)
            if kind_of(u) == "stock":
                k = rb.link_key(tk)
                by_c[k] = by_c.get(k, 0.0) + g
            s = self.sector_of(tk, u)
            if s:
                by_s[s] = by_s.get(s, 0.0) + x
        chg, share = self.day_change(), lambda d, n: {k: round(v / money * 100, 2) for k, v in sorted(d.items(), key=lambda kv: -abs(kv[1]))[:n]} if money > 0 else {}
        return {"at": self.m.now_iso, "books": len(self._docs()), "money": round(money, 2), "leanPct": round(self.lean() * 100, 1), "longPct": round(lo / money * 100, 1) if money else None,
                "shortPct": round(sh / money * 100, 1) if money else None, "companiesPct": share(by_c, 8), "sectorsPct": share(by_s, 12),
                "dayChangePct": None if chg is None else round(chg * 100, 2), "drawdownPct": round(self.drawdown() * 100, 2)}
