# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/floor.py
#  z291 - THE VIRTUAL TRADING FLOOR, FIRST CHIPS (build order #10; §1o, the blueprint in TRAPP2-FIRM). Nothing here
#  changes how today's bot trades. Owner: "chip by chip … get it ready for this roll out" (12-18 1542 ET); "they should
#  all have their own book … the 10th … the floor overall, how it's performed" (12-22 1048 ET).
#    * the roster (config/floor/roster.json): the nine; VAL is the original bot - the runner's journal is her book; the
#      other eight trade nothing until Collin sets their mandates (TRAPP2-FIRM ROSTER.md - every cell TBD)
#      (eleven since 12-30; the rules of all but VAL are set, z360 and z366 gave the ten of them code - all but VAL switched off)
#    * desk_of(trade): every trade's desk ('VAL' when none was recorded - all of today's trades are hers)
#    * desk_scores(): each desk's book (trades, open, closed, won / lost, win rate, realized P/L, open at cost) and the
#      10th - the floor overall - the desks added up: not a trader, not a shared pot
#    * signal_registry(): every signal the bot blends - its source, base and learned weight, company or market,
#      long-term or swing, how often it leaned the trade's way and won, and which trader the 12-18 proposal says leans
#      on it (the mandate table's raw material)
#    * floor_doc() -> data/floor/floor.json (written with the journal; the Bets tab's Trading Floor card reads it)
#  z295 - chip (4), THE DECISION LOG (the blueprint's decision history, §10): decisions_doc() -> data/floor/decisions.json,
#  one record per trade - its desk, the thesis in the bot's own words, the evidence (each signal at entry and whether it
#  leaned the trade's way), the context it had (credit, management, the web, early warning, valuation, the earnings
#  date …) each labelled fact / sourced / model estimate / opinion (§1o's core rule), conviction as confidence - not a
#  probability, the sizing and why, the exit plan, and what it knew when (each input's as-of time). A record is built
#  the first time a pass sees the trade and then kept as first written: no pass rewrites its entry part (the original
#  thesis is kept for audit) and none is ever dropped. Trades already in the journal at the first build are written from
#  their entry fields and marked atEntry false (their stop and target read as they stand then - a review may have moved
#  the stop since). At close the post-trade review is added once: the stock's move entry -> exit, in the trade's
#  direction, against the market (SPY) and the sector's ETF over the same days, beside the bot's own lesson (what it
#  validated, what misled it). One trade can't separate skill from luck; a desk's run of reviews can. No decision
#  changes.
#  z360 - OTHER TRADERS' BOOKS: floor_doc() takes the books of traders that have one (data/floor/books/<ID>.json,
#  floor_book.py). Their trades count on their desk and on the floor overall, and a member shows what its book is worth. A
#  switched-off trader says what it waits for: "built" when it has code and rules (config/floor/mandates.json), else "not
#  built". A trade that carries `facts` (the numbers a rule-based trader acted on) shows them in its decision record.
# ============================================================
import json
import math
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROSTER_FILE = ROOT / "config" / "floor" / "roster.json"
MANDATES_FILE = ROOT / "config" / "floor" / "mandates.json"
DEFAULT_DESK = "VAL"
BUILD = "z366"

# Where each signal's read comes from (the loaders' own comments in bot_runner.py). 'runner' = computed in the runner
# from the books' rows and price histories.
SOURCES = {
    "fundamentals": "runner - the books' rows and SEC facts (valuation, growth, margins)",
    "researchGrade": "runner - the research grade on the books' rows",
    "health": "runner - the financial health score",
    "trend": "runner - price history (moving averages)",
    "momentum": "runner - price history (returns over weeks to months)",
    "meanReversion": "runner - price history (stretch from the average)",
    "crossAsset": "runner - cross-asset market read (rates, dollar, commodities, credit)",
    "peerGrade": "runner - the name against its peers",
    "regimeGrade": "runner - the regime / quad call (used only when dialed in, §1b)",
    "optionsIV": "TRAPP2-OPTIONS - the name's implied volatility",
    "optionsMarket": "TRAPP2-OPTIONS - market-wide options positioning",
    "fed": "runner - the Fed read",
    "pattern": "TRAPP2-ANALYTICS - the chart-patterns engine",
    "credit": "TRAPP2-CREDIT data/ratings.json - rating level and trend (z194)",
    "warning": "TRAPP2-ANALYTICS early warning - market risk and the sector's exposure (z196)",
    "quantEvent": "TRAPP2-ANALYTICS data/signals/active.json - the signal library's supported events (z217)",
    "management": "TRAPP2-ANALYTICS data/sec/management - the management score from the filings (z228)",
    "catalyst": "runner - dated catalysts (earnings and events) on the name",
}


