# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/floor_traders.py
#  z360, z366 - THE FLOOR'S OTHER TRADERS (build order #10): the code that runs every book but VAL's. VAL is the runner itself
#  and is not in here. After her pass, on the prices she just traded on, each trader that is switched on runs in a book of its
#  own (floor_book.py):
#      VANCE    trader_vance.py    new public information: earnings, insiders, activist filings
#      VITO     trader_vito.py     fast movers, for days
#      VAN      trader_van.py      a mix of stock, bond, gold and T-bill funds
#      VEX      trader_vex.py      patterns that passed a test on data they hadn't seen
#      VIO      trader_vio.py      cheap companies where something releases the value
#      VON      trader_von.py      shorts on warning signs in a company's own filings
#      VIK      trader_vik.py      option spreads: what options price in against what the stock really does
#      VINCE    trader_vince.py    US regional banks and tech, new leadership
#      VIRGIL   trader_virgil.py   whole markets through funds, short only when banks and the Fed are both weak
#      VERA     trader_vera.py     the floor's limits, and hedges. Her limits are in force before the first of them trades, her
#                                  own book comes last (floor_risk.py)
#  EVERY BOOK IS OPEN TO EVERY TRADER (Collin 12-30 1414 ET), and each keeps to his field: "field" in the rules, held by one
#  check in the engine (floor_book.outside).
#  THE SWITCH is `trading` in config/floor/roster.json, and it is Collin's. Off and never on: nothing here is loaded, read or
#  written. Switched off again with positions open: nothing is opened, and the exits keep running until the book is flat.
#  THE RULES are data (config/floor/mandates.json). A trader whose rules are missing or hold a value outside its range
#  (SPEC below) opens nothing - a wrong limit is worse than a day without him - and what is held keeps its exits on the
#  last good rules, which are kept in the book.
#  A pass that fails is not kept: the book on disk stays as it was, except for what was sold before the fault (a stop must
#  not wait for a file). A trader's lines reach the minutes with the save that makes them true. One trader's module that can't
#  be loaded stops that trader only. VAL's journal is on disk before any of this starts.
#  data/floor/watch.json: the names whose option chain a trader holds or waits for; TRAPP2-OPTIONS reads it (z380).
#  The next trader is a file like trader_vance.py with run(book, m, R, on, kind), a line in TRADERS and one in SPEC.
#
#  LOOK WITHOUT TRADING:   python pipeline/floor_traders.py --preview [VANCE] [VITO] ...
#  what each would do now with a new $100,000 book, on or off. Prints; writes nothing.
# ============================================================
import importlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import floor as fl  # noqa: E402
from floor_book import BUY, CALL, CREDIT, DEBIT, PUT, SHORT, Book, num  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MANDATES = ROOT / "config" / "floor" / "mandates.json"
TRADERS = {t: f"trader_{t.lower()}" for t in ("VANCE", "VITO", "VAN", "VEX", "VIO", "VON", "VIK", "VINCE", "VIRGIL", "VERA")}      # in this order, a pass
RISK = "VERA"
BUDGET_S = 600                    # all of them together, a pass: VAL's next pass is half an hour away. What one leaves goes to the next
CLOSE_SETTLES_MIN = 25            # the books' closing prices are in by then (their own close passes run at 1600 and 1602 ET)
WATCH_MAX = 40                    # option chains TRAPP2-OPTIONS is asked to keep fresh, all traders together

