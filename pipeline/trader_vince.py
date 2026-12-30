# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/trader_vince.py
#  z360 - VINCE: US regional banks and US tech with good numbers, bought after a change at the top (the Trading Floor, build
#  order #10; rules approved by Collin 2026-12-30, TRAPP2-FIRM ROSTER.md; the numbers are data: config/floor/mandates.json).
#    A BANK    earns 12 %+ a year on its tangible book, costs at most 1.7 x that book, and the book is higher than a year ago
#    A TECH CO sales +10 %, operating margin 10 %+, free cash flow 3 %+ of its market value
#    A REASON AT THE TOP (5 % of his book instead of 2.5 %): a new CEO, CFO or president in 12 months, or insiders buying on
#              the open market in 90 days (two people, or the CEO or CFO). He waits 10 sessions after the news.
#    OUT       12 % under the entry · the new boss leaves · the management score under 45 · the numbers break (a bank's
#              tangible book falls two quarters in a row, a tech company's sales growth drops under 5 %) · 12 months
#  Every trade carries its written case before it is made: what he sees, and what would prove him wrong.
#
#  How the figures are read (each of these moved a name when it was built, 12-30):
#    * tangible book is what belongs to the COMMON holders, because that is what the price buys: equity - preferred stock -
#      goodwill - other intangibles. Some banks file preferred stock inside their capital surplus and the filed line reads 0
#      (PNC: 5.9 of its 62.4 billion); then the gap to Yahoo's book value a share gives it, when it is 3 % of equity or more.
#    * its profit is the common holders' too: earnings a share times the shares, never more than the profit it reported.
#    * a bank whose filing has no goodwill line takes it from the second source (WAL: 0.64 billion).
#    * free cash flow is checked against the second source's statements for the same twelve months, because a filing can keep
#      some capital spending on other lines (SR-150); when the two are 10 % apart the lower one counts.
#    * a figure the filing and Yahoo disagree on, in another currency, or over 200 days old is not used.
#  Sources: TRAPP2-ANALYTICS data/fin/<T>.json (statements as filed), data/derived/fundamentals.json (twelve months as filed),
#  data/sec/<T>.json (8-K 5.02 changes, Form 4 trades), the books' data/financials/<T>.json (Yahoo's statements).
#  An 8-K about officers that the reader hasn't read yet can't name a boss: such a name can still be bought on its numbers,
#  and the trade says the filing is unread.
# ============================================================
import re
import urllib.parse
from datetime import date, timedelta

import risk_book as rb
from floor_book import num, pct

ID = "VINCE"
TOP = re.compile(r"^(?:co-)?(?:ceo|chief executive officer|cfo|chief financial officer|president)$", re.I)
TOP_ROLE = re.compile(r"\b(?:CEO|Chief Executive|CFO|Chief Financial)\b", re.I)
CAME, LEFT = ("appointed", "elected"), ("resigned", "terminated", "not standing")
MON = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _d(s):
    try:
        return date.fromisoformat(str(s)[:10])
    except ValueError:
        return None


def day(s):
    d = _d(s)
    return f"{MON[d.month - 1]} {d.day}, {d.year}" if d else "an unknown day"


def money(x):
    return f"${x / 1e9:,.2f}B" if abs(x) >= 1e9 else f"${x / 1e6:,.1f}M" if abs(x) >= 1e6 else f"${x:,.0f}"


def _gap(a, b):
    a, b = _d(a), _d(b)
    return 9999 if not a or not b else abs((a - b).days)


# ------------------------------------------------------------------------------------------------------- figures ----
def _quarters(rows):
    return sorted((q for q in rows or [] if isinstance(q, dict) and _d(q.get("date"))), key=lambda q: q["date"], reverse=True)


