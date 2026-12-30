# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_vera.py
#  z366 - VERA and the floor added up (config/floor/mandates.json, approved 12-26): how the books are summed, her limits on every
#  other trader's new trades, that VAL is counted and not held back, when she hedges and with what, and when the hedges go.
#  Run: python -m unittest discover -s tests
# ============================================================
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "pipeline"), str(ROOT / "tests")]
import floor_book as fb  # noqa: E402
import floor_risk as fr  # noqa: E402
import floor_scene as fs  # noqa: E402
import floor_traders as ft  # noqa: E402
import trader_vera as tv  # noqa: E402

R = fs.RULES["VERA"]
POS = lambda tk, dollars, px=100.0, **kw: dict({"id": f"{tk}-1", "ticker": tk, "status": "open", "instrument": "shares", "direction": "long", "shares": dollars / px, "entryPrice": px, "notional": dollars,
                                                "pnl": 0.0, "entryDate": "2026-12-01"}, **kw)


def val(trades=(), curve=((("2026-12-29"), 100000.0),), start=100000.0):
    return {"startingBankroll": start, "bankroll": start, "trades": list(trades), "transactions": [], "equityCurve": [{"date": d, "value": v} for d, v in curve]}


def world(extra=(), betas=None, **kw):
    rows = [fs.row("AAA", 100.0, sector="Energy"), fs.row("BBB", 100.0, sector="Energy"), fs.row("CCC", 100.0, sector="Technology"), fs.etf("SPY", 700.0), fs.etf("XLE", 90.0),
            fs.etf("SH", 36.0, name="ProShares Short S&P500"), fs.etf("BIL", 91.0), fs.etf("SHY", 81.0), fs.row("GC=F", 4000.0, assetClass="Future", country="")] + list(extra)
    b = dict({"SPY": 1.0, "SH": -1.0, "BIL": 0.0, "SHY": 0.0, "AAA": 1.0, "BBB": 1.0, "CCC": 1.0}, **(betas or {}))
    return fs.scene(rows, {"data/derived/market.json": {"date": "2026-12-29", "tickers": {t: {"d": "2026-12-29", "b1": [v, 252, 0.5]} for t, v in b.items()}}}, **kw)


def floor(m, books=(), v=None, R=R, since=None):
    """Books by trader: {trader: [positions]}; each $100,000 to begin with."""
    out = {}
    for t, trades in dict(books).items():
        out[t] = fb.Book(t, m, {"trader": t, "startingMoney": 100000.0, "trades": trades, "equityCurve": [{"date": "2026-12-29", "value": 100000.0}]})
    m.floor = fr.Floor(m, out, v, R, since)
    return m.floor