def load_roster(path=None):
    """The roster's members ([] when the file is missing - the floor shows VAL alone)."""
    try:
        d = json.loads(Path(path or ROSTER_FILE).read_text())
        return [m for m in d.get("members") or [] if isinstance(m, dict) and m.get("id")]
    except (OSError, ValueError):
        return []


def with_rules(path=None):
    """The traders whose rules are in config/floor/mandates.json - the ones that have code (z366: all ten)."""
    try:
        return set((json.loads(Path(path or MANDATES_FILE).read_text()).get("traders") or {}))
    except (OSError, ValueError, AttributeError):
        return set()


def desk_of(t):
    """A trade's desk: the one it recorded, else VAL (every trade before z291 is the original bot's)."""
    d = (t or {}).get("desk")
    return str(d).upper() if d else DEFAULT_DESK


def desk_scores(trades, pl_fn, notional_fn=None):
    """{desk: {trades, open, closed, won, lost, winRate, realizedPnl, openAtCost}} over a journal's trades (void ones
    left out) + the floor: every desk added up. pl_fn(trade) -> realized P/L of a closed trade; notional_fn(trade) ->
    an open trade's cost (None: not counted)."""
    desks = {}

    def blank():
        return {"trades": 0, "open": 0, "closed": 0, "won": 0, "lost": 0, "realizedPnl": 0.0, "openAtCost": 0.0}
    for t in trades or []:
        if not isinstance(t, dict) or t.get("status") == "void":
            continue
        e = desks.setdefault(desk_of(t), blank())
        e["trades"] += 1
        if t.get("status") == "closed":
            pl = float(pl_fn(t) or 0)
            e["closed"] += 1
            e["won"] += 1 if pl > 0 else 0
            e["lost"] += 1 if pl < 0 else 0
            e["realizedPnl"] += pl
        elif t.get("status") == "open":
            e["open"] += 1
            if notional_fn:
                try:
                    e["openAtCost"] += float(notional_fn(t) or 0)
                except (TypeError, ValueError):
                    pass
    floor = blank()
    for e in desks.values():
        for k in floor:
            floor[k] += e[k]
    for e in list(desks.values()) + [floor]:
        dec = e["won"] + e["lost"]
        e["winRate"] = round(e["won"] / dec, 3) if dec else None
        e["realizedPnl"] = round(e["realizedPnl"], 2)
        e["openAtCost"] = round(e["openAtCost"], 2)
    return {"desks": dict(sorted(desks.items())), "floor": floor}


def signal_registry(base_weights, learned=None, signal_scores=None, company=(), long_term=(), swing=(), roster=None):
    """Every signal the bot blends: [{signal, source, base, learned, scope, horizon, lean (trades it leaned the trade's
    way and their win rate), traders (who the 12-18 proposal says leans on it)}] - sorted by base weight."""
    learned = learned or {}
    sc = {r.get("signal"): r for r in (signal_scores or []) if isinstance(r, dict)}
    who = {}
    for m in roster or []:
        lo = m.get("leansOn")
        if isinstance(lo, list):
            for s_ in lo:
                who.setdefault(s_, []).append(m["id"])
    names = list(base_weights) + [k for k in (company or ()) if k not in base_weights]
    out = []
    for k in names:
        r = sc.get(k) or {}
        out.append({"signal": k, "source": SOURCES.get(k, "runner"),
                    "base": base_weights.get(k), "learned": round(float(learned[k]), 3) if isinstance(learned.get(k), (int, float)) else None,
                    "scope": "company" if k in company else "market / price",
                    "horizon": "long-term" if k in long_term else "swing" if k in swing else "either",
                    "lean": {"n": r.get("leanN"), "winRate": r.get("winRateWhenLeaning")} if r else None,
                    "traders": who.get(k, [])})
    return sorted(out, key=lambda x: -(x["base"] or 0))


