# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_floor_traders.py
#  z360, z366 - the floor's other traders (build order #10): the switches, the rules file, a trader's own book, and the runner's
#  whole pass with them off, on, broken and after the close. The test that matters most: VAL's journal is the same bytes in
#  every one of those. What the engine gives them all: test_floor_engine.py. A trader's own rules: test_vance.py, test_vito.py ...
#  Run: python -m unittest discover -s tests
# ============================================================
import copy
import hashlib
import importlib
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("RUNNER_DRY_RUN", "1")
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "pipeline"), str(ROOT / "tests")]
import floor as fl  # noqa: E402
import floor_book as fb  # noqa: E402
import floor_pass as fp  # noqa: E402
import floor_traders as ft  # noqa: E402
import minutes as mn  # noqa: E402

HELD = {"id": "XLU-2026-12-15-1", "ticker": "XLU", "status": "open", "instrument": "shares", "direction": "long", "entryDate": "2026-12-15", "entryPrice": 59.0,
        "shares": 50.0, "notional": 2950.0, "dollars": 2950.0, "stopPrice": 50.0, "targetPrice": 80.0, "horizonDays": 90, "plannedExitBy": "2027-03-15",
        "horizonClass": "medium", "minHoldDays": 5, "lastPrice": 59.5, "sector": "Utilities", "leverage": 1, "fees": 1.48}
DONE = {"id": "XLE-2026-11-02-1", "ticker": "XLE", "status": "closed", "instrument": "shares", "direction": "long", "entryDate": "2026-11-02", "entryPrice": 88.0,
        "exitDate": "2026-11-20", "exitPrice": 92.0, "shares": 20.0, "notional": 1760.0, "dollars": 1760.0, "fees": 0.88, "pnl": 79.12, "realizedPL": 79.12,
        "exitReason": "target", "won": True, "leverage": 1}
JOURNAL = {"schema": "valuatio-bot-training/v1", "bankroll": 100079.12, "startingBankroll": 100000.0, "trades": [HELD, DONE], "openPositions": [],
           "equityCurve": [{"date": "2026-12-29", "value": 100100.0}], "learnedWeights": {}}


def sha(folder, name="bot_training_data.json"):
    return hashlib.sha256((Path(folder) / "data" / name).read_bytes()).hexdigest()


def realized(pos, px):
    return round((px - pos["entryPrice"]) * pos["shares"] - (pos.get("fees") or 0), 2)


def market(prices=None, day="2026-12-30", hh=17, mm=5, **kw):
    u = {t: {"price": p, "repo": "X", "volume": 9e5, "volumeAvg": 1e6, "dv20USD": 5e7, "currency": "USD", "asOf": f"{day}T{hh:02d}:{mm:02d}:00Z", "name": t}
         for t, p in (prices or {}).items()}
    m = fb.Market(universe=u, fresh=u, date=day, now=datetime(int(day[:4]), int(day[5:7]), int(day[8:]), hh, mm, tzinfo=timezone.utc),
                  sess={"open": True, "date": day, "label": "regular", "minute": hh * 60 + mm - 300, "closeMin": 960, "minutesToClose": 1260 - hh * 60 - mm},
                  realized_pnl=realized, day_status=fp.mh.day_status, entries_open=True, lines=[])
    m.log = m.lines.append
    m.__dict__.update(kw)
    return m


class Switches(unittest.TestCase):
    def test_every_switch_but_vals_is_off_in_the_repo(self):
        """Only Collin moves a switch. Turning one on is a change to roster.json and to this line, on his word."""
        self.assertEqual(ft.switched_on(), [])

    def test_who_has_code(self):
        ids = [m["id"] for m in fl.load_roster()]
        self.assertEqual(sorted(ft.TRADERS), sorted(set(ids) - {"VAL"}))
        self.assertEqual(set(ft.SPEC), set(ft.TRADERS))
        self.assertEqual(fl.with_rules(), set(ft.TRADERS))
        self.assertEqual(list(ft.TRADERS)[-1], "VERA")                                               # her own book comes last, on what the others just did
        for t, mod in ft.TRADERS.items():
            self.assertEqual(importlib.import_module(mod).ID, t)

    def test_the_public_files_say_what_a_trader_does_and_nothing_about_the_person(self):
        """The repo is public. What the characters are like stays in the private one."""
        for m in fl.load_roster():
            self.assertLessEqual(set(m), {"id", "role", "desk", "mandate", "trading", "book", "leansOn", "owns"}, m["id"])
        d = json.loads(ft.MANDATES.read_text())
        self.assertLessEqual(set(d), {"schema", "build", "note", "sources", "shared", "meeting", "traders"})
        for t, rules in d["traders"].items():
            for k, v in rules.items():
                self.assertLessEqual(set(v), {"value", "unit", "what", "from"}, f"{t}.{k}")
                self.assertIn(v["from"], ("rule", "val", "build"), f"{t}.{k}")
                self.assertTrue(v["what"], f"{t}.{k}")

    def test_status_words(self):
        s = {m["id"]: m["status"] for m in fl.floor_doc({"trades": []}, lambda t: 0, None, [], now_iso="t")["members"]}
        self.assertEqual(s["VAL"], "trading")
        self.assertEqual({v for k, v in s.items() if k != "VAL"}, {"switched off - built, waits for Collin"})
        self.assertEqual(fl.status_of({"id": "VAN", "trading": True}, set()), "switched on, but has no trading code yet")
        self.assertEqual(fl.status_of({"id": "VINCE"}, {"VINCE"}, {"counts": {"open": 2}}), "switched off - opens nothing, what it holds keeps its exits")


