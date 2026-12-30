# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/floor_traders.py
#  z360 - THE FLOOR'S OTHER TRADERS (build order #10, chip 147 (b) / 172 (b)): the code that runs a second trader's book.
#  VAL is the runner itself and is not in here. After her pass, on the prices she just traded on, each trader that is
#  switched on runs in a book of its own (floor_book.py):
#      VINCE    trader_vince.py    US regional banks and tech, new leadership
#      VIRGIL   trader_virgil.py   whole markets through funds, short only when banks and the Fed are both weak
#  THE SWITCH is `trading` in config/floor/roster.json, and it is Collin's. Off and never on: nothing here is loaded, read or
#  written. Switched off again with positions open: he opens nothing, and his exits keep running until he is flat.
#  THE RULES are data (config/floor/mandates.json). A trader whose rules are missing or hold a value outside its range
#  (SPEC below) opens nothing - a wrong limit is worse than a day without him - and what he holds keeps its exits on the
#  last good rules, which are kept in his book.
#  A pass that fails is not kept: the book on disk stays as it was, except for what was sold before the fault (a stop must
#  not wait for a file). A trader's lines reach the minutes with the save that makes them true. Each has its own share of
#  the time. VAL's journal is on disk before any of this starts.
#  The next trader is a file like trader_vince.py with run(book, m, R, on, kind), a line in TRADERS and one in SPEC.
#
#  LOOK WITHOUT TRADING:   python pipeline/floor_traders.py --preview [VINCE] [VIRGIL]
#  what each would do now with a new $100,000 book, on or off. Prints; writes nothing.
# ============================================================
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import floor as fl  # noqa: E402
import trader_vince  # noqa: E402
import trader_virgil  # noqa: E402
from floor_book import Book, num  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MANDATES = ROOT / "config" / "floor" / "mandates.json"
TRADERS = {"VINCE": trader_vince, "VIRGIL": trader_virgil}
BUDGET_S = 480                    # all of them together, a pass: VAL's next pass is half an hour away
CLOSE_SETTLES_MIN = 25            # the books' closing prices are in by then (their own close passes run at 1600 and 1602 ET)

# What each rule must be: a (low, high) range for a number, str, list or dict
SHARED = {"startingMoney": (1000, 1e7), "minSessionsOfHistory": (1, 260), "maxPctOfDayVolume": (0.01, 5)}
SPEC = {
    "VINCE": {"books": list, "country": str, "bankIndustry": str, "techSector": str, "minMarketCap": (1e8, 1e12), "minDollarVolume": (1e5, 1e9),
              "bankMinReturnPct": (0, 60), "bankMaxPriceToBook": (0.1, 10), "techMinSalesGrowthPct": (-50, 200), "techMinMarginPct": (-50, 80),
              "techMinCashYieldPct": (-10, 50), "bossMonths": (1, 36), "insiderDays": (5, 365), "insiderBuyers": (1, 20), "waitSessions": (0, 60),
              "sizeWithReasonPct": (0.1, 10), "sizeNumbersPct": (0.1, 10), "maxPositions": (1, 60), "maxGroupPct": (5, 100), "maxLossPerTradePct": (0.05, 2),
              "dayHaltPct": (0.5, 10), "pauseDrawdownPct": (2, 50), "stopPct": (2, 50), "minManagementScore": (0, 100), "bookFallsQuarters": (2, 2),
              "techExitGrowthPct": (-50, 100), "maxMonths": (1, 60), "newPerSession": (1, 20), "rebuySessions": (0, 260), "maxFigureAgeDays": (60, 500),
              "minInsiderBuy": (0, 1e7)},
    "VIRGIL": {"coreFund": str, "marketFunds": list, "sectorFunds": list, "countryFunds": dict, "inverseFund": str, "trendSessions": (20, 400),
               "longAbovePct": (0, 100), "longBelowPct": (0, 100), "coreSharePct": (0, 100), "maxFunds": (1, 15), "leadSessions": (20, 260),
               "maxCountryPct": (0, 100), "fallPct": (1, 10), "fallWaitSessions": (1, 60), "shortPct": (0, 50), "spreadMaxCostPct": (0, 5),
               "coverOffLowPct": (1, 30), "coverMonths": (0.25, 12), "dayHaltPct": (0.5, 10), "pauseDrawdownPct": (2, 60), "driftPoints": (0.1, 20),
               "signalMaxAgeDays": (1, 15), "spreadMinDays": (8, 400), "spreadMaxDays": (30, 900)},
}
LIMITS = ("dayHaltPct", "pauseDrawdownPct", "maxLossPerTradePct", "maxPositions", "maxGroupPct", "maxCountryPct", "highFrom")


def _wrong(value, want):
    if isinstance(want, tuple):
        x = None if isinstance(value, bool) else num(value) if isinstance(value, (int, float)) else None
        return None if x is not None and want[0] <= x <= want[1] else f"{value!r} is not a number from {want[0]:g} to {want[1]:g}"
    return None if isinstance(value, want) and value else f"{value!r} is not a {want.__name__} with something in it"


def load_mandates(path=None):
    """-> ({trader: {rule: value}} for the traders whose rules are whole, {trader: [what is wrong]})."""
    try:
        doc = json.loads(Path(path or MANDATES).read_text())
        flat = lambda d: {k: (v.get("value") if isinstance(v, dict) and "value" in v else v) for k, v in (d or {}).items()}
        shared, traders = flat(doc["shared"]), {k: flat(v) for k, v in doc["traders"].items()}
    except (OSError, ValueError, KeyError, AttributeError) as e:
        return {}, {t: [f"the rules file can't be read ({type(e).__name__})"] for t in SPEC}
    good, bad = {}, {}
    for t, spec in SPEC.items():
        have = dict(shared, **(traders.get(t) or {}))
        wrong = [f"{k}: {w}" for k, want in dict(SHARED, **spec).items() for w in [_wrong(have.get(k), want)] if w]
        if t not in traders:
            wrong = ["no rules in the file"]
        if wrong:
            bad[t] = wrong
        else:
            good[t] = have
    return good, bad


