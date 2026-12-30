# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/floor_read.py
#  z366 - WHAT THE FLOOR'S TRADERS READ, in one place: the filings, the filed figures, the earnings calendar, the market
#  statistics, the tested patterns. Moved out of trader_vince.py (z360) when the other eight needed the same readers, so a
#  filing means the same thing to everyone. Nothing here decides anything.
#  Public information only: SEC filings, company reports, prices.
# ============================================================
import re
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import risk_book as rb
from floor_book import num, read_iso

TOP = re.compile(r"^(?:co-)?(?:ceo|chief executive officer|cfo|chief financial officer|president)$", re.I)
TOP_ROLE = re.compile(r"\b(?:CEO|Chief Executive|CFO|Chief Financial)\b", re.I)
CAME, LEFT = ("appointed", "elected"), ("resigned", "terminated", "not standing")
SIGNAL = "TRAPP2-ANALYTICS/main/data/derived/credit_context.json"       # `together`: banks and the Fed (z248)
LAST_PASS_MIN = 40                # the last pass before the close: under 40 minutes left (they run every 30)
MON = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


# ------------------------------------------------------------------------------------------------- dates and words ----
def _d(s):
    try:
        return date.fromisoformat(str(s)[:10])
    except ValueError:
        return None


def day(s):
    d = _d(s)
    return f"{MON[d.month - 1]} {d.day}, {d.year}" if d else "an unknown day"


def gap(a, b):
    a, b = _d(a), _d(b)
    return 9999 if not a or not b else abs((a - b).days)


def ago(today, days):
    """The date `days` calendar days before today (ISO)."""
    return (_d(today) - timedelta(days=round(days))).isoformat()


def months_ago(today, months):
    return ago(today, months * 30.44)


def money(x):
    a = abs(x)
    return ("-" if x < 0 else "") + (f"${a / 1e9:,.2f}B" if a >= 1e9 else f"${a / 1e6:,.1f}M" if a >= 1e6 else f"${a:,.0f}")


def cap1(s):
    return s[:1].upper() + s[1:]


def plural(n, word):
    return f"{n:g} {word}{'' if n == 1 else 's'}"


# ---------------------------------------------------------------------------------------------------------- files ----
def _together(jobs):
    if len(jobs) < 2:
        return
    with ThreadPoolExecutor(max_workers=8) as ex:
        for f in [ex.submit(fn, *a) for fn, a in jobs]:
            f.result()                                       # a used-up time budget is raised here, like in a single read


def files_of(m):
    """The pass's one set of files, shared by every trader: a file is read once, whoever asks first."""
    if getattr(m, "files", None) is None:
        m.files = Files(m)
    return m.files