def _line(quarters, i, key, second):
    """A balance-sheet line of quarter i: the filing's, else the second source's for that date, else the nearest quarter's
    (goodwill doesn't come and go between two filings), else 0. -> (value, "filed" | "second" | "none")"""
    v = num(quarters[i].get(key))
    if v is not None:
        return v, "filed"
    if key == "goodwill":                                  # Yahoo's 'intangibles' hold a bank's servicing rights: not used
        for q in second:
            if _gap(q["date"], quarters[i]["date"]) <= 10 and num(q.get(key)) is not None:
                return num(q[key]), "second"
    near = sorted((j for j in range(len(quarters)) if num(quarters[j].get(key)) is not None), key=lambda j: abs(j - i))
    return (num(quarters[near[0]][key]), "filed") if near else (0.0, "none")


def bank_figures(u, fin, fu, second, today, R):
    """-> {"ok", "why", "ret", "ptb", "book", "bookYearAgo", "falling", "end", "facts"} for a bank, on common tangible book."""
    qs = _quarters((fin or {}).get("balanceQuarterly"))
    out = {"group": "bank", "ok": False, "falling": None}
    if not qs or num(qs[0].get("totalStockholdersEquity")) is None:
        return dict(out, why="no quarterly balance sheet on file")
    end = out["end"] = qs[0]["date"][:10]
    if _gap(end, today) > R["maxFigureAgeDays"]:
        return dict(out, why=f"its newest balance sheet is from {day(end)}")
    ysq = _quarters((second or {}).get("balanceQuarterly"))
    mc = num(u.get("marketcapUSD")) or num(u.get("marketcap"))
    fu = fu or {}
    pref, pref_src = num((fu.get("b") or {}).get("pref")) or 0.0, "as filed"
    eq0 = num(qs[0]["totalStockholdersEquity"])
    px, cy, pby = num(u.get("price")), num(u.get("closeYest")), num(u.get("pbYahoo"))
    if pref <= 0 and mc and px and cy and pby and pby > 0:
        gap = eq0 - cy / pby * (mc / px)
        if 0.03 <= gap / eq0 <= 0.5:
            pref, pref_src = gap, "from Yahoo's book value a share; the filed line reads 0"
    net, gw_src = [], "filed"
    for i, q in enumerate(qs[:6]):
        e = num(q.get("totalStockholdersEquity"))
        if e is None:
            break
        gw, src = _line(qs, i, "goodwill", ysq)
        gw_src = src if i == 0 else gw_src
        net.append((q["date"][:10], e - gw - _line(qs, i, "intangibleAssets", ysq)[0]))
    book = net[0][1] - max(0.0, pref)
    year = next((v for d, v in net[1:] if abs(_gap(d, end) - 365) <= 25), None)
    out.update(book=book, bookYearAgo=year, falling=(len(net) >= 3 and net[0][1] < net[1][1] < net[2][1]))
    eps, dil = num((fu.get("t") or {}).get("eps")), num((fu.get("dil") or [None])[0])
    ttm = (fin or {}).get("ttm") or {}
    ni = num(ttm.get("netIncome")) if _gap(ttm.get("through"), end) <= 10 else None
    if eps is not None and dil and _gap(fu.get("end"), end) <= 10 and (fu.get("use") or {}).get("eps") and not set(fu.get("q") or []) & {"fx", "stale", "basis?"}:
        # a share's earnings are the common holders' (after preferred dividends), but times today's shares they are more than
        # the bank made when it issued stock for a purchase (PB: 0.66 against 0.57 billion) - never more than it reported
        ni = eps * dil if ni is None else min(ni, eps * dil)
    if book <= 0 or not mc:
        return dict(out, why="no tangible book" if book <= 0 else "no market value")
    if ni is None:
        return dict(out, why="no twelve months of profit to its newest quarter")
    ret, ptb = ni / book, mc / book
    grows = year is not None and net[0][1] > year
    out.update(ret=ret, ptb=ptb, rank=ni / mc, facts=[
        {"what": "profit over tangible book, a year", "value": f"{pct(ret)} ({R['bankMinReturnPct']:g} % or more)", "kind": "fact", "asOf": end},
        {"what": "price over tangible book", "value": f"{ptb:.2f}x ({R['bankMaxPriceToBook']:g}x at most)", "kind": "fact", "asOf": end},
        {"what": "tangible book against a year ago", "value": f"{(net[0][1] / year - 1) * 100:+.1f} %" if year and year > 0 else "no figure a year ago", "kind": "fact", "asOf": end},
        {"what": "tangible book", "value": f"${book / 1e9:,.2f}B, the common holders'" + (f" (${pref / 1e9:,.2f}B of preferred stock left out, {pref_src})" if pref > 0 else "")
         + {"filed": "", "second": "; goodwill from the second source", "none": "; no goodwill line in either source"}[gw_src], "kind": "fact", "asOf": end}])
    fail = ([f"earns {pct(ret)} on its tangible book, not {R['bankMinReturnPct']:g} %"] if ret * 100 < R["bankMinReturnPct"] else []) \
        + ([f"costs {ptb:.2f}x its tangible book, over {R['bankMaxPriceToBook']:g}x"] if ptb > R["bankMaxPriceToBook"] else []) \
        + (["its tangible book is not higher than a year ago"] if not grows else [])
    return dict(out, ok=not fail, why="; ".join(fail))