def load_books(folder):
    """z360: {trader: his book} from data/floor/books (an unreadable file is left out). Read here and not through the traders'
    own modules: a fault in one of those must not cost VAL her floor file."""
    out = {}
    for p in sorted(Path(folder).glob("*.json")):
        try:
            d = json.loads(p.read_text())
            if isinstance(d, dict) and isinstance(d.get("trades"), list) and d.get("trader") == p.stem:
                out[p.stem] = d
        except (OSError, ValueError):
            pass
    return out


def book_line(b):
    """What a trader's own book is worth, for floor.json."""
    r = b.get("risk") or {}
    return {"start": b.get("startingMoney"), "value": b.get("value"), "cash": b.get("cash"), "returnPct": b.get("returnPct"), "open": (b.get("counts") or {}).get("open"),
            "drawdownPct": r.get("drawdownPct"), "opensNothing": r.get("opensNothing"), "openedAt": b.get("openedAt"), "asOf": b.get("asOf"),
            "reviews": len(b.get("reviews") or []), "file": f"data/floor/books/{b.get('trader')}.json"}


def status_of(m, built, book=None):
    """A member's state in words. The switch is `trading` in roster.json, and it is Collin's."""
    has_code = m["id"] == DEFAULT_DESK or m["id"] in built
    if m.get("trading"):
        return "trading" if has_code else "switched on, but has no trading code yet"
    if (book or {}).get("counts", {}).get("open"):
        return "switched off - opens nothing, what it holds keeps its exits"
    return "switched off - built, waits for Collin" if has_code else "switched off - rules set, not built"


def floor_doc(state, pl_fn, notional_fn, registry, roster=None, limits=None, now_iso=None, books=None):
    """data/floor/floor.json: the roster with each member's book (VAL: the journal; z360: another trader's own book once it
    has one), the floor overall, the signal registry, the risk limits' owner and count."""
    roster = roster if roster is not None else load_roster()
    books, built = books or {}, with_rules()
    sc = desk_scores((state.get("trades") or []) + [t for b in books.values() for t in b.get("trades") or []], pl_fn, notional_fn)
    members = []
    for m in roster or [{"id": DEFAULT_DESK, "trading": True}]:
        b, own = sc["desks"].get(m["id"]), books.get(m["id"])
        members.append(dict({k: m.get(k) for k in ("id", "role", "desk", "mandate", "trading", "book", "leansOn", "owns") if m.get(k) is not None},
                            score=b, status=status_of(m, built, own), **({"money": book_line(own)} if own else {})))
    known = {m["id"] for m in roster or []}
    stray = sorted(d for d in sc["desks"] if d not in known and roster)
    return {"asOf": now_iso or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "build": BUILD,
            "note": ("The Virtual Trading Floor (§1o), paper only. Each trader keeps its own book; the floor is all of them added up. "
                     "VAL is the original bot: her book is the runner's journal. The others trade only when Collin switches them on, "
                     "after her pass and in books of their own (data/floor/books). Nothing here changes how VAL trades."),
            "members": members, "floor": sc["floor"], "deskOrphans": stray, "bankroll": state.get("bankroll"),
            "signals": registry, "limits": limits}


def write(doc, path):
    """Write when anything but asOf changed. -> True when written."""
    p = Path(path)
    try:
        old = json.loads(p.read_text())
        if {k: v for k, v in old.items() if k != "asOf"} == {k: v for k, v in json.loads(json.dumps(doc)).items() if k != "asOf"}:
            return False
    except (OSError, ValueError):
        pass
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, indent=1, ensure_ascii=False))
    return True


