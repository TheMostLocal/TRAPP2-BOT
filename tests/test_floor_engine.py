# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_floor_engine.py
#  z366 - what the engine gives every trader of the floor: all books open and each held to his own field, short sales, bought
#  options, sold spreads, a pause that holds, the watch list. (A trader's own rules: test_vance.py, test_vito.py ...)
#  Run: python -m unittest discover -s tests
# ============================================================
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "pipeline"), str(ROOT / "tests")]
import company_events as ce  # noqa: E402
import floor_book as fb  # noqa: E402
import floor_read as fr  # noqa: E402
import floor_scene as fs  # noqa: E402
import floor_traders as ft  # noqa: E402
import trade_book as tb  # noqa: E402

BUY, SHORT, CALL, PUT, DEBIT, CREDIT = fb.BUY, fb.SHORT, fb.CALL, fb.PUT, fb.DEBIT, fb.CREDIT


class EveryBookEachHisField(unittest.TestCase):
    """Collin 12-30 1414 ET: open all books to all of the traders; some should know not to trade what they are not guided into."""
    ROWS = {r["ticker"]: r for r in (
        fs.row("BANK", 40, sector="Financial Services", industry="Banks - Regional"), fs.row("INSR", 40, sector="Financial Services", industry="Insurance - Life"),
        fs.row("TECH", 90, sector="Technology", industry="Software - Application"), fs.row("MINE", 90, sector="Basic Materials", industry="Gold"),
        fs.row("ADR", 90, country="Brazil"), fs.row("LAND", 90, country=""),
        fs.etf("SPY", 700), fs.etf("XLE", 90), fs.etf("EWZ", 30), fs.etf("BIL", 91), fs.etf("GLD", 400), fs.etf("ARKK", 60), fs.etf("SH", 36, name="ProShares Short S&P500"),
        fs.etf("TQQQ", 80, name="ProShares UltraPro QQQ"), fs.etf("SQQQ", 20, name="ProShares UltraPro Short QQQ"), fs.etf("UVXY", 20, name="ProShares Ultra VIX Short-Term Futures ETF"),
        fs.row("GC=F", 4000, assetClass="Future", country=""), fs.row("BTC-USD", 9e4, assetClass="Crypto", country=""), fs.row("^GSPC", 7000, assetClass="Index", country=""),
        fs.row("FX:EUR", 1.1, assetClass="Currency", country=""))}
    MAY = {
        "VANCE": {"BANK": {BUY, SHORT}, "INSR": {BUY, SHORT}, "TECH": {BUY, SHORT}, "MINE": {BUY, SHORT}},
        "VITO": {**{t: {BUY, CALL, PUT} for t in ("BANK", "INSR", "TECH", "MINE")}, "TQQQ": {BUY, CALL, PUT}},
        "VAN": {"SPY": {BUY}, "XLE": {BUY}, "BIL": {BUY}, "GLD": {BUY}},
        "VEX": {**{t: {BUY, SHORT} for t in ("BANK", "INSR", "TECH", "MINE")}, "SPY": {BUY, SHORT}, "SH": {BUY, SHORT}},      # the engine's shortable() keeps funds from being shorted
        "VIO": {t: {BUY} for t in ("BANK", "INSR", "TECH", "MINE")},
        "VON": {t: {SHORT, PUT} for t in ("BANK", "INSR", "TECH", "MINE")},
        "VIK": {t: {DEBIT, CREDIT} for t in ("BANK", "INSR", "TECH", "MINE", "ADR", "LAND", "SPY", "XLE", "EWZ", "BIL", "GLD", "ARKK", "SH", "TQQQ", "SQQQ", "UVXY")},
        "VINCE": {"BANK": {BUY}, "TECH": {BUY}},
        "VIRGIL": {t: {BUY, DEBIT} for t in ("SPY", "XLE", "EWZ", "SH")},
        "VERA": {t: {BUY, DEBIT} for t in ("SPY", "SH", "BIL")},
    }

    def test_the_whole_table(self):
        self.assertEqual(set(self.MAY), set(ft.TRADERS))
        for who, may in self.MAY.items():
            f = fs.RULES[who]["field"]
            for t, u in self.ROWS.items():
                got = {how for how in (BUY, SHORT, CALL, PUT, DEBIT, CREDIT) if not fb.outside(f, t, u, how)}
                self.assertEqual(got, may.get(t, set()), f"{who} {t}")

    def test_every_book_is_open_to_everyone(self):
        for who in ft.TRADERS:
            self.assertEqual((fs.RULES[who]["books"], fs.RULES[who]["field"]["books"]), ("all", None), who)
            t = next(t for t in self.MAY[who])
            how = next(iter(self.MAY[who][t]))
            for b in ("TRAPP2", "TRAPP2-1", "TRAPP2-2", "TRAPP2-3", "TRAPP2-4", "TRAPP2-5", "TRAPP2-6"):      # a book split off later is open too
                self.assertNotIn("closed", str(fb.outside(fs.RULES[who]["field"], t, dict(self.ROWS[t], repo=b), how)), f"{who} {b}")
            self.assertIn("closed to the traders", fb.outside(dict(fs.RULES[who]["field"], books=["TRAPP2"]), t, dict(self.ROWS[t], repo="TRAPP2-4"), how))

    def test_books_can_be_closed_with_a_list_and_nothing_else_is_read_as_all(self):
        d = json.loads(ft.MANDATES.read_text())
        for value, ok in ((["TRAPP2", "TRAPP2-2"], True), ("all", True), ([], False), ("TRAPP2", False), (None, False)):
            d["shared"]["books"]["value"] = value
            with tempfile.TemporaryDirectory() as td:
                p = Path(td) / "m.json"
                p.write_text(json.dumps(d))
                good, bad = ft.load_mandates(p)
            self.assertEqual((len(good), len(bad)), (10, 0) if ok else (0, 10), value)

    def test_the_engine_refuses_and_writes_it_down(self):
        m = fs.scene([fs.row("TECH", 50.0), fs.row("ADR", 50.0, country="Brazil"), fs.etf("SPY", 700.0)])
        b = fs.book(m, "VIO")
        self.assertIsNone(b.buy("ADR", m.quote("ADR"), 5000, "x"))
        self.assertIsNone(b.buy("SPY", m.quote("SPY"), 5000, "x"))
        self.assertIsNone(b.short("TECH", m.quote("TECH"), 5000, "x"))
        self.assertIsNotNone(b.buy("TECH", m.quote("TECH"), 5000, "x"))
        d = b.finish()
        self.assertEqual([(x["ticker"], x["what"]) for x in d["refused"]], [("ADR", "buy shares"), ("SPY", "buy shares"), ("TECH", "short shares")])
        self.assertEqual([k for k, _, _ in b.said], ["limit"] * 3)
        self.assertEqual((len(b.trades), b.cash), (1, 95000.0))

    def test_a_field_that_says_nothing_allows_nothing(self):
        for f in ({}, None, {"may": [BUY]}, {"may": [BUY], "kinds": ["fund"]}):
            self.assertTrue(fb.outside(f, "SPY", self.ROWS["SPY"], BUY), f)

    def test_a_rules_file_with_a_broken_field_stops_that_trader(self):
        d = json.loads(ft.MANDATES.read_text())
        for change, word in ((lambda f: f.update(may=["buy anything"]), "may"), (lambda f: f.update(kinds=["everything"]), "kinds"), (lambda f: f.pop("country"), "country"), (lambda f: f.clear(), "field")):
            e = json.loads(json.dumps(d))
            change(e["traders"]["VIO"]["field"]["value"])
            with tempfile.TemporaryDirectory() as td:
                p = Path(td) / "m.json"
                p.write_text(json.dumps(e))
                good, bad = ft.load_mandates(p)
            self.assertEqual((set(ft.TRADERS) - set(good), list(bad)), ({"VIO"}, ["VIO"]))
            self.assertIn(word, bad["VIO"][0])