def second_cash(doc, end):
    """Free cash flow for the twelve months to `end` from the second source's statements, or None."""
    row = lambda q: None if num(q.get("operatingCashFlow")) is None or num(q.get("capitalExpenditure")) is None \
        else num(q["operatingCashFlow"]) - abs(num(q["capitalExpenditure"]))
    qs = _quarters((doc or {}).get("cashflowQuarterly"))
    for i, q in enumerate(qs):
        if _gap(q["date"], end) <= 45:
            four = qs[i:i + 4]
            if len(four) == 4 and all(row(x) is not None for x in four) and 250 <= _gap(four[0]["date"], four[3]["date"]) <= 300:
                return sum(row(x) for x in four)
            break
    return next((row(q) for q in _quarters((doc or {}).get("cashflow")) if _gap(q["date"], end) <= 45 and row(q) is not None), None)


def tech_figures(u, fu, second, today, R):
    """-> the same shape for a tech company. `second`: Yahoo's statements, or None when they weren't needed or read."""
    out = {"group": "tech", "ok": False}
    t, use, flags = (fu or {}).get("t") or {}, (fu or {}).get("use") or {}, set((fu or {}).get("q") or [])
    end = out["end"] = (fu or {}).get("end")
    if not t or not end:
        return dict(out, why="no filed twelve months")
    if flags & {"fx", "stale"} or _gap(end, today) > R["maxFigureAgeDays"]:
        return dict(out, why="its filed figures are in another currency or too old")
    if use.get("rev") is None:
        return dict(out, why="the filing and Yahoo disagree on its sales")
    old = [k for k in ("rev", "oi", "ocf", "capex") if _gap(((fu or {}).get("te") or {}).get(k) or end, end) > 45]
    g = ((fu or {}).get("g") or {}).get("rev") or [None]
    rev, oi, cash = num(t.get("rev")), num(t.get("oi")), num(t.get("fcf"))
    mc = num(u.get("marketcapUSD")) or num(u.get("marketcap"))
    growth = out["growth"] = num(g[0])
    if old or growth is None or oi is None or not rev or rev <= 0 or cash is None or not mc:
        return dict(out, why="a filed figure is missing (" + ", ".join(k for k, miss in (
            ("sales growth", growth is None), ("operating profit", oi is None), ("free cash flow", cash is None), ("market value", not mc),
            ("some lines are from an older period", bool(old))) if miss) + ")")
    other = second_cash(second, end)
    note = "one source: Yahoo has no statements for the same twelve months" if other is None else "both sources agree"
    if other is not None and abs(cash - other) > 0.10 * max(abs(cash), abs(other)):
        note = f"the filing gives ${cash / 1e9:,.2f}B, Yahoo's statements ${other / 1e9:,.2f}B: the lower one counts"
        cash = min(cash, other)
    margin, yld = oi / rev, cash / mc
    out.update(margin=margin, yld=yld, rank=yld, facts=[
        {"what": "sales, twelve months", "value": f"{growth * 100:+.1f} % (+{R['techMinSalesGrowthPct']:g} % or more)", "kind": "fact", "asOf": end},
        {"what": "operating margin", "value": f"{pct(margin)} ({R['techMinMarginPct']:g} % or more)", "kind": "fact", "asOf": end},
        {"what": "free cash flow over market value", "value": f"{pct(yld)} ({R['techMinCashYieldPct']:g} % or more); {note}", "kind": "fact", "asOf": end}])
    fail = ([f"sales grew {pct(growth)}, not {R['techMinSalesGrowthPct']:g} %"] if growth * 100 < R["techMinSalesGrowthPct"] else []) \
        + ([f"its operating margin is {pct(margin)}, not {R['techMinMarginPct']:g} %"] if margin * 100 < R["techMinMarginPct"] else []) \
        + ([f"free cash flow is {pct(yld)} of its market value, not {R['techMinCashYieldPct']:g} %"] if yld * 100 < R["techMinCashYieldPct"] else [])
    return dict(out, ok=not fail, why="; ".join(fail))