# What each rule must be: a (low, high) range for a number, str, list, dict or bool; OPTIONAL ones may be null
_PCT = (0.05, 100)
SHARED = {"startingMoney": (1000, 1e7), "minSessionsOfHistory": (1, 260), "maxPctOfDayVolume": (0.01, 5), "field": dict}
_PICKER = {"maxPositions": (1, 60), "newPerSession": (1, 20), "rebuySessions": (0, 260)}
SPEC = {
    "VANCE": dict(_PICKER, maxPerSector=(1, 60), minDollarVolume=(1e5, 1e10), surprisePct=(0.5, 100), newsSessions=(1, 60), insiderBuyers=(1, 20), insiderDays=(5, 365), activistDays=(1, 180), sizePct=(0.1, 10),
                  sizeOneKindPct=(0.1, 10), maxLossPerTradePct=(0.05, 2), dayHaltPct=(0.5, 10), stopPct=(2, 50), maxSessions=(1, 120), minEstimate=(0, 1), minInsiderBuy=(0, 1e7),
                  minSessionsToReport=(1, 30)),
    "VITO": dict(_PICKER, maxPerSector=(1, 60), minDollarVolume=(1e5, 1e10), nearPct=(0.5, 30), monthMovePct=(1, 100), sizePct=(0.1, 20), maxLossPerTradePct=(0.05, 2), optionPct=(0.05, 2), optionsTotalPct=(0.1, 10),
                 maxGearedPct=(0, 50), dayHaltPct=(0.5, 10), pauseDrawdownPct=(2, 50), pauseHolds=bool, stopPct=(1, 50), trailFromPct=(1, 100), trailPct=(1, 50), maxSessions=(1, 60),
                 optionMinDays=(1, 120), pinnedPct=(0, 10), watchNames=(0, 30)),
    "VAN": dict(coreFund=str, sectorFunds=list, bondFunds=list, goldFunds=list, billFunds=list, stockPct=(0, 100), bondPct=(0, 100), goldPct=(0, 100), billPct=(0, 100), weakStockPct=(0, 100),
                maxFundPct=_PCT, maxMovePct=_PCT, driftPoints=(0.5, 50), minHoldMonths=(0, 24), pauseDrawdownPct=(2, 50), corePct=(0, 100), cashPct=(0, 20), signalMaxAgeDays=(1, 15)),
    "VEX": dict(_PICKER, windowSessions=(1, 63), sizePct=(0.1, 10), maxLossPerTradePct=(0.05, 2), maxLeanPct=(1, 100), patternTrades=(10, 1000), stopPct=(1, 50), dayHaltPct=(0.5, 10),
                minDollarVolume=(1e5, 1e10)),
    "VIO": dict(_PICKER, minMarketCap=(1e8, 1e12), cheapPct=(1, 90), minCashYieldPct=(0, 50), minManagementScore=(0, 100), buybackPct=(0.1, 30), insiderBuyers=(1, 20), insiderDays=(5, 365),
                bossMonths=(1, 36), sizePct=(0.1, 10), maxLossPerTradePct=(0.05, 3), stopPct=(2, 60), exitManagementScore=(0, 100), maxMonths=(1, 60), bookValueSectors=list, buybackEndsPct=(-10, 10),
                maxSectorPct=_PCT, minInsiderBuy=(0, 1e7), maxFigureAgeDays=(60, 500)),
    "VON": dict(_PICKER, maxPerSector=(1, 60), minMarketCap=(1e8, 1e12), minPrice=(1, 1000), minDollarVolume=(1e5, 1e10), minSigns=(1, 5), cashOfProfitPct=(1, 150), receivablesPoints=(1, 200), interestCover=(0.1, 20),
                sharesUpPct=(0.5, 100), sizePct=(0.1, 10), maxShortPct=(1, 100), maxLossPerTradePct=(0.05, 2), optionPct=(0.05, 2), stopPct=(2, 50), targetPct=(2, 90), maxMonths=(0.25, 24),
                dayHaltPct=(0.5, 10), filingDays=(5, 400), debtUpPct=(0, 100), minReceivablesOfSalesPct=(0, 100), noCashSignSectors=list, optionExitDays=(1, 60), maxFigureAgeDays=(60, 500),
                watchNames=(0, 30)),
    "VIK": dict(_PICKER, sellAtRatio=(1.01, 5), buyAtRatio=(0.1, 1), minDays=(8, 180), maxDays=(14, 400), riskPct=(0.05, 2), maxRiskPct=(0.1, 20), exitDays=(1, 30), maxRatio=(1.5, 20), reportDayOut=bool, minGainOfLoss=(0, 10),
                maxPerSector=(1, 60), watchNames=(0, 30)),
    "VINCE": dict(_PICKER, bankIndustry=str, techSector=str, minMarketCap=(1e8, 1e12), minDollarVolume=(1e5, 1e9), bankMinReturnPct=(0, 60), bankMaxPriceToBook=(0.1, 10),
                  techMinSalesGrowthPct=(-50, 200), techMinMarginPct=(-50, 80), techMinCashYieldPct=(-10, 50), bossMonths=(1, 36), insiderDays=(5, 365), insiderBuyers=(1, 20), waitSessions=(0, 60),
                  sizeWithReasonPct=(0.1, 10), sizeNumbersPct=(0.1, 10), maxGroupPct=(5, 100), maxLossPerTradePct=(0.05, 2), dayHaltPct=(0.5, 10), pauseDrawdownPct=(2, 50), stopPct=(2, 50),
                  minManagementScore=(0, 100), bookFallsQuarters=(2, 2), techExitGrowthPct=(-50, 100), maxMonths=(1, 60), maxFigureAgeDays=(60, 500), minInsiderBuy=(0, 1e7)),
    "VIRGIL": dict(coreFund=str, marketFunds=list, sectorFunds=list, countryFunds=dict, inverseFund=str, trendSessions=(20, 400), longAbovePct=(0, 100), longBelowPct=(0, 100), coreSharePct=(0, 100),
                   maxFunds=(1, 15), leadSessions=(20, 260), maxCountryPct=(0, 100), fallPct=(1, 10), fallWaitSessions=(1, 60), shortPct=(0, 50), spreadMaxCostPct=(0, 5), coverOffLowPct=(1, 30),
                   coverMonths=(0.25, 12), dayHaltPct=(0.5, 10), pauseDrawdownPct=(2, 60), driftPoints=(0.1, 20), signalMaxAgeDays=(1, 15), spreadMinDays=(8, 400), spreadMaxDays=(30, 900)),
    "VERA": dict(companyPct=(0.1, 100), sectorPct=(1, 100), leanPct=(5, 200), backToPct=(1, 200), floorDayHaltPct=(0.5, 10), halfSizeDrawdownPct=(1, 50), hedgePct=(0.1, 10), hedgesTotalPct=(0.1, 50),
                 marketFund=str, inverseFund=str, billFunds=list, hedgeStopPct=(1, 50), exitDays=(1, 30), cashPct=(0, 100), billStepPct=(0.5, 50)),
}
LIMITS = ("dayHaltPct", "pauseDrawdownPct", "pauseHolds", "maxLossPerTradePct", "maxPositions", "maxGroupPct", "maxCountryPct", "highFrom")
MAY, KINDS = {BUY, SHORT, CALL, PUT, DEBIT, CREDIT}, {"stock", "fund", "leveraged fund"}