class AddedUp(unittest.TestCase):
    def test_every_book_with_vals(self):
        m = world()
        f = floor(m, {"VIO": [POS("AAA", 5000)], "VON": [POS("AAA", 4000, direction="short", id="x")]}, val([POS("AAA", 3000), POS("CCC", 2000)]))
        self.assertEqual((f.money, f.company("AAA"), f.sector("Energy"), f.sector("Technology")), (300000.0, 12000.0, 4000.0, 2000.0))
        self.assertAlmostEqual(f.lean(), 6000 / 300000)

    def test_a_sector_fund_counts_in_its_sector_and_an_option_at_the_most_it_can_lose(self):
        m = world()
        f = floor(m, {"VAN": [POS("XLE", 9000, 90.0)], "VIK": [dict(POS("AAA", 450), instrument="option", maxLoss=450.0, optionLegs=[], direction="short", shares=0)]})
        self.assertEqual((f.sector("Energy"), f.company("AAA"), f.company("XLE")), (8550.0, 450.0, 9000.0))

    def test_how_hard_it_moves_with_the_market(self):
        m = world(betas={"AAA": 1.9, "TLT": 0.05}, extra=[fs.row("NEW", 100.0), fs.etf("TLT", 80.0), fs.etf("TQQQ", 80.0, name="ProShares UltraPro QQQ")])
        f = floor(m)
        b = lambda t: round(f.beta(t, m.universe[t]), 4)
        self.assertEqual((b("AAA"), b("NEW"), b("TLT"), b("TQQQ"), b("SH"), b("GC=F")), (1.6, 1.0, 0.05, 3.0, -1.0, 0.0))      # a stock's is pulled a third of the way to 1

    def test_an_option_moves_like_its_delta(self):
        t = {"instrument": "option", "optionType": "call", "optionStrike": 100.0, "optionExpiry": "2027-02-12", "optionIV": 0.3, "optionContracts": 2}
        d = fr.option_delta(t, 100.0, fs.DAY)
        self.assertTrue(105 < d < 125, d)
        self.assertGreater(fr.option_delta(dict(t, optionStrike=60.0), 100.0, fs.DAY), 195)
        sp = {"instrument": "option", "optionExpiry": "2027-02-12", "optionContracts": 1, "optionLegs": [{"type": "put", "strike": 100.0, "side": "long", "iv": 0.3}, {"type": "put", "strike": 90.0, "side": "short", "iv": 0.3}]}
        self.assertTrue(-40 < fr.option_delta(sp, 100.0, fs.DAY) < -20)
        self.assertEqual(fr.option_delta({"optionDelta": 0.4, "optionContracts": 1}, 100.0, fs.DAY), 40.0)      # nothing to price: the delta at the entry

    def test_the_floors_day_and_its_curve_leave_out_a_book_that_is_new(self):
        """Switching a trader on brings $100,000; that is no gain."""
        m = world()
        f = floor(m, {"VIO": []}, val(curve=(("2026-12-23", 120000.0), ("2026-12-28", 100000.0), ("2026-12-29", 101000.0))))
        f.books["VIO"].doc["equityCurve"] = []
        self.assertEqual(round(f.day_change(), 6), round(100000 / 101000 - 1, 6))
        ix = dict(f.index())
        self.assertEqual({d: round(v, 4) for d, v in ix.items()}, {"2026-12-23": 1.0, "2026-12-28": 0.8333, "2026-12-29": 0.8417, "2026-12-30": 0.8333})
        self.assertEqual(round(fr.Floor(m, f.books, f.val, R, "2026-12-29").drawdown(), 4), 0.0099)    # counted from the day she was switched on
        self.assertEqual(round(f.drawdown(), 4), 0.1667)


class Gate(unittest.TestCase):
    def ask(self, f, tk="AAA", dollars=5000, who="VIO", sign=1):
        return f.gate(fb.Book(who, f.m), tk, f.m.universe[tk], dollars, sign * dollars)

    def test_nothing_in_the_way(self):
        self.assertEqual(self.ask(floor(world(), {"VIO": []}, val())), (5000, None))

    def test_three_percent_in_one_company(self):
        f = floor(world(), {"VIO": [POS("AAA", 3000)]}, val([POS("AAA", 1000)]))                        # 3 % of $200,000 is $6,000
        got, why = self.ask(f)
        self.assertEqual(got, 2000.0)
        self.assertIn("one company is at most 3 %", why)
        self.assertEqual(self.ask(floor(world(), {"VIO": [POS("AAA", 6000)]}, val()))[0], 0.0)
        self.assertEqual(self.ask(floor(world(), {"VIO": []}, val()), "SPY", 50000), (50000, None))     # a fund is not a company
        self.assertEqual(f.stops[0]["trader"], "VIO")

    def test_twenty_percent_net_in_one_sector(self):
        f = floor(world(), {"VIO": [POS("BBB", 36000)]}, val())                                         # 20 % of $200,000 is $40,000
        self.assertEqual(self.ask(f, dollars=5500)[0], 4000.0)
        self.assertEqual(self.ask(f, dollars=5500, sign=-1), (5500, None))                              # a short in it brings the floor back
        self.assertEqual(self.ask(f, "CCC"), (5000, None))

    def test_a_two_percent_down_day(self):
        f = floor(world(), {}, val(curve=(("2026-12-29", 102100.0),)))
        got, why = self.ask(f)
        self.assertEqual(got, 0.0)
        self.assertIn("no new trades for anyone until the next session", why)
        self.assertEqual(self.ask(floor(world(), {}, val(curve=(("2026-12-29", 101900.0),))), dollars=3000), (3000, None))

    def test_half_size_ten_percent_below_the_floors_high(self):
        f = floor(world(), {}, val(curve=(("2026-12-21", 111500.0), ("2026-12-29", 100100.0))))
        got, why = self.ask(f)
        self.assertEqual(got, 2500.0)
        self.assertIn("half size", why)

    def test_collin_can_overrule_her_for_a_day_and_her_own_hedges_are_not_asked(self):
        bad = val(curve=(("2026-12-29", 110000.0),))
        self.assertEqual(self.ask(floor(world(), {}, bad, dict(R, overruled="2026-12-30"))), (5000, None))
        self.assertEqual(self.ask(floor(world(), {}, bad, dict(R, overruled="2026-12-29")))[0], 0.0)
        self.assertEqual(self.ask(floor(world(), {}, bad), "SH", who="VERA"), (5000, None))