class Shorts(unittest.TestCase):
    def test_a_short_earns_when_it_falls_and_the_money_adds_up(self):
        m = fs.scene([fs.row("AAA", 50.0)])
        b = fs.book(m, "VON")
        t = b.short("AAA", m.quote("AAA"), 4000, "two signs")
        self.assertEqual((t["direction"], t["shares"], t["notional"], b.cash, b.value), ("short", 80.0, 4000.0, 96000.0, 100000.0))
        fs.move(m, AAA=45.0)
        b.mark()
        self.assertEqual((t["pnl"], t["returnPct"], t["movePct"], t["bestMovePct"], b.value), (400.0, 10.0, 10.0, 10.0, 100400.0))
        fs.move(m, AAA=56.0)
        b.mark()
        self.assertEqual((t["pnl"], t["returnPct"], t["bestMovePct"]), (-480.0, -12.0, 10.0))
        got = b.trim(t, 40, "half")
        self.assertEqual((got, t["shares"], t["pnl"]), (round(-6 * 40 - 56 * 40 * 0.0005, 2), 40.0, -240.0))
        r = b.sell(t, "stop")
        self.assertEqual((t["status"], t["won"], r), ("closed", False, round(got - 6 * 40 - 2.0 - 56 * 40 * 0.0005, 2)))
        self.assertEqual((b.cash, b.value), (b.bankroll, round(100000 + r, 2)))

    def test_only_what_val_could_short(self):
        for kw, word in (({"price": 9.0}, "price"), ({"marketcapUSD": 1.5e9}, "market cap"), ({"dv20USD": 5e6}, "traded a day"), ({"shortPctSO": 0.2}, "crowded")):
            m = fs.scene([fs.row("AAA", **dict({"price": 50.0}, **kw))])
            b = fs.book(m, "VON")
            self.assertIsNone(b.short("AAA", m.quote("AAA"), 4000, "x"))
            self.assertIn(word, b.said[0][2])
        m = fs.scene([fs.row("AAA", 50.0, shortPctSO=0.09)], covering=True)
        self.assertIsNone(fs.book(m, "VON").short("AAA", m.quote("AAA"), 4000, "x"))                  # 9 % short is crowded while shorts are being covered