class Rules(unittest.TestCase):
    """config/floor/mandates.json against what Collin approved: eight traders on 12-26 (1453 ET), VINCE and VIRGIL on 12-30 (0650
    ET). A number here changes only on his word."""
    APPROVED = {
        "VANCE": {"minDollarVolume": 20e6, "surprisePct": 5, "newsSessions": 10, "insiderBuyers": 2, "insiderDays": 90, "activistDays": 30, "sizePct": 6, "sizeOneKindPct": 3, "maxPositions": 12,
                  "maxLossPerTradePct": 0.5, "dayHaltPct": 2, "stopPct": 8, "maxSessions": 30},
        "VITO": {"minDollarVolume": 50e6, "nearPct": 5, "monthMovePct": 8, "sizePct": 10, "maxPositions": 8, "maxLossPerTradePct": 0.75, "optionPct": 0.5, "optionsTotalPct": 3, "maxGearedPct": 15,
                 "dayHaltPct": 3, "pauseDrawdownPct": 15, "pauseHolds": True, "stopPct": 6, "trailFromPct": 6, "trailPct": 5, "maxSessions": 10},
        "VAN": {"stockPct": 50, "bondPct": 35, "goldPct": 5, "billPct": 10, "weakStockPct": 30, "maxFundPct": 25, "maxMovePct": 10, "driftPoints": 5, "minHoldMonths": 3, "pauseDrawdownPct": 8,
                "coreFund": "SPY"},
        "VEX": {"windowSessions": 5, "sizePct": 3, "maxPositions": 20, "maxLossPerTradePct": 0.25, "maxLeanPct": 15, "patternTrades": 60, "stopPct": 8, "dayHaltPct": 2},
        "VIO": {"minMarketCap": 500e6, "cheapPct": 20, "minCashYieldPct": 6, "minManagementScore": 60, "buybackPct": 2, "insiderBuyers": 2, "sizePct": 5, "maxPositions": 20, "maxLossPerTradePct": 1.25,
                "stopPct": 25, "exitManagementScore": 45, "maxMonths": 18, "bookValueSectors": ["Financial Services"]},
        "VON": {"minMarketCap": 2e9, "minPrice": 10, "minDollarVolume": 10e6, "minSigns": 2, "cashOfProfitPct": 60, "receivablesPoints": 10, "interestCover": 2, "sharesUpPct": 5, "sizePct": 4,
                "maxPositions": 12, "maxShortPct": 50, "maxLossPerTradePct": 0.5, "optionPct": 0.5, "stopPct": 12, "targetPct": 25, "maxMonths": 6, "dayHaltPct": 2},
        "VIK": {"sellAtRatio": 1.35, "buyAtRatio": 0.9, "minDays": 14, "maxDays": 49, "riskPct": 0.5, "maxPositions": 12, "maxRiskPct": 6, "exitDays": 7},
        "VERA": {"companyPct": 3, "sectorPct": 20, "leanPct": 60, "backToPct": 50, "floorDayHaltPct": 2, "halfSizeDrawdownPct": 10, "hedgePct": 2, "hedgesTotalPct": 10, "marketFund": "SPY", "inverseFund": "SH"},
        "VINCE": {"minMarketCap": 1e9, "minDollarVolume": 5e6, "bankMinReturnPct": 12, "bankMaxPriceToBook": 1.7, "techMinSalesGrowthPct": 10,
                  "techMinMarginPct": 10, "techMinCashYieldPct": 3, "bossMonths": 12, "insiderDays": 90, "insiderBuyers": 2, "waitSessions": 10, "sizeWithReasonPct": 5,
                  "sizeNumbersPct": 2.5, "maxPositions": 18, "maxGroupPct": 50, "maxLossPerTradePct": 0.6, "dayHaltPct": 2, "pauseDrawdownPct": 10, "stopPct": 12,
                  "minManagementScore": 45, "bookFallsQuarters": 2, "techExitGrowthPct": 5, "maxMonths": 12},
        "VIRGIL": {"coreFund": "SPY", "inverseFund": "SH", "trendSessions": 200, "longAbovePct": 90, "longBelowPct": 30, "coreSharePct": 50, "maxFunds": 4, "leadSessions": 126,
                   "maxCountryPct": 25, "fallPct": 3, "fallWaitSessions": 10, "shortPct": 30, "spreadMaxCostPct": 3, "coverOffLowPct": 7, "coverMonths": 3, "dayHaltPct": 2,
                   "pauseDrawdownPct": 20}}
    LISTS = {"VAN": {"sectorFunds", "bondFunds", "goldFunds", "billFunds"}, "VERA": {"billFunds"}, "VIRGIL": {"marketFunds", "sectorFunds", "countryFunds"}, "VINCE": {"bankIndustry", "techSector"}}

    def test_the_approved_numbers(self):
        good, bad = ft.load_mandates()
        self.assertEqual(bad, {})
        self.assertEqual(set(self.APPROVED), set(ft.TRADERS))
        d = json.loads(ft.MANDATES.read_text())["traders"]
        for t, want in self.APPROVED.items():
            self.assertEqual({k: good[t][k] for k in want}, want, t)
            self.assertEqual({k for k, v in d[t].items() if v["from"] == "rule"} - set(want), self.LISTS.get(t, set()) | {"field"}, t)      # nothing passes for approved that isn't
            self.assertEqual((good[t]["startingMoney"], good[t]["maxPctOfDayVolume"], good[t]["highFrom"], good[t]["books"]), (100000, 2, None, "all"))
        self.assertEqual((len(good["VIRGIL"]["sectorFunds"]), len(good["VAN"]["sectorFunds"])), (11, 11))

    def test_one_loss_at_the_stop_is_inside_the_most_a_trade_may_lose(self):
        good = ft.load_mandates()[0]
        for t, size in (("VANCE", "sizePct"), ("VITO", "sizePct"), ("VEX", "sizePct"), ("VIO", "sizePct"), ("VON", "sizePct"), ("VINCE", "sizeWithReasonPct")):
            self.assertLessEqual(good[t][size] * good[t]["stopPct"] / 100, good[t]["maxLossPerTradePct"] + 1e-9, t)

    def test_a_missing_or_wild_rule_stops_that_trader_only(self):
        d = json.loads(ft.MANDATES.read_text())
        for change, trader, word in ((lambda x: x["VINCE"].pop("stopPct"), "VINCE", "stopPct"), (lambda x: x["VINCE"]["stopPct"].update(value=-12), "VINCE", "stopPct"),
                                     (lambda x: x["VIRGIL"]["shortPct"].update(value=300), "VIRGIL", "shortPct"), (lambda x: x["VIRGIL"]["fallPct"].update(value=True), "VIRGIL", "fallPct"),
                                     (lambda x: x["VITO"]["pauseHolds"].update(value="yes"), "VITO", "pauseHolds"), (lambda x: x["VON"]["maxShortPct"].update(value=500), "VON", "maxShortPct"),
                                     (lambda x: x["VIRGIL"]["sectorFunds"].update(value=[]), "VIRGIL", "sectorFunds"), (lambda x: x.pop("VIRGIL"), "VIRGIL", "no rules")):
            e = copy.deepcopy(d)
            change(e["traders"])
            with tempfile.TemporaryDirectory() as td:
                p = Path(td) / "m.json"
                p.write_text(json.dumps(e))
                good, bad = ft.load_mandates(p)
            self.assertEqual((set(good), set(bad)), (set(ft.TRADERS) - {trader}, {trader}))
            self.assertIn(word, " ".join(bad[trader]))
        self.assertEqual(ft.load_mandates("/no/such/file.json")[0], {})