def _wrong(value, want):
    if isinstance(want, tuple):
        x = None if isinstance(value, bool) else num(value) if isinstance(value, (int, float)) else None
        return None if x is not None and want[0] <= x <= want[1] else f"{value!r} is not a number from {want[0]:g} to {want[1]:g}"
    if want is bool:
        return None if isinstance(value, bool) else f"{value!r} is not true or false"
    return None if isinstance(value, want) and value else f"{value!r} is not a {want.__name__} with something in it"


def _field(have):
    """The field with its fund list filled in from the trader's own rules ("fundsFrom") and the open books: one place for each.
    -> (field, what is wrong with it or None)"""
    f = dict(have.get("field") or {})
    if f.get("fundsFrom"):
        funds = []
        for k in f["fundsFrom"]:
            v = have.get(k)
            funds += [v] if isinstance(v, str) else list(v or [])
        f["funds"] = list(dict.fromkeys(funds))
    if f.get("ofFrom"):                                              # {rule: the column it names}: a stock is one of these
        f["of"] = [{column: have.get(k)} for k, column in f["ofFrom"].items()]
    b = have.get("books")
    if not (b == "all" or (isinstance(b, list) and b)):
        return f, f"books: {b!r} is neither \"all\" nor a list of them"
    f["books"] = None if b == "all" else b                           # "all": every book the runner prices, a new one from its first day
    may, kinds = f.get("may") or [], f.get("kinds") or []
    if not may or set(may) - MAY:
        return f, f"field: may {may!r} is not a list of {', '.join(sorted(MAY))}"
    if set(kinds) - KINDS or not (kinds or f.get("spreadsOn")):
        return f, f"field: kinds {kinds!r} is not a list of {', '.join(sorted(KINDS))}"
    if "fund" in kinds and not f.get("funds"):
        return f, "field: funds without a list of them"
    if "stock" in kinds and not f.get("country"):
        return f, "field: stocks without a country"
    return (f, "field: leveraged funds without the multiples") if "leveraged fund" in kinds and not f.get("leverage") else (f, None)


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
        elif not wrong:
            have["field"], w = _field(have)
            wrong = [w] if w else []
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
    asked, direct = {}, m.direct

    def once(tk):                                                    # one question a pass to Yahoo for a fund no book has, whoever asks
        if tk not in asked:
            asked[tk] = None                                         # a failed answer isn't asked for again this pass
            asked[tk] = direct(tk)
        return asked[tk]
    m.direct = once
    readers = {k: f for k in ("fetch_json", "history", "chain", "price_missing", "direct", "company_price") for f in [getattr(m, k)] if f}
    for t in on:
        if t not in TRADERS:
            m.log(f"::warning::{t} is switched on and has no trading code yet - nothing is traded for {t}")
    if RISK in todo:                                                 # her limits are there before anyone trades
        try:
            set_limits(m, folder, rules.get(RISK) or last_rules(folder / f"{RISK}.json", RISK), RISK in on and RISK in rules, {t: rules[t]["startingMoney"] for t in on if t in rules and t in TRADERS})
        except Exception as e:                                       # noqa: BLE001 - no floor added up: no limits, and nobody trades past them
            no = f"VERA is switched on and the floor can't be added up ({type(e).__name__}): nothing new until it can"
            m.floor, m.gate = None, (lambda book, tk, u, dollars, exposure: (0.0, no)) if RISK in on else None
            m.log(f"::warning::{RISK}: the floor can't be added up ({type(e).__name__}: {e}) - no new trades this pass")
    end = time.monotonic() + BUDGET_S
    for i, t in enumerate(todo):
        path, book, live, t0 = folder / f"{t}.json", None, False, time.monotonic()
        until = t0 + max(5.0, (end - t0) / (len(todo) - i))      # what one leaves goes to the ones after
        for k, f in readers.items():
            setattr(m, k, _within(f, until))
        try:
            bad = "; ".join(wrong.get(t) or [])[:400]
            R = rules.get(t) or last_rules(path, t)
            if R is None:
                raise ValueError(f"the rules are not whole: {bad}")
            trader = importlib.import_module(TRADERS[t])
            live = t in on and t in rules
            book = Book.load(path, t, m, R["startingMoney"], {k: R.get(k) for k in LIMITS if R.get(k) is not None})
            book.path, book.field = None if dry else path, R["field"]
            if not live and not book.open():
                if bad and t in on:
                    raise ValueError(f"the rules are not whole: {bad}")
                continue                                             # switched off and flat: the book is left as it is
            if bad:
                m.log(f"::warning::{t}: the rules file can't be used ({bad}) - exits only, on the last good rules")
                book.say("limit", f"the rules can't be used ({bad}): nothing is opened, and what is held keeps its exits on the last good ones")
            if kind == "close":                                      # the closing marks: until one pass has read them
                if book.doc.get("closedOn") == m.date or book.fresh_book:
                    continue
                if (m.sess.get("minute") or 0) >= (m.sess.get("closeMin") or 1440) + CLOSE_SETTLES_MIN:
                    book.doc["closedOn"] = m.date
            if t in on and book.fresh_book:
                book.say("note", f"switched on: a new paper book with ${R['startingMoney']:,.0f}")
            book.doc["rules"] = R
            if m.floor is not None:
                m.floor.books[t] = book
            trader.run(book, m, R, on=live, kind=kind)
            if not dry:
                book.save(path)
            book.tell()
            done.append(t)
            d = book.doc
            m.log(f"{t}: ${d['value']:,.0f} ({d['returnPct']:+.2f} %) · {d['counts']['open']} open, cash ${d['cash']:,.0f} · +{len(book.opened)} opened, "
                  f"{len(book.closed)} closed{' · switched off: exits only' if t not in on else ' · exits only' if not live else ''}{' · dry run, not written' if dry else ''} · {time.monotonic() - t0:.0f} s")
        except Exception as e:                                       # noqa: BLE001 - one trader's fault stays his own
            what = "what was sold before it is in the book, the rest of this pass is not" if book is not None and book.kept else "the book stays as it was"
            m.log(f"::warning::{t}: this pass was not kept ({type(e).__name__}: {e}) - {what}")
            m.log(f"{t} · note: something failed in this pass ({type(e).__name__}): {what}. Another try at the next one")
            if book is not None and book.kept:
                done.append(t)
            if m.floor is not None:                                  # the floor counts what is on disk, not what was undone
                m.floor.books.pop(t, None)
                try:
                    m.floor.books[t] = Book.load(path, t, m)
                except Exception:                                    # noqa: BLE001 - an unreadable book is left out, and said above
                    m.floor.books.pop(t, None)
    for k, f in dict(readers, direct=direct).items():
        setattr(m, k, f)
    if done and not dry:
        if m.actions is not None:
            m.actions.save()
        write_watch(folder.parent / "watch.json", folder, on, m)
    return done