class Options(unittest.TestCase):
    def setUp(self):
        self.m = fs.scene([fs.row("AAA", 100.0)])
        self.c = fs.chain(100.0)
        self.m.chain = lambda t: self.c

    def test_a_bought_put_can_only_lose_what_it_cost(self):
        b = fs.book(self.m, "VITO")
        k, _ = tb.pick_contract(self.c, "short", "short", self.m.date)
        t = b.buy_option("AAA", self.m.quote("AAA"), k, 1000, "x")
        self.assertEqual((t["optionStructure"], t["direction"], t["notional"], t["maxLoss"], b.cash), ("long_put", "short", t["optionContracts"] * k["ask"] * 100, t["notional"], round(100000 - t["notional"], 2)))
        self.assertLessEqual(t["notional"], 1000)
        self.c = fs.chain(90.0)
        fs.move(self.m, AAA=90.0)
        b.mark()
        self.assertGreater(t["pnl"], 0)
        self.assertEqual((t["movePct"], t["optionMarkSource"][:5]), (10.0, "chain"))
        r = b.sell(t, "target")
        bid = next(o["bid"] for e in self.c["expiries"] if e["expiry"] == t["optionExpiry"] for o in e["puts"] if o["strike"] == t["optionStrike"])
        self.assertAlmostEqual(r, (bid - k["ask"]) * 100 * t["optionContracts"] - 1.3 * t["optionContracts"], places=2)

    def test_no_contract_when_one_costs_more_than_the_budget(self):
        b = fs.book(self.m, "VITO")
        k, _ = tb.pick_contract(self.c, "long", "short", self.m.date)
        self.assertIsNone(b.buy_option("AAA", self.m.quote("AAA"), k, k["ask"] * 100 - 1, "x"))
        self.assertEqual(b.trades, [])

    def test_a_chain_from_another_session_an_hour_ago_or_another_price_opens_nothing(self):
        self.assertEqual(self.m.live_chain("AAA", 100.0)[1], "")
        for c, word in ((fs.chain(100.0, hh=16, mm=20), "45 minutes old"), (fs.chain(100.0, day="2026-12-29"), "earlier session"), (fs.chain(110.0), "doesn't match")):
            self.c = c
            got, why = self.m.live_chain("AAA", 100.0)
            self.assertIsNone(got)
            self.assertIn(word, why)
        self.m.chain = lambda t: None
        self.assertIn("no option chain", self.m.live_chain("AAA", 100.0)[1])

    def test_a_sold_spread_puts_up_the_most_it_can_lose(self):
        m = self.m
        b = fs.book(m, "VIK")
        sp = {"structure": "bull_put_credit", "type": "put", "expiry": self.c["expiries"][1]["expiry"], "net": -1.0, "maxLoss": 4.0, "maxGain": 1.0, "width": 5.0, "breakeven": 94.0, "credit": True,
              "legs": [{"type": "put", "side": "long", "strike": 90.0, "price": 1.0, "mid": 0.98, "iv": 0.4}, {"type": "put", "side": "short", "strike": 95.0, "price": 2.0, "mid": 2.02, "iv": 0.4}]}
        t = b.buy_spread("AAA", m.quote("AAA"), sp, 3, "sold")
        self.assertEqual((t["notional"], t["maxLoss"], b.cash, t["direction"], t["optionStrike"]), (1200.0, 1200.0, 98800.0, "long", 95.0))
        b.mark()
        self.assertLess(abs(t["pnl"]), 900)
        self.assertIsNone(b.buy_spread("AAA", m.quote("AAA"), dict(sp, maxLoss=2000.0), 1, "x"))       # more than the cash

    def test_an_option_stop_needs_two_quotes(self):
        b = fs.book(self.m, "VITO")
        k, _ = tb.pick_contract(self.c, "long", "short", self.m.date)
        t = b.buy_option("AAA", self.m.quote("AAA"), k, 1000, "x")
        stop = lambda v: "option-stop" if v < 0.5 * t["optionPremium"] else None
        self.assertIsNone(b.option_exit(t, stop))
        self.c = fs.chain(100.0, iv=0.05)                                                             # one bad quote: the model at the live price doesn't agree
        self.assertIsNone(b.option_exit(t, stop))
        self.assertIn("stopPending", t)
        self.assertIsNone(b.option_exit(t, stop))
        fs.move(self.m, mm=35)
        self.c = fs.chain(100.0, iv=0.05, mm=30)                                                      # a newer quote says the same: it fires
        self.assertEqual(b.option_exit(t, stop), "option-stop")