class Files:
    """The files a look needs, read once a pass. A missing one is None: a gap is said and never guessed."""

    def __init__(self, m):
        self.m, self.c = m, {}

    def get(self, repo, path):
        k = f"{repo}/main/{path}"
        if k not in self.c:
            self.c[k] = self.m.fetch_json(f"{self.m.raw}/{k}", timeout=30)
        return self.c[k]

    def warm(self, *kinds, names=()):
        """Read many companies' files at once (8 at a time): "fin", "sec", or ("second", {ticker: row}). Only faster - what is
        read, and what is made of it, is the same."""
        jobs = []
        for k in kinds:
            jobs += [(self.second, (t, k[1][t])) for t in names] if isinstance(k, tuple) else [(getattr(self, k), (t,)) for t in names]
        _together(jobs)

    def warm_history(self, rows):
        """Daily histories (TRAPP2-1's come through a mirror of their own, one at a time)."""
        _together([(self.m.history, (t, u.get("repo"))) for t, u in rows if u.get("repo") and u["repo"] != "TRAPP2-1"])

    def warm_levels(self, rows):
        """For levels(): on a day the market statistics don't reach the last session, the names' daily histories stand in."""
        if self.stats_day() != self.m.prev_session():
            self.warm_history(rows)

    def fin(self, t):
        return self.get("TRAPP2-ANALYTICS", f"data/fin/{urllib.parse.quote(t)}.json")

    def sec(self, t):
        return self.get("TRAPP2-ANALYTICS", f"data/sec/{urllib.parse.quote(t)}.json")

    def _by_ticker(self, path):
        d = self.get("TRAPP2-ANALYTICS", path)
        tk = d.get("tickers") if isinstance(d, dict) else None
        return tk if isinstance(tk, dict) else {}

    def fund(self, t):
        return self._by_ticker("data/derived/fundamentals.json").get(t)

    def stats(self, t):
        """data/derived/market.json's row: the 52-week range, the averages, volatility, beta and returns to the last close."""
        return self._by_ticker("data/derived/market.json").get(t) or {}

    def stats_day(self):
        d = self.get("TRAPP2-ANALYTICS", "data/derived/market.json")
        return str((d or {}).get("date") or "")[:10] if isinstance(d, dict) else ""

    def second(self, t, u):
        return self.get(u["repo"], f"data/financials/{urllib.parse.quote(t)}.json") if u.get("repo") else None

    def patterns(self):
        return self.get("TRAPP2-ANALYTICS", "data/signals/active.json")

    def options(self):
        """TRAPP2-OPTIONS data/options/summary.json by ticker: the implied volatility, the chain's ladder, when it was read."""
        d = self.get("TRAPP2-OPTIONS", "data/options/summary.json")
        tk = d.get("tickers") if isinstance(d, dict) else None
        return tk if isinstance(tk, dict) else {}


# --------------------------------------------------------------------------------------------------------- figures ----
def quarters(rows):
    return sorted((q for q in rows or [] if isinstance(q, dict) and _d(q.get("date"))), key=lambda q: q["date"], reverse=True)


def year_before(rows, i=0, tol=25):
    """The quarter a year before rows[i] (newest first), or None."""
    if len(rows) <= i:
        return None
    return next((q for q in rows[i + 1:] if abs(gap(q["date"], rows[i]["date"]) - 365) <= tol), None)


def second_cash(doc, end, capex=True):
    """Free cash flow for the twelve months to `end` from the second source's statements, or None (capex=False: before
    capital spending, the cash from operations)."""
    def row(q):
        ocf, cx = num(q.get("operatingCashFlow")), num(q.get("capitalExpenditure"))
        return ocf if not capex else None if ocf is None or cx is None else ocf - abs(cx)
    qs = quarters((doc or {}).get("cashflowQuarterly"))
    for i, q in enumerate(qs):
        if gap(q["date"], end) <= 45:
            four = qs[i:i + 4]
            if len(four) == 4 and all(row(x) is not None for x in four) and 250 <= gap(four[0]["date"], four[3]["date"]) <= 300:
                return sum(row(x) for x in four)
            break
    return next((row(q) for q in quarters((doc or {}).get("cashflow")) if gap(q["date"], end) <= 45 and row(q) is not None), None)


def lower_cash(cash, other):
    """The filing's free cash flow beside the second source's: 10 % apart, the lower one counts (a filing can keep some
    capital spending on other lines, SR-150). -> (cash, what to say)"""
    if other is None:
        return cash, "one source: Yahoo has no statements for the same twelve months"
    if abs(cash - other) > 0.10 * max(abs(cash), abs(other)):
        return min(cash, other), f"the filing gives {money(cash)}, Yahoo's statements {money(other)}: the lower one counts"
    return cash, "both sources agree"