# ------------------------------------------------------------------------------------------- the reason at the top ----
def reason_at_top(sec, m, R):
    """What the filings say about the top: {"kind": "boss" | "insiders" | None, "text", "who", "key", "date",
    "wait": a sentence when the news is under 10 sessions old, "unread": 8-Ks about officers nobody has read}."""
    sec = sec or {}
    today, out = m.date, {"kind": None, "text": None, "wait": None, "unread": [], "sold": None}
    age = lambda d: m.sessions(d, today)
    boss_from = (_d(today) - timedelta(days=round(R["bossMonths"] * 30.44))).isoformat()
    top = [k for k in sec.get("k502") or [] if isinstance(k, dict) and _d(k.get("filed")) and any(TOP.match(str(x).strip()) for x in k.get("titles") or [])]
    came = sorted((k for k in top if k.get("action") in CAME and not k.get("interim") and boss_from <= k["filed"][:10] <= today
                   and not any(o.get("key") == k.get("key") and o.get("action") in LEFT and o["filed"] >= k["filed"] for o in top)),
                  key=lambda k: k["filed"], reverse=True)
    news = [k for k in top if k["filed"][:10] <= today and age(k["filed"]) < R["waitSessions"]]
    seen = sec.get("k502Seen") or {}
    for e in sec.get("events") or []:
        if isinstance(e, dict) and "5.02" in (e.get("items") or []) and e.get("acc") not in seen and str(e.get("date")) >= boss_from:
            out["unread"].append(str(e["date"])[:10])
    if news:
        k = max(news, key=lambda x: x["filed"])
        out["wait"] = f"{k.get('name')} ({k.get('action')}, {', '.join(k.get('titles') or [])[:60]}) was filed {day(k['filed'])}, {age(k['filed'])} sessions ago"
    elif any(age(d) < R["waitSessions"] for d in out["unread"]):
        d = max(out["unread"])
        out["wait"] = f"a filing about its officers from {day(d)} hasn't been read yet, {age(d)} sessions old"
    # insiders buying on the open market: officers and directors, not a fund that only owns 10 %
    since, by, sold = (_d(today) - timedelta(days=R["insiderDays"])).isoformat(), {}, {}
    for x in sec.get("insiderTx") or []:
        role, dollars = str(x.get("role") or ""), (num(x.get("shares")) or 0) * (num(x.get("price")) or 0)
        if x.get("code") not in ("P", "S") or x.get("deriv") or not (since <= str(x.get("date")) <= today) or re.fullmatch(r"\s*10% owner\s*", role):
            continue
        if x["code"] == "S":
            sold[x.get("owner")] = sold.get(x.get("owner"), 0) + dollars
        else:
            by.setdefault(x.get("owner"), []).append((str(x["date"])[:10], dollars, role))
    sold = {o: v for o, v in sold.items() if v >= R["minInsiderBuy"]}
    if sold:                                                 # no rule reads it; a case that leaves it out is half a case
        out["sold"] = f"{len(sold)} insider{'s' if len(sold) > 1 else ''} sold {money(sum(sold.values()))} on the open market in the last {R['insiderDays']:g} days"

    def buyers(old_enough):
        got = {o: [b for b in v if not old_enough or age(b[0]) >= R["waitSessions"]] for o, v in by.items()}
        got = {o: v for o, v in got.items() if sum(b[1] for b in v) >= R["minInsiderBuy"]}
        return got if len(got) >= R["insiderBuyers"] or any(TOP_ROLE.search(b[2]) for v in got.values() for b in v) else {}
    old, now = buyers(True), buyers(False)
    if came and age(came[0]["filed"]) >= R["waitSessions"]:
        k = came[0]
        ttl = next(x for x in k["titles"] if TOP.match(str(x).strip()))
        out.update(kind="boss", who=k.get("name"), key=k.get("key"), title=ttl, date=k["filed"][:10],
                   text=f"a new {ttl}, {k.get('name')}, filed {day(k['filed'])} ({age(k['filed'])} sessions ago)")
    elif old:
        who = "; ".join(f"{o} ${sum(b[1] for b in v):,.0f}" for o, v in sorted(old.items(), key=lambda kv: -sum(b[1] for b in kv[1]))[:4])
        last = max(b[0] for v in old.values() for b in v)
        out.update(kind="insiders", date=last, text=f"insiders bought on the open market, the last on {day(last)}: {who}")
    elif now and not out["wait"]:
        last = max(b[0] for v in now.values() for b in v)
        out["wait"] = f"insiders bought on the open market up to {day(last)}, under {R['waitSessions']:g} sessions ago"
    return out