class Limits(unittest.TestCase):
    def test_a_pause_that_holds_until_collin_lifts_it(self):
        m = fs.scene([fs.row("AAA", 50.0)])
        b = fs.book(m, "VITO")
        t = b.buy("AAA", m.quote("AAA"), 10000, "x")
        t["shares"], t["notional"] = 2000.0, 100000.0
        fs.move(m, AAA=42.0)                                                                          # -16 %
        b.mark()
        b.finish()
        self.assertEqual((b.state["pausedOn"], len(b.doc["reviews"])), ("2026-12-30", 1))
        self.assertIn("until Collin lifts the pause", b.doc["reviews"][0]["text"][0])
        fs.move(m, day="2027-01-05", AAA=51.0)                                                        # all of it back
        b = fs.later(b, m, "VITO")
        b.mark()
        self.assertIn("until Collin lifts the pause", b.halted())
        R = fs.rules("VITO", highFrom="2027-01-05")
        self.assertEqual(fs.later(b, m, "VITO", R).halted(), "")

    def test_the_gate_cuts_or_stops_and_the_trade_is_the_size_it_leaves(self):
        m = fs.scene([fs.row("AAA", 50.0)], gate=lambda book, tk, u, dollars, x: (dollars / 2, "half"))
        b = fs.book(m, "VIO")
        self.assertEqual(b.buy("AAA", m.quote("AAA"), 5000, "x")["notional"], 2500.0)
        m.gate = lambda *a: (0.0, "none today")
        self.assertIsNone(b.buy("AAA", m.quote("AAA"), 5000, "x"))
        self.assertEqual([x[2] for x in b.said], ["half", "none today"])