class Runner(unittest.TestCase):
    """floor_traders.run() with VERA among them."""

    def go(self, m, folder, on=("VERA", "VIO"), R=None):
        return ft.run(m, "session", folder, roster=[{"id": t, "trading": True} for t in on])

    def vio_world(self, v):
        m = world(val=lambda: v)
        m.docs.update({"data/derived/fundamentals.json": {"tickers": {"AAA": {"end": "2026-09-30", "t": {"fcf": 5e8, "ni": 2e8, "oi": 3e8}, "use": {}, "q": []}}},
                       "data/fin/AAA.json": {"incomeQuarterly": [{"date": d, "weightedAverageShsOut": s} for d, s in (("2026-09-30", 96e6), ("2025-09-30", 100e6))]}, "data/sec/AAA.json": {}})
        m.multiples, m.sector_mid, m.management = lambda u: {"pe": 10.0} if u["ticker"] == "AAA" else {}, lambda s: {"pe": 20.0}, lambda t: [62, "steady", 20]
        return m

    def test_her_limits_are_there_before_the_first_trade_and_she_writes_down_what_she_stopped(self):
        v = val([POS("AAA", 5000)])
        with tempfile.TemporaryDirectory() as d:
            self.go(self.vio_world(v), d)
            vio, vera = (json.loads((Path(d) / f"{t}.json").read_text()) for t in ("VIO", "VERA"))
        self.assertEqual(vio["trades"][0]["notional"], 4000.0)                                          # 3 % of $300,000, less VAL's $5,000
        self.assertEqual([(x["trader"], x["ticker"], x["asked"], x["left"]) for x in vera["stops"]], [("VIO", "AAA", 5000, 4000)])
        self.assertEqual((vera["floor"]["books"], vera["floor"]["companiesPct"]), (3, {"AAA": 3.0}))
        self.assertEqual(v["trades"], [POS("AAA", 5000)])                                                # VAL's journal is read, never written

    def test_off_there_are_no_limits(self):
        with tempfile.TemporaryDirectory() as d:
            self.go(self.vio_world(val([POS("AAA", 5000)])), d, on=("VIO",))
            self.assertEqual(json.loads((Path(d) / "VIO.json").read_text())["trades"][0]["notional"], 5000.0)
            self.assertFalse((Path(d) / "VERA.json").exists())

    def test_a_floor_that_cannot_be_added_up_lets_nobody_trade(self):
        def broken():
            raise ValueError("no journal")
        m = self.vio_world(None)
        m.val = broken
        with tempfile.TemporaryDirectory() as d:
            self.go(m, d)
            self.assertEqual(json.loads((Path(d) / "VIO.json").read_text())["trades"], [])
            self.assertFalse((Path(d) / "VERA.json").exists())
        self.assertTrue(any("the floor can't be added up" in x for x in m.lines))