def set_limits(m, folder, R, on, new):
    """VERA's floor: every book added up, VAL's from her journal, and the money of a trader who has no book yet ({trader: $} in
    `new`). Its limits are asked before every new trade while VERA is on."""
    import floor_risk as fr
    if R is None:
        raise ValueError("VERA's rules are not whole")
    path = folder / f"{RISK}.json"
    since = str(json.loads(path.read_text()).get("openedAt") or "")[:10] if path.exists() else m.date
    held = {t: Book(t, m, start=v) for t, v in new.items()}
    for p in sorted(folder.glob("*.json")) if folder.exists() else []:
        if p.stem in TRADERS:
            held[p.stem] = Book.load(p, p.stem, m)
    m.floor = fr.Floor(m, held, m.val() if m.val else None, R, since)
    if on:
        m.gate = m.floor.gate


def write_watch(path, folder, on, m):
    """The names whose option chain should be fresh during the session: what the books hold in options, then what a trader waits
    for (his doc's "watch"). Written only when it changed."""
    held, wanted = {}, {}
    for t in TRADERS:
        try:
            d = json.loads((folder / f"{t}.json").read_text())
        except (OSError, ValueError):
            continue
        for x in d.get("trades") or []:
            if x.get("status") == "open" and x.get("instrument") == "option":
                held.setdefault(str(x.get("ticker")).upper(), []).append(t)
        for tk in (d.get("watch") or []) if t in on else []:
            wanted.setdefault(str(tk).upper(), []).append(t)
    names = dict(held, **{k: v for k, v in wanted.items() if k not in held})
    doc = {"schema": "valuatio-floor-watch/v1", "note": "option chains the Trading Floor's traders hold or wait for; TRAPP2-OPTIONS keeps them fresh during the session",
           "date": m.date, "tickers": {k: sorted(set(v)) for k, v in list(names.items())[:WATCH_MAX]}}
    try:
        old = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        old = {}
    if {k: old.get(k) for k in doc} != doc:
        Path(path).write_text(json.dumps(dict(doc, at=m.now_iso), indent=1) + "\n")