# ---------------------------------------------------------------------------------------------------------- z295
DECISIONS_VER = 1
FACT, SOURCED, MODEL, OPINION = "fact", "sourced", "model estimate", "opinion"
LABELS = {FACT: "a price, a date or a filed number", SOURCED: "read from an outside source as published (SEC filings, the "
          "earnings calendar, a rating)", MODEL: "the system's own estimate (a signal, a score, a regime read)",
          OPINION: "the desk's call - its thesis"}
AT_ENTRY_S = 2 * 3600            # a record first written within two hours of the entry is the entry's own
EXIT_NOTE = ("the runner's exit rules (§1d, locked) review every open trade each pass; asStood = the stop and target as they "
             "stood when the record was first written (a review may have moved the stop since the entry)")
REVIEW_BASIS = ("daily closes: SPY and the sector's ETF from the last close before the entry day to the exit day's close; the "
                "stock from the trade's own entry to its exit price (intraday), in the trade's direction - or its booked return "
                "where an older exit kept no price (stockFrom)")


def _f(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _sign(t):
    """+1 for a long trade, -1 for a short one (a signal 'leans its way' when its value has the trade's sign)."""
    return -1 if str((t or {}).get("direction") or "").lower() == "short" else 1


def _when(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _day(s):
    try:
        return date.fromisoformat(str(s or "")[:10])
    except ValueError:
        return None


def _n(x, nd=2):
    v = _f(x)
    return None if v is None else (f"{v:,.{nd}f}".rstrip("0").rstrip(".") if nd else f"{v:,.0f}")


def context_at_entry(t):
    """What the desk had beside its signals when it opened the trade - [{what, value, kind, asOf}], each labelled."""
    out = []

    def add(what, value, kind, as_of=None):
        if value:
            out.append({"what": what, "value": value, "kind": kind, **({"asOf": as_of} if as_of else {})})
    e = _f(t.get("entryPrice"))
    if e is not None:
        add("price", f"{_n(e, 4)} {t.get('currency') or ''}".strip(), FACT, t.get("entryQuoteAt"))
    v = t.get("valuation") if isinstance(t.get("valuation"), dict) else {}
    vv = [f"{lab} {_n(v.get(k), 1)} vs {_n(v.get(k + 'Median'), 1)}" for k, lab in (("pe", "P/E"), ("ps", "P/S"), ("pb", "P/B"))
          if _f(v.get(k)) is not None and _f(v.get(k + "Median")) is not None]
    add("valuation (vs the sector's median)", " · ".join(vv), FACT)
    c = t.get("creditAtEntry") if isinstance(t.get("creditAtEntry"), dict) else {}
    if c.get("r"):
        add("credit", f"{c['r']}" + (f" {c['o']}" if c.get("o") else "") + (f" ({c['src']})" if c.get("src") else ""),
            MODEL if c.get("src") == "model" else SOURCED, c.get("asOf"))
    m = t.get("mgmtAtEntry") if isinstance(t.get("mgmtAtEntry"), dict) else {}
    if m.get("score") is not None:
        add("management (SEC filings)", f"{m['score']} ({m.get('label') or '-'})" + (f", {m['evidence']} filings" if m.get("evidence") else ""),
            MODEL, m.get("asOf"))
    w = t.get("webAtEntry") if isinstance(t.get("webAtEntry"), dict) else {}
    ww = [f"{lab} {w[k]}" for k, lab in (("links", "money links"), ("chains", "supply chains"), ("loops", "loops")) if w.get(k)]
    if w.get("etfPct") is not None:
        ww.append(f"the books' ETFs hold {_n(w['etfPct'], 2)} %")
    add("Business Web (SEC filings)", " · ".join(ww) or ("nothing on file" if w.get("asOf") else ""), SOURCED, w.get("asOf"))
    k = t.get("warningAtEntry") if isinstance(t.get("warningAtEntry"), dict) else {}
    if k.get("risk") is not None:
        add("early warning", f"risk {_n(k['risk'], 1)} ({k.get('level') or '-'})" + (f" · {k['regime']}" if k.get("regime") else ""), MODEL)
    r = t.get("regimeContext") if isinstance(t.get("regimeContext"), dict) else {}
    if r.get("regime"):
        add("regime", f"{r['regime']}" + (f" · quad {r['quad']}" if r.get("quad") is not None else "") + (f" · bot {r['botMode']}" if r.get("botMode") else ""), MODEL)
    tr = t.get("trendsAtEntry") if isinstance(t.get("trendsAtEntry"), dict) else {}
    if tr.get("label") or tr.get("state"):
        add("today's tape", str(tr.get("label") or tr.get("state")), MODEL)
    ca = t.get("catalyst") if isinstance(t.get("catalyst"), dict) else {}
    if ca.get("date"):
        add("next catalyst", f"{ca.get('type') or 'event'} {ca['date']}" + (f" ({ca['days']} days)" if ca.get("days") is not None else ""), SOURCED)
    fi = t.get("filings") if isinstance(t.get("filings"), dict) else {}
    fx = []
    if fi.get("red30"):
        fx.append(f"red flags (30 d): {', '.join(map(str, fi['red30']))[:120]}")
    if fi.get("insiderBuyers90") is not None or fi.get("insiderSellers90") is not None:
        fx.append(f"insiders 90 d: {fi.get('insiderBuyers90') or 0} buying, {fi.get('insiderSellers90') or 0} selling")
    add("SEC filings", " · ".join(fx), SOURCED)
    lq = t.get("liquidity") if isinstance(t.get("liquidity"), dict) else {}
    if _f(lq.get("dv20")):
        add("liquidity", f"${_n(lq['dv20'] / 1e6, 1)}M a day (20 d)", FACT)
    for x in t.get("facts") if isinstance(t.get("facts"), list) else []:      # z360: what a rule-based trader acted on
        if isinstance(x, dict) and x.get("what"):
            add(x["what"], x.get("value"), x.get("kind") if x.get("kind") in LABELS else MODEL, x.get("asOf"))
    return out


def decision_record(t, now_iso=None):
    """z295: one trade's decision, from its own entry fields. -> dict (kept as first written)."""
    sg = _sign(t)
    ev = []
    for k, v in (t.get("components") or {}).items():
        v = _f(v)
        if v:
            ev.append({"signal": k, "value": round(v, 3), "leaned": "its way" if v * sg > 0 else "against", "kind": MODEL})
    ev.sort(key=lambda e: (-abs(e["value"]), e["signal"]))
    at, now = _when(t.get("entryAt")), _when(now_iso)
    at_entry = bool(at and now and 0 <= (now - at).total_seconds() <= AT_ENTRY_S)
    rk = t.get("risk") if isinstance(t.get("risk"), dict) else {}
    knew = {k: v for k, v in (("decided", t.get("entryAt")), ("quote", t.get("entryQuoteAt")), ("session", t.get("entrySession")),
                              ("credit", (t.get("creditAtEntry") or {}).get("asOf") if isinstance(t.get("creditAtEntry"), dict) else None),
                              ("management", (t.get("mgmtAtEntry") or {}).get("asOf") if isinstance(t.get("mgmtAtEntry"), dict) else None),
                              ("web", (t.get("webAtEntry") or {}).get("asOf") if isinstance(t.get("webAtEntry"), dict) else None)) if v}
    rat = t.get("rationale") if isinstance(t.get("rationale"), list) else []
    return {
        "id": t.get("id"), "ticker": t.get("ticker"), "name": t.get("name"), "desk": desk_of(t),
        "at": t.get("entryAt") or t.get("entryDate"), "recordedAt": now_iso, "atEntry": at_entry,
        "direction": t.get("direction"), "instrument": t.get("instrument"), "style": t.get("style"), "mode": t.get("mode"),
        "thesis": {"text": rat[0] if rat else None, "more": rat[1:3], "trigger": t.get("primaryTrigger"), "reason": t.get("entryReason"),
                   "horizon": t.get("horizonReason"), "kind": OPINION},
        "evidence": ev,
        "context": context_at_entry(t),
        "conviction": {"score": _f(t.get("conviction")), "confidence": _f(t.get("confidence")), "longTermLean": _f(t.get("longTermLean")),
                       "note": "confidence in the call - not a probability of winning"},
        "sizing": {"notional": _f(t.get("notional")), "allocationPct": _f(t.get("allocationPct")), "riskPct": _f(rk.get("riskPct")),
                   "sizedBy": rk.get("sizedBy"), "stopDistPct": _f(rk.get("effStopPct")), "leverage": _f(t.get("leverage")),
                   "fees": _f(t.get("fees"))},
        "exit": {"entryPrice": _f(t.get("entryPrice")), "stop": _f(t.get("stopPrice")), "target": _f(t.get("targetPrice")),
                 "minHoldDays": t.get("minHoldDays"), "plannedDays": t.get("horizonDaysPlanned"), "plannedExitBy": t.get("plannedExitBy"),
                 "horizon": t.get("horizonClass"), "asStood": not at_entry},   # True: stop / target as when first written
        "knew": knew,
        "status": t.get("status"),
        "review": None,
    }


def _close_before(dated, day):
    """The last close strictly before day ([(YYYY-MM-DD, close)] oldest first)."""
    best = None
    for d, c in dated or []:
        if str(d)[:10] < day:
            best = c
        else:
            break
    return best


def _close_on(dated, day):
    """The last close on or before day."""
    best = None
    for d, c in dated or []:
        if str(d)[:10] <= day:
            best = c
        else:
            break
    return best


def move_pct(dated, d0, d1):
    """% move from the last close before d0 to the close on (or last before) d1; None without both."""
    a, b = _f(_close_before(dated, d0)), _f(_close_on(dated, d1))
    return round((b / a - 1) * 100, 2) if a and b else None


def post_trade_review(t, closes, sector_etf=None, pl=None):
    """z295: a closed trade against the market over the same days. closes(ticker) -> [(date, close)] oldest first (or
    None); pl = the trade's realized P/L as the ledger counts it (exit + trims - the floor's won / lost), else its own.
    -> dict, or None when the trade isn't closed or SPY has no closes for those days (asked again next pass)."""
    if (t or {}).get("status") != "closed":
        return None
    d0, d1 = str(t.get("entryDate") or "")[:10], str(t.get("exitDate") or "")[:10]
    if not (_day(d0) and _day(d1)):
        return None
    spy = move_pct(closes("SPY") or [], d0, d1)
    if spy is None:
        return None
    sg = _sign(t)
    e, x = _f(t.get("entryPrice")), _f(t.get("exitPrice"))
    stock = round((x / e - 1) * 100 * sg, 2) if e and x else None          # the stock's move, in the trade's direction
    stock_from = "prices" if stock is not None else None
    if stock is None and t.get("instrument") == "shares" and _f(t.get("returnPct")):
        stock, stock_from = round(_f(t.get("returnPct")), 2), "booked return"   # an older exit with no price kept (rebalance-cash)
    sec = move_pct(closes(sector_etf) or [], d0, d1) if sector_etf and sector_etf != t.get("ticker") else None
    vs = round(stock - sg * spy, 2) if stock is not None else None
    vs_sec = round(stock - sg * sec, 2) if stock is not None and sec is not None else None
    if _f(pl) is not None:
        won = _f(pl) > 0                                   # the ledger's P/L - the floor's won / lost count
    else:
        pl = _f(t.get("realizedPL")) if _f(t.get("realizedPL")) is not None else _f(t.get("pnl"))
        won = bool(t.get("won")) if isinstance(t.get("won"), bool) else (pl or 0) > 0
    if vs is None:
        read = "no stock move on file - the market's move only"
    elif won:
        read = "won and beat the market" if vs > 0 else "won, but the market did as well or better - its move more than the pick"
    else:
        read = "lost, but less than the market moved against it - the market's move" if vs >= 0 else "lost and trailed the market"
    le = t.get("lesson") if isinstance(t.get("lesson"), dict) else {}
    nu = le.get("nudges") if isinstance(le.get("nudges"), dict) else {}
    return {"at": t.get("exitAt") or d1, "exitReason": t.get("exitReason"), "holdDays": (_day(d1) - _day(d0)).days,
            "pl": round(_f(pl), 2) if _f(pl) is not None else None, "tradePct": _f(t.get("returnPct")), "stockPct": stock, "stockFrom": stock_from, "marketPct": spy,
            "sectorEtf": sector_etf if sec is not None else None,
            "sectorPct": sec, "vsMarketPts": vs, "vsSectorPts": vs_sec, "won": won, "read": read,
            "lesson": {"verdict": le.get("verdict"), "validated": sorted(k for k, v in nu.items() if (_f(v) or 0) > 0),
                       "misled": sorted(k for k, v in nu.items() if (_f(v) or 0) < 0)} if le else None,
            "kind": FACT}


def decisions_doc(state, prev=None, closes=None, now_iso=None, sector_etf=None, pl_fn=None):
    """z295: data/floor/decisions.json - the previous file's records kept as they are (none dropped, no entry part
    rewritten), a record added for each trade first seen, each record's status kept current, a void trade's reason
    added once and a closed trade's review added once. closes(ticker) -> dated closes; sector_etf(trade) -> its ETF;
    pl_fn(trade) -> its realized P/L as the ledger counts it (the floor's won / lost). -> (doc, {"new": n, "reviewed": m})"""
    recs = dict((prev or {}).get("records") or {}) if isinstance((prev or {}).get("records"), dict) else {}
    n_new = n_rev = 0
    for t in state.get("trades") or []:
        tid = t.get("id") if isinstance(t, dict) else None
        if not tid:
            continue
        r = recs.get(tid)
        if not isinstance(r, dict):
            r = decision_record(t, now_iso)
            n_new += 1
        else:
            r = dict(r)
        r["status"] = t.get("status")
        if t.get("status") == "void" and not r.get("void"):
            r["void"] = str(t.get("exitReason") or "void")[:400]
        if t.get("status") == "closed" and not r.get("review") and closes is not None:
            try:
                rv = post_trade_review(t, closes, sector_etf(t) if sector_etf else None, pl_fn(t) if pl_fn else None)
            except Exception:                              # noqa: BLE001 - a history read never stops the log
                rv = None
            if rv:
                r["review"] = rv
                n_rev += 1
        recs[tid] = r
    vals = list(recs.values())
    desks = {}
    for r in vals:
        d = desks.setdefault(r.get("desk") or DEFAULT_DESK, {"records": 0, "open": 0, "closed": 0, "reviewed": 0, "beatMarket": 0})
        d["records"] += 1
        d["open"] += r.get("status") == "open"
        d["closed"] += r.get("status") == "closed"
        rv = r.get("review") or {}
        d["reviewed"] += bool(rv)
        d["beatMarket"] += bool(rv) and (rv.get("vsMarketPts") or 0) > 0
    doc = {"asOf": now_iso or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "build": "z295", "version": DECISIONS_VER,
           "note": ("The decision log (§1o chip 4): one record per trade, kept as first written - the thesis, the evidence, the "
                    "context it had, conviction, sizing, the exit plan and what it knew when; at close, the review against the "
                    "market over the same days. One trade can't separate skill from luck; a desk's run of reviews can. Nothing "
                    "here changes how the bot trades."),
           "labels": LABELS, "exitNote": EXIT_NOTE, "reviewBasis": REVIEW_BASIS, "desks": dict(sorted(desks.items())),
           "counts": {"records": len(vals), "atEntry": sum(1 for r in vals if r.get("atEntry")),
                      "withReview": sum(1 for r in vals if r.get("review"))},
           "records": recs}
    return doc, {"new": n_new, "reviewed": n_rev}