def boss_left(sec, trade):
    """The 8-K that says the boss he bought for is leaving, filed after the entry, or None."""
    b = trade.get("boss") or {}
    for k in (sec or {}).get("k502") or []:
        if b.get("key") and k.get("key") == b["key"] and k.get("action") in LEFT and str(k.get("filed")) > str(trade.get("entryDate")) \
                and (not k.get("titles") or any(TOP.match(str(x).strip()) for x in k["titles"])):
            return k
    return None


# --------------------------------------------------------------------------------------------------------- the pass ----
class Files:
    """The files a look needs, read once. 'missing' names what could not be read, so a gap is said and not guessed."""

    def __init__(self, m):
        self.m, self.c = m, {}

    def get(self, repo, path):
        k = f"{repo}/main/{path}"
        if k not in self.c:
            self.c[k] = self.m.fetch_json(f"{self.m.raw}/{k}", timeout=30)
        return self.c[k]

    def fin(self, t):
        return self.get("TRAPP2-ANALYTICS", f"data/fin/{urllib.parse.quote(t)}.json")

    def sec(self, t):
        return self.get("TRAPP2-ANALYTICS", f"data/sec/{urllib.parse.quote(t)}.json")

    def fund(self, t):
        return (((self.get("TRAPP2-ANALYTICS", "data/derived/fundamentals.json") or {}).get("tickers")) or {}).get(t)

    def second(self, t, u):
        return self.get(u["repo"], f"data/financials/{urllib.parse.quote(t)}.json") if u.get("repo") else None


def group_of(u, R):
    if str(u.get("country") or "") != R["country"] or rb.fund_reason(u):
        return None
    return "bank" if u.get("industry") == R["bankIndustry"] else "tech" if u.get("sector") == R["techSector"] else None


def figures(t, u, grp, files, today, R):
    fu = files.fund(t)
    if grp == "bank":
        fin = files.fin(t)
        qs = _quarters((fin or {}).get("balanceQuarterly"))
        need = bool(qs) and not any(num(q.get("goodwill")) is not None for q in qs)
        return bank_figures(u, fin, fu, files.second(t, u) if need else None, today, R)
    f = tech_figures(u, fu, None, today, R)
    return tech_figures(u, fu, files.second(t, u), today, R) if f["ok"] else f       # the second source only for a name that passes