def last_rules(path, trader):
    """The rules he last traded on, from his own book - used for his exits when the rules file can't be."""
    try:
        r = json.loads(Path(path).read_text()).get("rules")
    except (OSError, ValueError, AttributeError):
        return None
    return r if isinstance(r, dict) and not any(_wrong(r.get(k), want) for k, want in dict(SHARED, **SPEC[trader]).items()) else None


def switched_on(roster=None):
    """The ids whose switch is on, VAL aside."""
    return [m["id"] for m in (fl.load_roster() if roster is None else roster) if m.get("trading") is True and m["id"] != fl.DEFAULT_DESK]


def _within(fetch, until):
    def go(*a, **k):
        if time.monotonic() > until:
            raise TimeoutError("his time for this pass is used up")
        return fetch(*a, **k)
    return go


def run(m, kind="session", folder=None, roster=None, mandates=None, dry=False):
    """Every trader that is on, or off and still holding something. -> the ids whose book was written (or would be, dry)."""
    folder = Path(folder)
    on = switched_on(roster)
    rules, wrong = load_mandates(mandates)
    done = []
    todo = [t for t in TRADERS if t in on or (folder / f"{t}.json").exists()]
    readers = {k: getattr(m, k) for k in ("fetch_json", "history", "chain", "price_missing", "direct")}
    for t in on:
        if t not in TRADERS:
            m.log(f"::warning::{t} is switched on and has no trading code yet - nothing is traded for {t}")
    for t in todo:
        trader, path, book = TRADERS[t], folder / f"{t}.json", None
        until = time.monotonic() + BUDGET_S / len(todo)
        for k, f in readers.items():
            setattr(m, k, _within(f, until))
        try:
            bad = "; ".join(wrong.get(t) or [])[:400]
            R = rules.get(t) or last_rules(path, t)
            if R is None:
                raise ValueError(f"his rules are not whole: {bad}")
            live = t in on and t in rules
            book = Book.load(path, t, m, R["startingMoney"], {k: R.get(k) for k in LIMITS if R.get(k) is not None})
            book.path = None if dry else path
            if not live and not book.open():
                if bad and t in on:
                    raise ValueError(f"his rules are not whole: {bad}")
                continue                                             # switched off and flat: his book is left as it is
            if bad:
                m.log(f"::warning::{t}: the rules file can't be used ({bad}) - exits only, on the last good rules")
                book.say("limit", f"his rules can't be used ({bad}): he opens nothing, and what he holds keeps its exits on the last good ones")
            if kind == "close":                                      # the closing marks: until one pass has read them
                if book.doc.get("closedOn") == m.date or book.fresh_book:
                    continue
                if (m.sess.get("minute") or 0) >= (m.sess.get("closeMin") or 1440) + CLOSE_SETTLES_MIN:
                    book.doc["closedOn"] = m.date
            if t in on and book.fresh_book:
                book.say("note", f"switched on: a new paper book with ${R['startingMoney']:,.0f}")
            book.doc["rules"] = R
            trader.run(book, m, R, on=live, kind=kind)
            if not dry:
                book.save(path)
            book.tell()
            done.append(t)
            d = book.doc
            m.log(f"{t}: ${d['value']:,.0f} ({d['returnPct']:+.2f} %) · {d['counts']['open']} open, cash ${d['cash']:,.0f} · +{len(book.opened)} opened, "
                  f"{len(book.closed)} closed{' · switched off: exits only' if t not in on else ' · exits only' if not live else ''}{' · dry run, not written' if dry else ''}")
        except Exception as e:                                       # noqa: BLE001 - one trader's fault stays his own
            what = "what he sold before it is in his book, the rest of this pass is not" if book is not None and book.kept else "his book stays as it was"
            m.log(f"::warning::{t}: this pass was not kept ({type(e).__name__}: {e}) - {what}")
            m.log(f"{t} · note: something failed in this pass ({type(e).__name__}): {what}. He tries again at the next one")
            if book is not None and book.kept:
                done.append(t)
    for k, f in readers.items():
        setattr(m, k, f)
    if done and not dry and m.actions is not None:
        m.actions.save()
    return done


def preview(ids):
    """What each would do now with a new book. Nothing is written."""
    import tempfile
    import bot_runner as br
    now = br.NOW_UTC or br.datetime.now(br.timezone.utc)
    sess = br.mh.session_now(now)
    universe = br.load_universe()
    for load in (br.load_filings_and_short, br.load_management, br.load_catalysts):
        load()
    fresh = br.fresh_universe(universe, now)
    print(f"\n{sess['text']} · {len(fresh)} of {len(universe)} quotes are under 30 minutes old\n")
    m = br.trader_market(universe, fresh if sess["open"] else universe, sess, now)
    m.entries_open, m.actions, m.price_missing, m.direct = True, None, lambda doc: None, lambda t: None
    said, m.log = [], lambda *a: said.append(" ".join(str(x) for x in a))
    with tempfile.TemporaryDirectory() as d:
        run(m, "session", d, roster=[{"id": i, "trading": True} for i in ids], dry=True)
    print("\n".join(said))


if __name__ == "__main__":
    if "--preview" in sys.argv:
        preview([a.upper() for a in sys.argv[1:] if not a.startswith("-")] or list(TRADERS))
    else:
        print(__doc__ or "python pipeline/floor_traders.py --preview [VINCE] [VIRGIL]")