def share_change(fin):
    """The change in a company's share count over a year, from its own quarterly reports: (fraction, the quarter's end) or None.
    A jump that looks like a stock split says nothing about buying back or issuing shares: None."""
    rows = quarters((fin or {}).get("incomeQuarterly"))
    for key in ("weightedAverageShsOut", "weightedAverageShsOutDil"):
        i = next((i for i, q in enumerate(rows[:2]) if num(q.get(key))), None)
        p = year_before(rows, i) if i is not None else None
        if p and num(p.get(key)):
            r = num(rows[i][key]) / num(p[key])
            return None if not 0.55 < r < 1.8 or any(abs(r / f - 1) < 0.01 for f in (1.25, 4 / 3, 1.5)) else (r - 1, rows[i]["date"])
    return None


def filed_ok(fu, today, max_age, *use):
    """Why the filed twelve months can't be used, or None. use: fields that must not be disputed ("rev", "ni", "eps" ...)."""
    t, flags, end = (fu or {}).get("t") or {}, set((fu or {}).get("q") or []), (fu or {}).get("end")
    if not t or not end:
        return "no filed twelve months"
    if flags & {"fx", "stale"} or gap(end, today) > max_age:
        return "its filed figures are in another currency or too old"
    for k in use:
        if ((fu or {}).get("use") or {}).get(k) is None:
            return "the filing and Yahoo disagree on " + {"rev": "its sales", "eps": "its earnings a share", "ni": "its profit"}.get(k, k)
    return None


# --------------------------------------------------------------------------------------------------------- filings ----
def insider_trades(sec, since, today, least=0.0):
    """Open-market trades of officers and directors (not of a fund that only owns 10 %) from `since` to `today`:
    ({owner: [(date, dollars, role)]} of the buyers, the same of the sellers), each owner with `least` dollars or more."""
    buys, sells = {}, {}
    for x in (sec or {}).get("insiderTx") or []:
        role, dollars = str(x.get("role") or ""), (num(x.get("shares")) or 0) * (num(x.get("price")) or 0)
        if x.get("code") not in ("P", "S") or x.get("deriv") or not (since <= str(x.get("date")) <= today) or re.fullmatch(r"\s*10% owner\s*", role):
            continue
        (buys if x["code"] == "P" else sells).setdefault(x.get("owner"), []).append((str(x["date"])[:10], dollars, role))
    keep = lambda by: {o: v for o, v in by.items() if sum(b[1] for b in v) >= least}
    return keep(buys), keep(sells)


def insiders_buying(buys, people):
    """{owner: trades} when enough of them bought - `people` insiders, or the CEO or CFO alone - else {}."""
    return buys if len(buys) >= people or any(TOP_ROLE.search(b[2]) for v in buys.values() for b in v) else {}


def say_buyers(buys, k=4):
    last = max(b[0] for v in buys.values() for b in v)
    who = "; ".join(f"{o} {money(sum(b[1] for b in v))}" for o, v in sorted(buys.items(), key=lambda kv: -sum(b[1] for b in kv[1]))[:k])
    return f"insiders bought on the open market, the last on {day(last)}: {who}"


def say_sellers(sells, days):
    return f"{plural(len(sells), 'insider')} sold {money(sum(b[1] for v in sells.values() for b in v))} on the open market in the last {days:g} days" if sells else None


def top_changes(sec):
    """The 8-K 5.02 records about a CEO, CFO or president, oldest first."""
    return sorted((k for k in (sec or {}).get("k502") or [] if isinstance(k, dict) and _d(k.get("filed")) and any(TOP.match(str(x).strip()) for x in k.get("titles") or [])),
                  key=lambda k: k["filed"])


def new_bosses(sec, since, today):
    """New CEOs, CFOs and presidents filed since `since` who are still there, newest first (interim ones don't count)."""
    top = top_changes(sec)
    return sorted((k for k in top if k.get("action") in CAME and not k.get("interim") and since <= k["filed"][:10] <= today
                   and not any(o.get("key") == k.get("key") and o.get("action") in LEFT and o["filed"] >= k["filed"] for o in top)),
                  key=lambda k: k["filed"], reverse=True)