class Hedges(unittest.TestCase):
    def setup_floor(self, dollars, short=False, chain=True):
        """One book with `dollars` of SPY-like stock against $100,000 of VERA's: the floor's money is $200,000."""
        m = world()
        m.chain = (lambda t: fs.chain(700.0, day=m.date, hh=m.now.hour, mm=max(0, m.now.minute - 2), iv=0.16, step=5.0, days=(20, 50, 78, 108))) if chain else (lambda t: None)
        f = floor(m, {"VIO": [POS("AAA", dollars, direction="short" if short else "long")]})
        b = fs.book(m, "VERA")
        f.books["VERA"] = b
        return m, f, b

    def go(self, m, b, on=True):
        tv.run(b, m, R, on=on)
        return b

    def hedges(self, b):
        return [t for t in b.trades if t.get("role") == "hedge"]

    def test_inside_her_limits_the_money_is_in_t_bills(self):
        m, f, b = self.setup_floor(118000)                                                                # 59 % long
        self.go(m, b)
        self.assertEqual([(t["ticker"], round(t["notional"])) for t in b.trades], [("BIL", 88000)])

    def test_over_sixty_percent_a_put_spread_that_risks_two_percent_at_most(self):
        m, f, b = self.setup_floor(150000)
        self.assertAlmostEqual(f.lean(), 0.75)
        self.go(m, b)
        h = self.hedges(b)
        self.assertEqual((len(h), h[0]["ticker"], h[0]["optionStructure"], h[0]["direction"]), (1, "SPY", "bear_put_debit", "short"))
        self.assertLessEqual(h[0]["maxLoss"], 2000)
        self.assertLess(f.lean(), 0.75)
        for i in range(12):                                                                              # one a pass, ten percent in all
            self.go(fs.move(m, hh=17 + (35 + 10 * i) // 60, mm=(35 + 10 * i) % 60), b)
        self.assertLessEqual(sum(tv.at_risk(t, R) for t in self.hedges(b)), 0.1 * b.value + 1)
        self.assertGreaterEqual(b.cash, 0)

    def test_without_a_chain_the_inverse_fund_with_a_stop(self):
        m, f, b = self.setup_floor(150000, chain=False)
        self.go(m, b)
        h = self.hedges(b)[0]
        self.assertEqual((h["ticker"], h["notional"], h["stopPrice"]), ("SH", 20000.0, 32.4))             # 10 % against loses 2 % of her book
        self.assertAlmostEqual(f.lean(), 0.65, places=3)
        self.go(fs.move(m, mm=35), b)
        self.assertEqual(len(self.hedges(b)), 2)
        self.assertAlmostEqual(f.lean(), 0.55, places=2)
        self.go(fs.move(m, hh=18), b)
        self.assertEqual(len(self.hedges(b)), 2)                                                          # under 60: enough
        fs.move(m, hh=18, mm=35, SH=32.3)
        self.go(m, b)
        self.assertEqual({t["exitReason"] for t in self.hedges(b) if t["status"] == "closed"}, {"stop"})

    def test_a_floor_that_leans_short_is_hedged_the_other_way(self):
        m, f, b = self.setup_floor(150000, short=True, chain=False)
        self.go(m, b)
        self.assertEqual(self.hedges(b)[0]["ticker"], "SPY")
        m, f, b = self.setup_floor(150000, short=True)
        self.go(m, b)
        self.assertEqual(self.hedges(b)[0]["optionStructure"], "bull_call_debit")

    def test_the_hedges_go_when_the_floor_without_them_leans_under_fifty(self):
        m, f, b = self.setup_floor(150000, chain=False)
        self.go(m, b)
        t = f.books["VIO"].trades[0]
        t["shares"], t["notional"] = 1010.0, 101000.0                                                     # 50.5 %
        self.go(fs.move(m, mm=35), b)
        self.assertEqual(self.hedges(b)[0]["status"], "open")
        t["shares"], t["notional"] = 990.0, 99000.0
        self.go(fs.move(m, hh=18), b, on=False)                                                           # also when she is switched off
        self.assertEqual((self.hedges(b)[0]["status"], self.hedges(b)[0]["exitReason"]), ("closed", "back-inside"))

    def test_a_spread_a_week_before_its_expiry(self):
        m, f, b = self.setup_floor(150000)
        self.go(m, b)
        x = self.hedges(b)[0]
        fs.move(m, day="2027-02-10")
        self.go(m, b, on=False)
        self.assertEqual(x["status"], "open" if x["optionExpiry"] > "2027-02-17" else "closed")
        x["optionExpiry"] = "2027-02-17"
        self.go(m, b, on=False)
        self.assertEqual(x["exitReason"], "expiry")

    def test_she_never_touches_another_traders_book(self):
        m, f, b = self.setup_floor(150000)
        before = json.dumps(f.books["VIO"].doc)
        self.go(m, b)
        self.assertEqual(json.dumps(f.books["VIO"].doc), before)


if __name__ == "__main__":
    unittest.main()
