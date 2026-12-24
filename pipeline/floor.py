# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/floor.py
#  z291 - THE VIRTUAL TRADING FLOOR, FIRST CHIPS (build order #10; §1o, the blueprint in TRAPP2-FIRM). Nothing here
#  changes how today's bot trades. Owner: "chip by chip … get it ready for this roll out" (12-18 1542 ET); "they should
#  all have their own book … the 10th … the floor overall, how it's performed" (12-22 1048 ET).
#    * the roster (config/floor/roster.json): the nine; VAL is the original bot - the runner's journal is her book; the
#      other eight trade nothing until Collin sets their mandates (TRAPP2-FIRM ROSTER.md - every cell TBD)
#    * desk_of(trade): every trade's desk ('VAL' when none was recorded - all of today's trades are hers)
#    * desk_scores(): each desk's book (trades, open, closed, won / lost, win rate, realized P/L, open at cost) and the
#      10th - the floor overall - the desks added up: not a trader, not a shared pot
#    * signal_registry(): every signal the bot blends - its source, base and learned weight, company or market,
#      long-term or swing, how often it leaned the trade's way and won, and which trader the 12-18 proposal says leans
#      on it (the mandate table's raw material)
#    * floor_doc() -> data/floor/floor.json (written with the journal; the Bets tab's Trading Floor card reads it)
# ============================================================
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROSTER_FILE = ROOT / "config" / "floor" / "roster.json"
DEFAULT_DESK = "VAL"
BUILD = "z291"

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


def floor_doc(state, pl_fn, notional_fn, registry, roster=None, limits=None, now_iso=None):
    """data/floor/floor.json: the roster with each member's book (VAL: the journal; the eight: not trading - mandate
    TBD), the floor overall, the signal registry, the risk limits' owner and count."""
    roster = roster if roster is not None else load_roster()
    sc = desk_scores(state.get("trades") or [], pl_fn, notional_fn)
    members = []
    for m in roster or [{"id": DEFAULT_DESK, "trading": True}]:
        b = sc["desks"].get(m["id"])
        members.append(dict({k: m.get(k) for k in ("id", "role", "desk", "mandate", "trading", "book", "leansOn", "owns") if m.get(k) is not None},
                            score=b, status=("trading" if m.get("trading") else "not trading - mandate not set (TRAPP2-FIRM ROSTER.md)")))
    known = {m["id"] for m in roster or []}
    stray = sorted(d for d in sc["desks"] if d not in known and roster)
    return {"asOf": now_iso or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "build": BUILD,
            "note": ("The Virtual Trading Floor (§1o). Each trader keeps its own book; the floor is all of them added up. Today only "
                     "VAL - the original bot - trades: her book is the runner's journal. The other eight wait on their mandates. "
                     "Nothing here changes how the bot trades."),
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