def boss_left(sec, trade):
    """The 8-K that says the boss a trade was opened for is leaving, filed after the entry, or None."""
    b = trade.get("boss") or {}
    return next((k for k in (sec or {}).get("k502") or [] if b.get("key") and k.get("key") == b["key"] and k.get("action") in LEFT
                 and str(k.get("filed")) > str(trade.get("entryDate")) and (not k.get("titles") or any(TOP.match(str(x).strip()) for x in k["titles"]))), None)


def activists(sec, most=50.0):
    """Who holds 5 % or more under a Schedule 13D now (the holder who may push for change; a 13G is passive), each by its newest
    filing: [{name, cik, pct, filed, first}], biggest first. Not one that owns `most` % or more - that is the owner."""
    by = {}
    for r in sorted((r for r in (sec or {}).get("s13") or [] if isinstance(r, dict) and r.get("filed")), key=lambda r: str(r["filed"])):
        by.setdefault(r.get("cik") or r.get("name"), []).append(r)
    out = []
    for rows in by.values():
        now, p = rows[-1], num(rows[-1].get("pct"))
        if now.get("kind") == "13D" and p is not None and 5 <= p < most:
            out.append({"name": now.get("name"), "cik": now.get("cik"), "pct": p, "filed": str(now["filed"])[:10],
                        "first": next((str(r["filed"])[:10] for r in rows if r.get("kind") == "13D" and not r.get("amend")), None)})
    return sorted(out, key=lambda x: -x["pct"])


def activist_now(sec, cik):
    """That holder's stake by its newest filing, in %, or None when it has none on file."""
    rows = sorted((r for r in (sec or {}).get("s13") or [] if isinstance(r, dict) and r.get("cik") == cik and r.get("filed")), key=lambda r: str(r["filed"]))
    return num(rows[-1].get("pct")) if rows else None


# ------------------------------------------------------------------------------------------- banks and the Fed ----
def banks_and_fed(m, R):
    """{"weak": True / False / None, "banks", "fed", "asOf", "why"} - None: missing, half-known or too old."""
    d = m.fetch_json(f"{m.raw}/{SIGNAL}", timeout=30)
    tg = (d or {}).get("together") if isinstance(d, dict) else None
    if not isinstance(tg, dict):
        return {"weak": None, "why": "the banks-and-Fed reading can't be read"}
    out = {"weak": tg.get("both"), "banks": tg.get("banksWeak"), "fed": tg.get("fedWeak"), "asOf": d.get("generatedAt")}
    at = read_iso(d.get("generatedAt"))
    if at is None or (m.now - at).total_seconds() > R["signalMaxAgeDays"] * 86400:
        return dict(out, weak=None, why=f"the banks-and-Fed reading is from {str(d.get('generatedAt'))[:10] or 'an unknown day'}, too old to act on")
    if out["weak"] is None:
        return dict(out, why="half of the banks-and-Fed reading is missing")
    w = lambda x: "weak" if x else "not weak"
    return dict(out, why=f"banks {w(out['banks'])}, the Fed {w(out['fed'])} (read {day(at.date().isoformat())})")


# ------------------------------------------------------------------------------------------------------ earnings ----
def last_report(cal, today, m, least=0.05):
    """The newest earnings report with an estimate and an actual: {date, sessions (since), est, act, surprise} or None.
    `least`: an estimate closer to zero than this makes any surprise look huge - not used."""
    q = (cal or {}).get("q") or {}
    e, a = num(q.get("e")), num(q.get("a"))
    if not _d(q.get("d")) or str(q["d"]) > today or e is None or a is None or abs(e) < least:
        return None
    return {"date": str(q["d"])[:10], "sessions": m.sessions(q["d"], today), "est": e, "act": a, "surprise": (a - e) / abs(e)}


def next_report(cal, today, m):
    """(date, sessions until it) of the next earnings report, or (None, None)."""
    d = str(((cal or {}).get("next") or {}).get("date") or "")[:10]
    return (d, m.sessions(today, d)) if _d(d) and d >= today else (None, None)