def guards(t, u, m, R):
    """Why no trader may open this name today (VAL's own guards), or None."""
    if m.renamed(u):
        return "the company behind the symbol changed in the last 30 days"
    red = [x for x in (m.filings(t) or {}).get("red30") or [] if x in m.no_long_items]
    if red:
        return f"an 8-K in the last 30 days: {', '.join(m.no_long_items[x] for x in red)}"
    hist = m.history(t, u.get("repo")) if u.get("repo") else None
    if not hist or len(hist) < R["minSessionsOfHistory"]:
        return f"fewer than {R['minSessionsOfHistory']:g} sessions of price history"
    dead = rb.dead_quote(u, hist, m.date)
    return f"the quote isn't trading ({dead})" if dead else None


def look(m, files, R, skip=()):
    """Every name he may trade -> the ones whose numbers are right, best first: [{t, u, group, fig, reason, mgmt, why}] where why
    says what stops a buy today (None: nothing), and the counts."""
    n = {"bank": 0, "tech": 0, "small": 0, "numbers": 0}
    rows = []
    for t, u in m.universe.items():
        if u.get("repo") not in R["books"]:
            continue
        grp = group_of(u, R)
        if not grp:
            continue
        n[grp] += 1                                          # counted before the ones he holds are left out: none at all = a book is missing
        if t in skip:
            continue
        mc, dv = num(u.get("marketcapUSD")) or num(u.get("marketcap")), num(u.get("dv20USD"))
        if not mc or mc < R["minMarketCap"] or not dv or dv < R["minDollarVolume"]:
            n["small"] += 1
            continue
        fig = figures(t, u, grp, files, m.date, R)
        if not fig["ok"]:
            continue
        n["numbers"] += 1
        g = m.management(t)
        score = num((g or [None])[0])
        why = f"management score {score:.0f}, under {R['minManagementScore']:g}" if score is not None and score < R["minManagementScore"] else None
        why = why or ("its tangible book fell two quarters in a row" if fig.get("falling") else None) or guards(t, u, m, R)
        rs = reason_at_top(files.sec(t), m, R)
        if not why and rs["wait"]:
            why = f"waits: {rs['wait']}"
        rows.append({"t": t, "u": u, "group": grp, "fig": fig, "reason": rs, "mgmt": score, "why": why})
    rows.sort(key=lambda r: (r["reason"]["kind"] is None, -r["fig"]["rank"], r["t"]))
    return rows, n


def write_case(r, size, price, R):
    """The written case: what he sees, and what would prove him wrong."""
    f, rs = r["fig"], r["reason"]
    n = "; ".join(f"{x['what']}: {x['value']}" for x in f["facts"][:3])
    see = [("A US regional bank. " if r["group"] == "bank" else "A US tech company. ") + n[0].upper() + n[1:] + f" (to {day(f['end'])}).",
           f"The reason at the top: {rs['text']}." if rs["kind"] else "No reason at the top on file, so half size: only the numbers are right."]
    if rs["sold"]:
        see.append(f"Against it: {rs['sold']}.")
    if rs["unread"]:
        k = len(rs["unread"])
        see.append(f"{k} filing{'s' if k > 1 else ''} about its officers {'have' if k > 1 else 'has'}n't been read yet (the newest from {day(max(rs['unread']))}), so a new boss could be missing here.")
    see.append(f"Management score {r['mgmt']:.0f}." if r["mgmt"] is not None else "No management score on file.")
    see.append(f"{size:.1f} % of the book at ${price:,.2f}.")
    wrong = [f"the price at ${price * (1 - R['stopPct'] / 100):,.2f}, {R['stopPct']:g} % lower"]
    if rs["kind"] == "boss":
        wrong.append(f"{rs['who']} leaves")
    wrong.append(f"the management score under {R['minManagementScore']:g}")
    wrong.append(f"its tangible book falls {R['bookFallsQuarters']:g} quarters in a row" if r["group"] == "bank" else f"sales growth under {R['techExitGrowthPct']:g} %")
    wrong.append(f"{R['maxMonths']:g} months without being right")
    return {"see": see, "wrongIf": wrong}