class OwnBook(unittest.TestCase):
    def test_a_trade_pays_the_quote_and_the_fee_and_the_ledger_adds_up(self):
        m = market({"AAA": 50.0})
        b = fb.Book("VINCE", m)
        t = b.buy("AAA", m.quote("AAA"), 5000, "numbers")
        self.assertEqual((t["shares"], t["notional"], t["fees"], t["entryPrice"], t["desk"], b.cash, b.value), (100.0, 5000.0, 2.5, 50.0, "VINCE", 95000.0, 100000.0))
        m.fresh["AAA"]["price"] = 55.0
        b.mark()
        self.assertEqual((t["pnl"], b.value, b.cash), (500.0, 100500.0, 95000.0))
        got = b.trim(t, 40, "too big")
        self.assertEqual((got, t["shares"], t["notional"], b.cash, b.value), (198.9, 60.0, 3000.0, 97198.9, 100498.9))   # 40 x $5, 5 bps on $2,200 sold
        r = b.sell(t, "stop")
        self.assertEqual((r, t["status"], t["won"], b.value, b.cash), (round(60 * 5 - 2.5 + 198.9, 2), "closed", True, b.bankroll, b.bankroll))
        self.assertEqual(b.bankroll, 100496.4)
        d = b.finish()
        self.assertEqual((d["counts"], d["performance"]["totalPnl"], d["equityCurve"]), ({"total": 1, "open": 0, "closed": 1, "wins": 1, "losses": 0}, 496.4, [{"date": "2026-12-30", "value": 100496.4}]))
        self.assertEqual(d["memory"]["bySetup"]["numbers"]["n"], 1)

    def test_never_more_than_the_cash(self):
        m = market({"AAA": 33.33})
        b = fb.Book("VINCE", m, start=1000.0)
        t = b.buy("AAA", m.quote("AAA"), 5000, "x")
        self.assertLessEqual(t["notional"], 1000.0)
        self.assertGreaterEqual(b.cash, 0)
        self.assertIsNone(b.buy("AAA", m.quote("AAA"), 5000, "x"))                                    # nothing left: no order for cents

    def test_a_put_spread_loses_at_most_what_it_cost(self):
        m = market({"SPY": 700.0})
        sp = {"structure": "bear_put_debit", "type": "put", "expiry": "2027-04-16", "net": 10.0, "maxLoss": 10.0, "maxGain": 40.0, "width": 50.0, "breakeven": 690.0,
              "legs": [{"type": "put", "side": "long", "strike": 700.0, "price": 25.0, "mid": 24.8, "iv": 0.2}, {"type": "put", "side": "short", "strike": 650.0, "price": 15.0, "mid": 15.2, "iv": 0.22}]}
        b = fb.Book("VIRGIL", m)
        t = b.buy_spread("SPY", m.quote("SPY"), sp, 3, "short")
        self.assertEqual((t["notional"], t["maxLoss"], b.cash, t["instrument"], t["direction"]), (3000.0, 3000.0, 97000.0, "option", "short"))
        m.chain = lambda k: {"asOf": "2026-12-30T17:00:00Z", "spot": 700.0, "expiries": [{"expiry": "2027-04-16", "calls": [], "puts": [
            {"strike": 700.0, "bid": 29.0, "ask": 31.0, "mid": 30.0, "iv": 0.2}, {"strike": 650.0, "bid": 13.0, "ask": 15.0, "mid": 14.0, "iv": 0.22}]}]}
        b.mark()
        self.assertGreater(t["pnl"], 0)
        r = b.sell(t, "cover")
        self.assertEqual(t["optionExit"], 14.0)                                                     # sold at 29 (bid), bought back at 15 (ask)
        self.assertAlmostEqual(r, (14 - 10) * 300 - 0.65 * 3 * 2 * 2, places=2)

    def test_limits_stop_new_trades_and_the_review_is_written_once(self):
        m = market({"AAA": 50.0})
        b = fb.Book("VINCE", m, limits={"dayHaltPct": 2, "pauseDrawdownPct": 10})
        b.doc["equityCurve"] = [{"date": "2026-12-28", "value": 104000.0}, {"date": "2026-12-29", "value": 100000.0}]
        self.assertEqual(b.halted(), "")
        t = b.buy("AAA", m.quote("AAA"), 25000, "x")
        m.fresh["AAA"]["price"] = 45.9                                                               # -$2,050: 2.05 % of the book
        b.mark()
        self.assertIn("no new trades until the next session", b.halted())
        m.fresh["AAA"]["price"] = 36.0                                                               # 7 % down on the day, 10.6 % under the high
        b.mark()
        b.finish()
        self.assertEqual((b.doc["risk"]["drawdownPct"], b.doc["risk"]["high"], b.doc["risk"]["dayChangePct"]), (10.58, 104000.0, -7.0))
        self.assertEqual(len(b.doc["reviews"]), 1)
        self.assertIn("10.6 % below its high of $104,000", b.doc["reviews"][0]["text"][0])
        b.finish()
        self.assertEqual(len(b.doc["reviews"]), 1)                                                   # the same fall: one review
        m2 = market({"AAA": 36.2}, day="2026-12-31")
        b2 = fb.Book("VINCE", m2, b.doc, limits={"dayHaltPct": 2, "pauseDrawdownPct": 10})
        b2.mark()
        self.assertIn("it adds nothing", b2.halted())                                                # a new day, still far below the high
        b3 = fb.Book("VINCE", m2, b.doc, limits={"dayHaltPct": 2, "pauseDrawdownPct": 10, "highFrom": "2026-12-31"})
        self.assertEqual(b3.halted(), "")                                                            # Collin: count the high from here
        self.assertEqual(t["status"], "open")

    def test_a_split_like_jump_is_not_sold(self):
        m = market({"AAA": 50.0})
        b = fb.Book("VINCE", m)
        t = b.buy("AAA", m.quote("AAA"), 5000, "x")
        m.fresh["AAA"]["price"] = 25.0                                                               # half in one pass
        self.assertEqual(b.mark(), {t["id"]})
        self.assertIn("like a split", t["frozen"]["why"])
        self.assertEqual((t["pnl"], b.value), (0, 100000.0))
        m.fresh["AAA"]["price"] = 49.0
        self.assertEqual(b.mark(), set())
        self.assertNotIn("frozen", t)

    def test_a_split_and_a_dividend_on_yahoos_record_count_once(self):
        class Store:
            def get(self, tk, force=False):
                return {"splits": [{"exDate": "2026-12-30", "ratio": 2.0, "label": "2:1"}], "dividends": [{"exDate": "2026-12-30", "amount": 0.1}], "currency": "USD"}
        m = market({"AAA": 50.0}, day="2026-12-29", actions=Store())
        b = fb.Book("VINCE", m)
        t = b.buy("AAA", m.quote("AAA"), 5000, "x")
        m2 = market({"AAA": 25.1}, day="2026-12-30", actions=Store())
        b = fb.Book("VINCE", m2, b.doc)
        for _ in range(2):
            b.settle()
            self.assertEqual(b.mark(), set())
        t = b.open()[0]
        self.assertEqual((t["shares"], t["entryPrice"], t["dividendIncome"], round(b.value, 2)), (200.0, 25.0, 20.0, 100040.0))

    def test_an_unreadable_book_is_never_started_over(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "VINCE.json"
            for bad in ("{", "[]", '{"trader": "VIRGIL", "trades": []}'):
                p.write_text(bad)
                with self.assertRaises(ValueError):
                    fb.Book.load(p, "VINCE", market())
            lines = []
            m = market(log=lines.append)
            self.assertEqual(ft.run(m, "session", d, roster=[{"id": "VINCE", "trading": True}]), [])
            self.assertEqual(p.read_text(), '{"trader": "VIRGIL", "trades": []}')
            self.assertTrue(any("this pass was not kept" in x for x in lines))


class Minutes(unittest.TestCase):
    def test_a_traders_line_is_his_own_and_vals_still_sort_as_before(self):
        r = mn.minute_of("VINCE · take PNC: bought $5,000 at $221.10. A US regional bank")
        self.assertEqual((r["who"], r["kind"], r["ticker"]), ("VINCE", "take", "PNC"))
        self.assertTrue(r["text"].startswith("PNC: bought $5,000"))                                    # the app shows the text alone
        self.assertEqual(mn.minute_of("VIRGIL · scan: The S&P 500 fund closed at $736.27")["who"], "VIRGIL")
        self.assertIsNone(mn.OTHER.match("AAPL: 2 lots → trimmed"))
        books = {"VINCE": {"trades": [{"id": "PNC-1-vince", "ticker": "PNC", "status": "open", "entryDate": "2026-12-30"}]}}
        state = {"trades": [{"id": "PNC-1", "ticker": "PNC", "status": "open", "entryDate": "2026-12-30"}]}
        refs = mn.refs_of(state, "2026-12-30", books)
        self.assertEqual((refs["PNC"], refs["VINCE PNC"]), ("PNC-1", "PNC-1-vince"))
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "m.jsonl"
            n = mn.append_minutes(p, ["VINCE · take PNC: bought $5,000", "VINCE · limit: the book is -2.1 % today", "VINCE · limit: the book is -2.4 % today"], "t", refs)
            rec = [json.loads(x) for x in p.read_text().splitlines()]
        self.assertEqual((n["added"], n["skipped"], n["VINCE"], n["VAL"]), (2, 1, 2, 0))                # a limit is said once a session
        self.assertEqual(rec[0]["ref"], "PNC-1-vince")

    def test_the_floor_and_the_decision_log_count_a_traders_book(self):
        m = market({"AAA": 50.0})
        b = fb.Book("VINCE", m)
        b.buy("AAA", m.quote("AAA"), 5000, "numbers", facts=[{"what": "profit over tangible book, a year", "value": "15.0 %", "kind": "fact", "asOf": "2026-09-30"}])
        d = b.finish()
        doc = fl.floor_doc({"trades": [HELD]}, lambda t: t.get("pnl") or 0, lambda t: t["notional"], [], now_iso="t", books={"VINCE": d})
        v = next(x for x in doc["members"] if x["id"] == "VINCE")
        self.assertEqual((v["score"]["open"], v["money"]["value"], v["money"]["cash"], v["money"]["file"]), (1, 100000.0, 95000.0, "data/floor/books/VINCE.json"))
        self.assertEqual((doc["floor"]["trades"], doc["floor"]["openAtCost"], doc["deskOrphans"]), (2, 7950.0, []))
        rec = fl.decision_record(b.trades[0], "2026-12-30T17:05:00Z")
        self.assertEqual(rec["desk"], "VINCE")
        self.assertIn({"what": "profit over tangible book, a year", "value": "15.0 %", "kind": "fact", "asOf": "2026-09-30"}, rec["context"])


class WholePass(unittest.TestCase):
    """bot_runner.py from top to bottom, as the loop runs it."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.off = fp.tree(cls.dir / "off", JOURNAL)
        cls.out_off = fp.run_pass(cls.off, fp.world())

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_off_means_nothing_at_all(self):
        self.assertFalse((self.off / "data" / "floor" / "books").exists())
        self.assertNotIn("VINCE", self.out_off)
        doc = json.loads((self.off / "data" / "floor" / "floor.json").read_text())
        self.assertEqual([m["id"] for m in doc["members"] if m["trading"]], ["VAL"])
        # not even loaded: with all of them off, broken modules change nothing
        d = fp.tree(self.dir / "off-broken", JOURNAL)
        for p in list((d / "pipeline").glob("trader_*.py")) + [d / "pipeline" / f"floor_{x}.py" for x in ("traders", "book", "pick", "read", "risk")]:
            p.write_text("this is not python")
        out = fp.run_pass(d, fp.world())
        self.assertNotIn("warning::the floor's other traders", out)
        self.assertIn("warning::the floor's meeting was not held (", out)                    # z413: the meeting reads them, and is left out
        self.assertEqual(sha(d), sha(self.off))
        m = d / "config" / "floor" / "mandates.json"
        doc = json.loads(m.read_text())
        doc["meeting"]["on"] = False
        m.write_text(json.dumps(doc))
        self.assertNotIn("warning::the floor", fp.run_pass(d, fp.world()))                              # its switch off: nothing of it is loaded

    def test_the_two_books_split_off_from_trapp2_4_are_open_too(self):
        """z378: 1,080 names go from TRAPP2-4 to TRAPP2-5 and TRAPP2-6; while they are in both, the first book's row counts."""
        at = lambda book, f="data/master.json": f"{fp.RAW}/{book}/main/{f}"
        for new in ("TRAPP2-5", "TRAPP2-6"):
            w = fp.world()
            moved = next(r for r in w[at("TRAPP2-2")] if r["ticker"] == "TCHA")
            w[at("TRAPP2-2")] = [r for r in w[at("TRAPP2-2")] if r["ticker"] != "TCHA"]
            w[at(new, "data/history/TCHA.json")] = w.pop(at("TRAPP2-2", "data/history/TCHA.json"))
            w[at(new)] = [moved, dict(next(r for r in w[at("TRAPP2-4")] if r["ticker"] == "BNKA"), price="1.00")]      # a bank still in both, at another price
            d = fp.tree(self.dir / new, JOURNAL, on=("VINCE",))
            out = fp.run_pass(d, w)
            got = {t["ticker"]: t["entryPrice"] for t in fp.books(d)["VINCE"]["trades"]}
            self.assertEqual(got, {"TCHA": 100.0, "BNKA": 40.0}, new)
            self.assertIn("(9 scannable, 0 price-only", out)                                           # z367: VAL searches them too

    def test_on_trades_in_books_of_their_own_and_vals_journal_is_the_same_bytes(self):
        d = fp.tree(self.dir / "on", JOURNAL, on=("VINCE", "VIRGIL"))
        fp.run_pass(d, fp.world())
        self.assertEqual((sha(d), sha(d, "ledger_audit.json")), (sha(self.off), sha(self.off, "ledger_audit.json")))
        b = fp.books(d)
        self.assertEqual({t["ticker"]: t["allocationPct"] for t in b["VINCE"]["trades"]}, {"TCHA": 5.0, "BNKA": 2.5})
        self.assertEqual({t["ticker"] for t in b["VIRGIL"]["trades"]}, {"SPY", "QQQ", "XLV"})
        val = lambda x: [r for r in fp.minutes(x) if r["who"] in ("VAL", "VERA", "floor") and "meeting: " not in r["text"] and r["kind"] != "scan" or r["who"] == "VAL"]      # z413: the meeting counts every book
        self.assertEqual(val(d), val(self.off))
        take = [r for r in fp.minutes(d, "VINCE") if r["kind"] == "take"]
        self.assertEqual([r["ref"] for r in take], [t["id"] for t in b["VINCE"]["trades"]])
        doc = json.loads((d / "data" / "floor" / "floor.json").read_text())
        by = {m["id"]: m for m in doc["members"]}
        self.assertEqual((by["VINCE"]["status"], by["VINCE"]["money"]["open"], by["VAL"]), ("trading", 2, next(m for m in json.loads((self.off / "data" / "floor" / "floor.json").read_text())["members"] if m["id"] == "VAL")))
        rec = json.loads((d / "data" / "floor" / "decisions.json").read_text())["records"]
        self.assertTrue({t["id"] for x in b.values() for t in x["trades"]} <= set(rec))
        # half an hour later: one look a session, nothing bought twice
        fp.run_pass(d, fp.world(now="2026-12-30T17:35:00Z"), now="2026-12-30T17:35:00Z")
        self.assertEqual([len(x["trades"]) for x in fp.books(d).values()], [2, 3])
        # the last pass of the day marks at the close and trades nothing, and the journal still isn't theirs to touch
        o = fp.tree(self.dir / "on-twin", json.loads((d / "data" / "bot_training_data.json").read_text()))
        late = "2026-12-30T21:35:00Z"
        w = fp.world(now=late, prices={"TCHA": 80.0})                                                  # 20 % down after hours' prints: marked, not sold
        fp.run_pass(d, w, now=late)
        fp.run_pass(o, w, now=late)
        self.assertEqual(sha(d), sha(o))
        v = fp.books(d)["VINCE"]
        self.assertEqual((v["counts"]["open"], v["closedOn"], next(t for t in v["trades"] if t["ticker"] == "TCHA")["pnl"]), (2, "2026-12-30", -1000.0))

    def test_a_trader_that_fails_is_alone_in_it(self):
        d = fp.tree(self.dir / "crash", JOURNAL, on=("VINCE", "VIRGIL"))
        p = d / "pipeline" / "trader_vince.py"
        s = p.read_text()
        at = '            book.doc["look"] = {'                                                          # after his buys, before the save
        self.assertEqual(s.count(at), 1)
        p.write_text(s.replace(at, '            raise RuntimeError("boom")\n' + at))
        out = fp.run_pass(d, fp.world())
        self.assertEqual(sha(d), sha(self.off))
        self.assertEqual(list(fp.books(d)), ["VIRGIL"])
        self.assertIn("::warning::VINCE: this pass was not kept (RuntimeError: boom)", out)
        self.assertEqual([r["kind"] for r in fp.minutes(d, "VINCE")], ["note"])                         # no "bought" for a trade nobody kept
        self.assertTrue(json.loads((d / "data" / "floor" / "floor.json").read_text())["members"])

    def test_a_module_that_cannot_be_loaded(self):
        """One trader's module: that trader stands still, the others go on. The engine itself: none of them runs, and VAL's day is whole."""
        d = fp.tree(self.dir / "broken", JOURNAL, on=("VINCE", "VIRGIL"))
        fp.run_pass(d, fp.world())
        (d / "pipeline" / "trader_virgil.py").write_text("import no_such_module\n")
        for f, now, word in (("trader_virgil.py", "2026-12-30T17:35:00Z", "VIRGIL: this pass was not kept (ModuleNotFoundError"), ("floor_book.py", "2026-12-30T18:05:00Z", "the floor's other traders didn't run (ModuleNotFoundError")):
            (d / "pipeline" / f).write_text("import no_such_module\n")
            twin = fp.tree(self.dir / f"broken-twin-{f}", json.loads((d / "data" / "bot_training_data.json").read_text()))
            before = fp.books(d)
            out = fp.run_pass(d, fp.world(now=now), now=now)
            fp.run_pass(twin, fp.world(now=now), now=now)
            self.assertEqual(sha(d), sha(twin))
            after = fp.books(d)
            self.assertEqual(after["VIRGIL"], before["VIRGIL"])
            self.assertEqual(after["VINCE"]["asOf"][:16], now[:16] if f == "trader_virgil.py" else "2026-12-30T17:35")
            self.assertIn(word, out)
            self.assertIn("[bot_runner] trading floor: 3 of 11 trading", out)                            # VAL's floor file is still read and written, with their books in it
            self.assertNotIn("file not written", out)
            self.assertNotIn("minutes not written", out)

    def test_all_ten_at_once(self):
        """Every trader on in one pass of the real runner: VAL's journal is the same bytes, no trader fails, no two write in one book."""
        d = fp.tree(self.dir / "ten", JOURNAL, on=tuple(ft.TRADERS))
        w = fp.world()
        w[f"{fp.RAW}/TRAPP2/main/data/master.json"] += [fp.row(t, p, fp.NOW, p, True) for t, p in (("IEF", 90.0), ("LQD", 102.0), ("SHY", 81.0), ("IAU", 66.0))]
        w[f"{fp.RAW}/TRAPP2-ANALYTICS/main/data/signals/active.json"] = {"session": "2026-12-29", "events": [
            {"t": "TCHA", "s": "five_down", "side": "buy", "d": "2026-12-29", "scope": "equity", "h": 5, "v": {"close": 99.0}, "verdict": "supported", "exp": {"h": 5, "mean": 47.0, "t": 2.5, "hit": 53.8}}]}
        out = fp.run_pass(d, w)
        self.assertNotIn("this pass was not kept", out)
        self.assertNotIn("didn't run", out)
        base = fp.tree(self.dir / "ten-off", JOURNAL)
        fp.run_pass(base, w)
        self.assertEqual((sha(d), sha(d, "ledger_audit.json")), (sha(base), sha(base, "ledger_audit.json")))
        b = fp.books(d)
        self.assertEqual(set(b), set(ft.TRADERS))
        for t, doc in b.items():
            self.assertEqual({x["desk"] for x in doc["trades"]} - {t}, set())
            self.assertGreaterEqual(doc["cash"], 0)
            self.assertAlmostEqual(doc["value"], 100000, delta=1)
        self.assertEqual({t["ticker"] for t in b["VAN"]["trades"]}, {"SPY", "XLV", "XLE", "XLU", "IEF", "LQD", "SHY", "IAU"})
        self.assertEqual([t["ticker"] for t in b["VEX"]["trades"]], ["TCHA"])
        self.assertEqual((b["VERA"]["floor"]["books"], round(b["VERA"]["floor"]["money"], -3)), (11, 1100000))
        doc = json.loads((d / "data" / "floor" / "floor.json").read_text())
        self.assertEqual(sum(1 for m in doc["members"] if m["trading"] and m["status"] == "trading"), 11)
        self.assertFalse((d / "data" / "floor" / "watch.json").exists() and json.loads((d / "data" / "floor" / "watch.json").read_text())["tickers"])
        for now in ("2026-12-30T17:35:00Z", "2026-12-30T20:35:00Z", "2026-12-30T21:35:00Z"):              # and through the day and past the close
            out = fp.run_pass(d, dict(w, **fp.world(now=now)), now=now)
            self.assertNotIn("this pass was not kept", out)
        self.assertEqual({x["closedOn"] for x in fp.books(d).values()}, {"2026-12-30"})

    def test_switched_off_again_he_opens_nothing_and_his_exits_keep_running(self):
        d = fp.tree(self.dir / "offagain", JOURNAL, on=("VINCE", "VIRGIL"))
        fp.run_pass(d, fp.world())
        fp.switch(d, ())
        day2 = "2026-12-31T17:05:00Z"
        w = fp.world(now=day2, prices={"TCHA": 87.0}, both=True, spy=600.0)                              # -13 %: past his stop. Banks and the Fed weak
        out = fp.run_pass(d, w, now=day2)
        b = fp.books(d)
        self.assertEqual({t["ticker"]: (t["status"], t["exitReason"]) for t in b["VINCE"]["trades"]}, {"TCHA": ("closed", "stop"), "BNKA": ("open", "open")})
        self.assertIn("switched off: exits only", out)
        doc = json.loads((d / "data" / "floor" / "floor.json").read_text())
        self.assertIn("what it holds keeps its exits", next(m for m in doc["members"] if m["id"] == "VINCE")["status"])
        self.assertEqual({t["ticker"] for t in b["VIRGIL"]["trades"]} & {"SH"}, set())                   # no short is opened by a trader who is off

    def test_the_short_works_with_the_laptops_book_off(self):
        """SH is only in TRAPP2-1's book. With that one out the runner asks Yahoo for it, to open and to cover."""
        d = fp.tree(self.dir / "short", JOURNAL, on=("VIRGIL",))
        w = dict(fp.world(both=True, spy=640.0), **fp.yahoo("SH", 36.5))
        under = fp.closes("2026-12-30", 640.0, drift=-0.0004)                                            # the S&P 500 under its average
        for book in ("TRAPP2", "TRAPP2-1"):
            w[f"{fp.RAW}/{book}/main/data/history/SPY.json"] = [{"date": x, "close": c, "volume": 1} for x, c in under]
        fp.run_pass(d, w)
        t = fp.books(d)["VIRGIL"]["trades"]
        self.assertEqual([(x["ticker"], x["status"], x["entryPrice"], x["allocationPct"]) for x in t], [("SH", "open", 36.5, 30.0)])
        self.assertEqual(t[0]["liquidity"]["dv20"], 146000000)
        now = "2026-12-31T17:05:00Z"
        w2 = dict(fp.world(now=now, both=False, spy=640.0), **fp.yahoo("SH", 36.0, now=now))
        for book in ("TRAPP2", "TRAPP2-1"):
            w2[f"{fp.RAW}/{book}/main/data/history/SPY.json"] = [{"date": x, "close": c, "volume": 1} for x, c in under] + [{"date": "2026-12-30", "close": 640.0, "volume": 1}]
        fp.run_pass(d, w2, now=now)
        b = fp.books(d)["VIRGIL"]
        self.assertEqual({x["ticker"]: (x["status"], x["exitReason"], x["exitPrice"]) for x in b["trades"] if x["ticker"] == "SH"}, {"SH": ("closed", "cover", 36.0)})
        self.assertEqual((b["state"]["mode"], sha(d) == sha(self.off)), ("long", False))                 # (another day: VAL's journal has moved on)

    def test_a_rules_file_that_breaks_keeps_his_stops(self):
        d = fp.tree(self.dir / "rules", JOURNAL, on=("VINCE", "VIRGIL"))
        fp.run_pass(d, fp.world())
        p = d / "config" / "floor" / "mandates.json"
        doc = json.loads(p.read_text())
        doc["traders"]["VINCE"]["stopPct"]["value"] = 1200
        p.write_text(json.dumps(doc))
        day2 = "2026-12-31T17:05:00Z"
        out = fp.run_pass(d, fp.world(now=day2, prices={"TCHA": 87.0}), now=day2)
        b = fp.books(d)
        self.assertEqual({t["ticker"]: t["status"] for t in b["VINCE"]["trades"]}, {"TCHA": "closed", "BNKA": "open"})
        self.assertIn("exits only, on the last good rules", out)
        self.assertEqual(b["VINCE"]["rules"]["stopPct"], 12)
        self.assertEqual(b["VIRGIL"]["lastPass"]["at"][:10], "2026-12-31")                               # the other one trades as usual

    def test_a_dry_run_writes_nothing(self):
        d = fp.tree(self.dir / "dry", JOURNAL, on=("VINCE", "VIRGIL"))
        before = sha(d)
        out = fp.run_pass(d, fp.world(), RUNNER_DRY_RUN="1")
        self.assertIn("dry run, not written", out)
        self.assertEqual((sha(d), (d / "data" / "floor").exists()), (before, False))


if __name__ == "__main__":
    unittest.main()