def finished(m, ticker):
    """[(date, close)] through the last finished session, or None. A history one session behind is completed with the quote's
    own previous close; one further behind is not used."""
    u = m.universe.get(ticker) or {}
    h = [(d, c) for d, c in (m.history(ticker, u.get("repo")) or []) if d < m.date] if u.get("repo") else []
    if not h:
        return None
    late = m.sessions(h[-1][0], m.date)                      # 1 = the last bar is the session before today
    if late <= 1:
        return h
    if late == 2 and num(u.get("closeYest")):
        return h + [(m.prev_session(), num(u["closeYest"]))]
    return None


def levels(t, u, m, files):
    """Where a price stands against its own past, on the closes through the last finished session: {"close", "m50" (the 50-day
    average), "h52" / "l52" (the 52-week closing high and low), "back" (its close a month ago), "through"}, or None. From the
    market statistics when they reach that session, else from the daily history. Not used when that close and the book's own
    previous close are 2 % apart: a split, or another company's figures."""
    if str(u.get("currency") or "USD") != "USD":
        return None
    s, r = files.stats(t), None
    px, m1 = num(s.get("px")), num((s.get("r") or {}).get("1m"))
    if px and m1 is not None and str(s.get("d")) == m.prev_session() and num(s.get("m50")) and s.get("h52") and s.get("l52") and (num(s.get("n")) or 0) >= 60:
        r = {"close": px, "m50": num(s["m50"]), "h52": num(s["h52"][0]), "l52": num(s["l52"][0]), "back": px / (1 + m1 / 100), "through": str(s["d"])}
    else:
        h = finished(m, t)
        if h and len(h) >= 60:
            c = [x for _, x in h]
            r = {"close": c[-1], "m50": sum(c[-50:]) / 50, "h52": max(c[-252:]), "l52": min(c[-252:]), "back": c[-22], "through": h[-1][0]}
    y = num(u.get("closeYest"))
    return None if not r or (y and abs(y / r["close"] - 1) > 0.02) else r


def close_before(hist, d):
    """The last close before the day `d`."""
    return next((c for x, c in reversed(hist or []) if x < d), None)


# -------------------------------------------------------------------------------------------------------- guards ----
def last_pass(m):
    """This is the session's last pass: the next one comes after the close."""
    left = (m.sess or {}).get("minutesToClose")
    return left is not None and left <= LAST_PASS_MIN


def guards(t, u, m, R):
    """Why no trader may buy this name today (VAL's own guards), or None."""
    if m.renamed(u):
        return "the company behind the symbol changed in the last 30 days"
    red = [x for x in (m.filings(t) or {}).get("red30") or [] if x in m.no_long_items]
    if red:
        return f"an 8-K in the last 30 days: {', '.join(m.no_long_items[x] for x in red)}"
    return quote_guard(t, u, m, R)


def quote_guard(t, u, m, R):
    """The part of the guards that holds for every trade, long or short. The first two come from the record of company events (z371):
    a company that trades no more under this ticker, and one that is being bought - its price follows the deal, not the case for it."""
    if m.company is not None:
        gone, deal = m.company.stopped(t, m.date), m.company.pending.get(t)
        if gone or deal:
            return gone or f"{deal.get('by') or 'another company'} is buying it: its price follows that deal"
    if m.renamed(u):
        return "the company behind the symbol changed in the last 30 days"
    hist = m.history(t, u.get("repo")) if u.get("repo") else None
    if not hist or len(hist) < R["minSessionsOfHistory"]:
        return f"fewer than {R['minSessionsOfHistory']:g} sessions of price history"
    dead = rb.dead_quote(u, hist, m.date)
    return f"the quote isn't trading ({dead})" if dead else None


def cap_of(u):
    return num(u.get("marketcapUSD")) or num(u.get("marketcap"))