def exits_now(book, m, R, keep):
    """The price exit, every pass."""
    for t in book.open():
        ret = num(t.get("returnPct"))
        if t["id"] not in keep and ret is not None and ret <= -R["stopPct"] and m.quote(t["ticker"]):
            r = book.sell(t, "stop", f"{ret:+.1f} % from the entry; the case said {R['stopPct']:g} % would prove it wrong")
            if r is not None:
                book.say("close", f"sold at ${t['exitPrice']:,.2f}, {ret:+.1f} % (${r:+,.2f}): the price proved the case wrong", t["ticker"])


def exits_daily(book, m, files, R, keep):
    """Once a session: the boss, the score, the numbers, the clock."""
    for t in book.open():
        tk, u = t["ticker"], m.universe.get(t["ticker"]) or {}
        g = m.management(tk)
        score = num((g or [None])[0])
        left = boss_left(files.sec(tk), t) if t.get("boss") else None
        fig = figures(tk, u, t.get("group"), files, m.date, R) if u and t.get("group") else {}
        why = kind = None
        if left:
            kind, why = "boss-left", f"{left.get('name')} is leaving (8-K filed {day(left.get('filed'))})"
        elif score is not None and score < R["minManagementScore"]:
            kind, why = "management", f"the management score fell to {score:.0f}, under {R['minManagementScore']:g}"
        elif t.get("group") == "bank" and fig.get("falling"):
            kind, why = "numbers-broke", f"its tangible book fell two quarters in a row (to {day(fig.get('end'))})"
        elif t.get("group") == "tech" and fig.get("growth") is not None and fig["growth"] * 100 < R["techExitGrowthPct"]:
            kind, why = "numbers-broke", f"sales growth is down to {pct(fig['growth'])}, under {R['techExitGrowthPct']:g} %"
        elif _d(t.get("entryDate")) and (_d(m.date) - _d(t["entryDate"])).days >= round(R["maxMonths"] * 30.44):
            kind, why = "time", f"held {R['maxMonths']:g} months"
        if not why:
            continue
        if t["id"] in keep or not m.quote(tk):
            book.say("note", f"{why} - out as soon as there is a price to trade on", tk)
            continue
        r = book.sell(t, kind, why)
        if r is not None:
            book.say("close", f"sold at ${t['exitPrice']:,.2f}, {t['returnPct']:+.1f} % (${r:+,.2f}): {why}", tk)