def preview(ids):
    """What each would do now with a new book. Nothing is written."""
    import tempfile
    import bot_runner as br
    now = br.NOW_UTC or br.datetime.now(br.timezone.utc)
    sess = br.mh.session_now(now)
    universe = br.load_universe()
    for load in (br.load_filings_and_short, br.load_management, br.load_catalysts, br.load_trends):
        load()
    fresh = br.fresh_universe(universe, now)
    print(f"\n{sess['text']} · {len(fresh)} of {len(universe)} quotes are under 30 minutes old\n")
    br.load_company_events(sess["date"])
    m = br.trader_market(universe, fresh if sess["open"] else universe, sess, now)
    m.entries_open, m.actions, m.price_missing = True, None, lambda doc: None
    said, m.log = [], lambda *a: said.append(" ".join(str(x) for x in a))
    with tempfile.TemporaryDirectory() as d:
        run(m, "session", d, roster=[{"id": i, "trading": True} for i in ids], dry=True)
    print("\n".join(said))


if __name__ == "__main__":
    if "--preview" in sys.argv:
        preview([a.upper() for a in sys.argv[1:] if not a.startswith("-")] or list(TRADERS))
    else:
        print(__doc__ or f"python pipeline/floor_traders.py --preview [{'] ['.join(TRADERS)}]")