class CompaniesThatChange(unittest.TestCase):
    """z371's record of companies bought, merged, renamed and delisted, for every kind of trade the traders can make."""

    def events(self, *evs, pending=()):
        by = {}
        for e in evs:
            by.setdefault(e["symbol"], {"events": []})["events"].append(dict({"date": "2026-12-29", "name": f"{e['symbol']} Corp."}, **e))
        return ce.Events({"schema": ce.SCHEMA, "asOf": "2026-12-30T12:00:00Z", "symbols": by, "pending": list(pending)}, fs.DAY)

    def test_no_kind_of_new_trade_in_a_ticker_its_company_left(self):
        m = fs.scene([fs.row("GONE", 50.0), fs.row("LIVE", 50.0)], company=self.events({"symbol": "GONE", "type": "acquired", "by": "Buyer Inc."}), chain=lambda t: fs.chain(50.0))
        c = fs.chain(50.0)
        call, put = tb.pick_contract(c, "long", "short", m.date)[0], tb.pick_contract(c, "short", "short", m.date)[0]
        legs = lambda credit: {"structure": "bull_put_credit" if credit else "bear_put_debit", "type": "put", "credit": credit, "expiry": "2027-01-29", "net": -1.0 if credit else 2.0, "width": 5.0,
                               "maxLoss": 4.0 if credit else 2.0, "maxGain": 1.0 if credit else 3.0, "breakeven": 48.0, "legs": [{"side": "long", "type": "put", "strike": 45.0 if credit else 50.0, "price": 1.0, "mid": 1.0},
                                                                                                         {"side": "short", "type": "put", "strike": 50.0 if credit else 45.0, "price": 2.0, "mid": 2.0}]}
        for tk, made in (("GONE", False), ("LIVE", True)):
            b = fs.book(m, "VITO")
            b.field = None                                                                            # only the record speaks here
            u = m.quote(tk)
            for go in (lambda: b.buy(tk, u, 2000, "x"), lambda: b.short(tk, u, 2000, "x"), lambda: b.buy_option(tk, u, call, 900, "x"), lambda: b.buy_option(tk, u, put, 900, "x"),
                       lambda: b.buy_spread(tk, u, legs(True), 1, "x"), lambda: b.buy_spread(tk, u, legs(False), 1, "x")):
                self.assertEqual(go() is not None, made, tk)
            self.assertEqual(len(b.trades), 6 if made else 0)
            self.assertEqual([x[2] for x in b.said], [] if made else ["not opened - GONE Corp. was bought by Buyer Inc. on 2026-12-29"] * 6)

    def test_such_a_name_and_one_being_bought_are_never_picked(self):
        m = fs.scene([fs.row(t, 50.0) for t in ("GONE", "DEAL", "LIVE")], company=self.events({"symbol": "GONE", "type": "delisted"}, pending=[{"symbol": "DEAL", "by": "Buyer Inc.", "cash": 52.0}]))
        R = fs.rules("VON")
        for f in (fr.quote_guard, fr.guards):
            self.assertIn("stopped trading", f("GONE", m.quote("GONE"), m, R))
            self.assertEqual(f("DEAL", m.quote("DEAL"), m, R), "Buyer Inc. is buying it: its price follows that deal")
            self.assertIsNone(f("LIVE", m.quote("LIVE"), m, R))
        m.company = None                                                                              # the record can't be read: as before
        self.assertIsNone(fr.quote_guard("GONE", m.quote("GONE"), m, R))

    def test_a_short_and_a_bought_put_are_settled_when_the_company_is_bought_for_cash(self):
        m = fs.scene([fs.row("OLDC", 50.0)], chain=lambda t: fs.chain(50.0))
        b = fs.book(m, "VON")
        s = b.short("OLDC", m.quote("OLDC"), 3000, "x")
        p = b.buy_option("OLDC", m.quote("OLDC"), tb.pick_contract(fs.chain(50.0), "short", "short", m.date)[0], 900, "x")
        paid, strike, n = p["notional"], p["optionStrike"], p["optionContracts"]
        b.finish()
        fs.move(m, day="2027-01-04", OLDC=54.8)
        m.company = self.events({"symbol": "OLDC", "type": "acquired", "by": "Buyer Inc.", "date": "2027-01-04", "deal": {"cash": 55.0, "basis": "filing", "source": "8-K"}})
        b = fs.later(b, m, "VON")
        b.settle()
        s, p = b.trades
        self.assertEqual((s["status"], s["exitReason"], s["exitPrice"], s["pnl"]), ("closed", "bought out", 55.0, round(-5.0 * s["sharesAtExit"] - s["fees"], 2)))
        self.assertEqual((p["status"], p["optionExit"]), ("closed", max(0.0, strike - 55.0)))
        self.assertEqual(p["pnl"], round(-paid - tb.OPT_FEE * n * 2, 2))
        self.assertEqual((len(b.closed), b.cash, b.value), (2, round(100000 + s["pnl"] + p["pnl"], 2), round(100000 + s["pnl"] + p["pnl"], 2)))

    def test_what_cannot_be_settled_is_held_still_whatever_it_is(self):
        m = fs.scene([fs.row("DEAD", 50.0)], chain=lambda t: fs.chain(50.0))
        b = fs.book(m, "VON")
        s = b.short("DEAD", m.quote("DEAD"), 3000, "x")
        p = b.buy_option("DEAD", m.quote("DEAD"), tb.pick_contract(fs.chain(50.0), "short", "short", m.date)[0], 900, "x")
        fs.move(m, day="2027-01-04", DEAD=90.0)                                                       # a price that isn't theirs any more
        m.company = self.events({"symbol": "DEAD", "type": "delisted", "date": "2027-01-04"})
        b = fs.later(b, m, "VON")
        b.settle()
        self.assertEqual(b.mark(), {s["id"], p["id"]})
        self.assertEqual([(t["status"], t["pnl"]) for t in b.trades], [("open", 0), ("open", 0)])
        for t in b.trades:
            self.assertIsNone(b.sell(t, "stop"))
        import trader_von
        trader_von.run(b, m, fs.rules("VON"), on=False)                                               # 80 % against the short: his stop doesn't act on that price
        self.assertEqual([t["status"] for t in b.trades], ["open", "open"])

    def test_what_a_merger_turned_into_something_else_is_sold_and_the_same_field_is_kept(self):
        bank = dict(sector="Financial Services", industry="Banks - Regional")
        m = fs.scene([fs.row("OLDB", 40.0, **bank), fs.row("OLDK", 40.0, **bank), fs.row("REGB", 80.0, **bank), fs.row("BIGB", 80.0, sector="Financial Services", industry="Banks - Diversified"),
                      fs.row("FRGN", 80.0, country="Canada", **bank)])
        b = fs.book(m, "VINCE")
        for tk in ("OLDB", "OLDK"):
            self.assertIsNotNone(b.buy(tk, m.quote(tk), 2000, "x"))
        b.finish()
        for to in ("BIGB", "FRGN"):
            doc = json.loads(json.dumps(b.doc))
            fs.move(m, day="2027-01-04")
            deal = lambda s, t: {"symbol": s, "type": "acquired", "byTicker": t, "by": t, "date": "2027-01-04", "deal": {"ratio": 0.5, "basis": "filing", "source": "8-K"}}
            m.company, m.company_price = self.events(deal("OLDB", to), deal("OLDK", "REGB")), lambda t, d=None: 80.0
            c = fs.book(m, "VINCE", doc=doc)
            quotes, m.fresh = m.fresh, {}                                                             # the market is shut: it becomes the buyer's shares, and nothing is sold
            c.settle()
            self.assertEqual([(t["ticker"], t["shares"], t["status"]) for t in c.trades], [(to, 25.0, "open"), ("REGB", 25.0, "open")])
            m.fresh = quotes
            c.settle()
            self.assertEqual([(t["ticker"], t["status"], t["exitReason"]) for t in c.trades], [(to, "closed", "not his field"), ("REGB", "open", "open")])
            self.assertIn(f"OLDB became {to}: ", c.trades[0]["exitNote"])
            self.assertEqual(c.cash, round(100000 - 2000 + c.trades[0]["pnl"], 2))
        d = fs.book(m, "VINCE", doc=json.loads(json.dumps(b.doc)))
        d.field = None                                                                                # no field to hold it against
        d.settle()
        self.assertEqual([t["status"] for t in d.trades], ["open", "open"])