def entries(book, m, rows, R):
    """Buys, best first and the group with less money in it first, inside every limit."""
    why = book.halted()
    if why:
        book.say("limit", why)
        return
    sold = {}
    for t in book.trades:
        if t.get("status") == "closed":
            sold[t["ticker"]] = max(sold.get(t["ticker"], ""), str(t.get("exitDate") or ""))
    value, bought = book.value, 0
    in_group = {g: sum(book.worth(t) for t in book.open() if t.get("group") == g) for g in ("bank", "tech")}
    held = {rb.link_key(t) for t in book.held()}
    left = [r for r in rows if not r["why"]]
    while left and bought < R["newPerSession"]:
        if len(book.open()) >= R["maxPositions"]:
            book.say("limit", f"{R['maxPositions']:g} stocks held, the most he may hold")
            return
        # a reason at the top goes before numbers alone; then the half of the book with less money in it; then the cheaper name
        left.sort(key=lambda r: (r["reason"]["kind"] is None, in_group[r["group"]], -r["fig"]["rank"], r["t"]))
        r = left.pop(0)
        t, u = r["t"], m.quote(r["t"])
        if rb.link_key(t) in held:
            continue
        if sold.get(t) and m.sessions(sold[t], m.date) < R["rebuySessions"]:
            r["why"] = f"sold {day(sold[t])}; he waits {R['rebuySessions']:g} sessions before buying a name back"
            continue
        if not u:
            r["why"] = "no quote under 30 minutes old"
            continue
        size = min(R["sizeWithReasonPct"] if r["reason"]["kind"] else R["sizeNumbersPct"], R["maxLossPerTradePct"] / R["stopPct"] * 100)
        dollars = size / 100 * value
        if in_group[r["group"]] + dollars > R["maxGroupPct"] / 100 * value:
            r["why"] = f"{'banks' if r['group'] == 'bank' else 'tech'} would be over {R['maxGroupPct']:g} % of the book"
            continue
        dollars = min(dollars, R["maxPctOfDayVolume"] / 100 * num(u.get("dv20USD")), book.cash)
        size = dollars / value * 100
        case = write_case(r, size, u["price"], R)
        b = r["reason"]
        tr = book.buy(t, u, dollars, "reason at the top" if b["kind"] else "numbers",
                      group=r["group"], setup=f"{r['group']}, {'new boss' if b['kind'] == 'boss' else 'insiders buying' if b['kind'] else 'numbers only'}",
                      style=f"VINCE {r['group']}", stopPrice=round(u["price"] * (1 - R["stopPct"] / 100), 4), targetPrice=None,
                      boss=({k: b.get(k) for k in ("who", "key", "title", "date")} if b["kind"] == "boss" else None),
                      case=case, facts=r["fig"]["facts"], rationale=[" ".join(case["see"]), "What would prove it wrong: " + "; ".join(case["wrongIf"]) + "."],
                      risk={"riskPct": round(size * R["stopPct"] / 100, 3), "sizedBy": "a reason at the top" if b["kind"] else "numbers only", "effStopPct": R["stopPct"]},
                      horizonClass="long", horizonReason=f"3 to {R['maxMonths']:g} months", minHoldDays=0,
                      plannedExitBy=(_d(m.date) + timedelta(days=round(R["maxMonths"] * 30.44))).isoformat(),
                      mgmtAtEntry=m.management_card(t), filings=m.filings_card(t), catalyst=m.catalyst(t))
        if not tr:
            r["why"] = "not enough cash"
            continue
        r["why"] = "bought"
        bought += 1
        in_group[r["group"]] += tr["notional"]
        held.add(rb.link_key(t))
        book.say("take", f"bought ${tr['notional']:,.0f} at ${tr['entryPrice']:,.2f}, {size:.1f} % of the book. " + " ".join(case["see"][:3 if b["sold"] else 2]), t)


def run(book, m, R, on=True, kind="session"):
    """One pass. Off with positions open: he opens nothing and his exits keep running."""
    book.settle()
    keep = book.mark(closing=kind == "close")
    if kind == "close":
        return book.finish()
    exits_now(book, m, R, keep)
    book.checkpoint()                                        # his stops are kept, whatever a file does further down
    st = book.state
    if m.entries_open and st.get("looked") != m.date:
        files = Files(m)
        exits_daily(book, m, files, R, keep)
        book.checkpoint()
        if on:
            rows, n = look(m, files, R, skip=book.held())
            if not n["bank"] or not n["tech"] or not files.get("TRAPP2-ANALYTICS", "data/derived/fundamentals.json"):
                book.say("note", "the books or the filed figures can't be read this pass - he looks again at the next one")
                return book.finish()
            entries(book, m, rows, R)
            book.doc["look"] = {"date": m.date, "at": m.now_iso, "banks": n["bank"], "tech": n["tech"], "tooSmall": n["small"], "numbersRight": n["numbers"],
                                "names": [{"t": r["t"], "group": r["group"], "price": r["u"]["price"], "facts": [x["value"] for x in r["fig"]["facts"][:3]],
                                           "reason": r["reason"]["text"], "unread": len(r["reason"]["unread"]), "mgmt": r["mgmt"], "state": r["why"] or "right, not bought today"}
                                          for r in rows]}
            book.say("scan", f"{n['bank']} regional banks and {n['tech']} tech companies looked at; the numbers are right at {n['numbers']}, "
                     f"{sum(1 for r in rows if r['reason']['kind'])} of them with a reason at the top, {sum(1 for r in rows if str(r['why']).startswith('waits'))} too soon after the news; "
                     f"{sum(1 for r in rows if r['why'] == 'bought')} bought")
        st["looked"] = m.date
    return book.finish()