class Watch(unittest.TestCase):
    def test_the_chains_the_traders_hold_and_wait_for(self):
        with tempfile.TemporaryDirectory() as d:
            books = Path(d) / "books"
            books.mkdir()
            (books / "VIK.json").write_text(json.dumps({"trades": [{"ticker": "AAA", "status": "open", "instrument": "option"}, {"ticker": "OLD", "status": "closed", "instrument": "option"},
                                                                   {"ticker": "STK", "status": "open", "instrument": "shares"}], "watch": ["BBB", "AAA"]}))
            (books / "VON.json").write_text(json.dumps({"trades": [], "watch": ["BBB"]}))
            (books / "VITO.json").write_text(json.dumps({"trades": [{"ticker": "CCC", "status": "open", "instrument": "option"}], "watch": ["ZZZ"]}))
            p, m = Path(d) / "watch.json", fs.scene([])
            ft.write_watch(p, books, ["VIK", "VON"], m)                                               # VITO is off: his held chain is still marked, his wishes are not
            doc = json.loads(p.read_text())
            self.assertEqual(doc["tickers"], {"CCC": ["VITO"], "AAA": ["VIK"], "BBB": ["VIK", "VON"]})
            at = p.stat().st_mtime_ns
            fs.move(m, mm=35)
            ft.write_watch(p, books, ["VIK", "VON"], m)
            self.assertEqual(p.stat().st_mtime_ns, at)                                                # nothing changed: the file isn't touched


if __name__ == "__main__":
    unittest.main()
