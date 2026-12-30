# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_vito.py
#  z366 - VITO's rules, one by one (config/floor/mandates.json, approved 12-26): what a fast mover is, a put instead of a short, a
#  call instead of shares before a report, the sizes and totals, the three ways out, and the pause only Collin lifts.
#  Run: python -m unittest discover -s tests
# ============================================================
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "pipeline"), str(ROOT / "tests")]
import floor_pass as fp  # noqa: E402
import floor_scene as fs  # noqa: E402
import trader_vito as tv  # noqa: E402

R = fs.RULES["VITO"]
UP, DOWN = fs.path((60, 100.0), (22, 100.0), (1, 112.0)), fs.path((60, 100.0), (22, 100.0), (1, 88.0))


def world(price=112.0, hist=UP, n=1, **row):
    rows = [fs.row(f"A{i}", price, **dict({"closeYest": hist[-1][1], "dv20USD": 9e7, "sector": f"S{i}"}, **row)) for i in range(n)]
    return fs.scene(rows, hist={r["ticker"]: hist for r in rows})


def go(m, b=None, on=True, R=R):
    b = b or fs.book(m, "VITO", R)
    tv.run(b, m, R, on=on)
    return b


class Movers(unittest.TestCase):
    def test_near_its_high_rising_above_its_average(self):
        t = go(world()).trades[0]
        self.assertEqual((t["instrument"], t["direction"], t["notional"], t["allocationPct"], t["stopPrice"]), ("shares", "long", 10000.0, 10.0, 105.28))
        for price, word in ((106.0, "5.4 % under its high"), (107.9, "8 % in a month is needed")):
            self.assertEqual(go(world(price)).trades, [], word)
        self.assertEqual(len(go(world(108.3)).trades), 1)
        self.assertEqual(go(world(100.0, fs.path((60, 130.0), (22, 90.0), (1, 100.0)))).trades, [])      # up 11 % in a month, but far under its high
        self.assertEqual(tv.signal(100.0, {"h52": 100, "l52": 50, "back": 90, "m50": 101}, R)[0], None)      # under its 50-day average

    def test_his_field(self):
        for kw in ({"dv20USD": 4.9e7}, {"country": "Canada"}, {"isetf": "true"}):
            self.assertEqual(go(world(**kw)).trades, [], kw)
        t = go(world(isetf="true", name="ProShares UltraPro QQQ", ticker="TQQQ")).trades
        self.assertEqual(len(t), 1)
        self.assertEqual(go(world(isetf="true", name="ProShares UltraPro Short QQQ", ticker="SQQQ")).trades, [])

    def test_a_history_that_does_not_belong_to_todays_price(self):
        """A split overnight, or another company's figures: the last close on file and the book's own previous close don't match."""
        self.assertEqual(go(world(56.0, fs.path((60, 100.0), (22, 100.0), (1, 112.0)), closeYest=56.0)).trades, [])
        m = world(56.0, fs.path((60, 100.0), (22, 100.0), (1, 112.0)), closeYest=56.0)
        m.chain = lambda t: fs.chain(56.0)
        self.assertEqual(go(m).trades, [])                                                             # half the price is not a fall to bet on

    def test_a_price_that_is_pinned_or_wilder_than_his_stop(self):
        flat = UP[:-6] + [(d, round(112.0 + 0.01 * i, 2)) for i, (d, _) in enumerate(UP[-6:])]
        b = go(world(112.05, flat))
        self.assertIn("a price that no longer moves", fs.look_of(b)["A0"])
        m = world()
        m.docs["data/derived/market.json"] = {"date": "2026-12-29", "tickers": {"A0": {"d": "2026-12-29", "px": 112.0, "n": 300, "h52": [112.0, "x"], "l52": [90.0, "x"], "m50": 104.0, "r": {"1m": 12.0}, "s20": 100.0}}}
        self.assertIn("it moves 6.3 % on an ordinary day", fs.look_of(go(m))["A0"])
        m.docs["data/derived/market.json"]["tickers"]["A0"]["s20"] = 60.0
        m.files = None
        self.assertEqual(len(go(m).trades), 1)

    def test_the_other_way_only_with_a_put(self):
        m = world(88.0, DOWN)
        b = go(m)
        self.assertEqual((b.trades, b.doc["watch"]), ([], ["A0"]))                                    # no chain read today: he asks for one
        m.chain = lambda t: fs.chain(88.0)
        go(m, b)
        t = b.trades[0]
        self.assertEqual((t["optionStructure"], t["direction"], b.doc["watch"]), ("long_put", "short", []))
        self.assertLessEqual(t["notional"], 500)
        self.assertGreaterEqual(t["optionExpiry"], "2027-01-20")                                      # past his ten sessions

    def test_a_call_when_a_report_falls_inside_his_ten_sessions(self):
        m = world()
        m.earnings = lambda t: {"next": {"date": "2027-01-12"}}
        m.chain = lambda t: fs.chain(112.0)
        t = go(m).trades[0]
        self.assertEqual((t["optionStructure"], t["optionExpiry"] >= "2027-01-17"), ("long_call", True))
        m.earnings = lambda t: {"next": {"date": "2027-02-12"}}
        self.assertEqual(go(m).trades[0]["instrument"], "shares")

    def test_options_three_percent_in_all_and_geared_funds_fifteen(self):
        m = world(88.0, DOWN, n=9)
        m.chain = lambda t: fs.chain(88.0)
        b = go(m, R=fs.rules("VITO", newPerSession=20, maxPositions=20))
        self.assertLessEqual(tv.options_held(b), 0.03)
        self.assertGreaterEqual(len(b.trades), 5)
        self.assertTrue(any("bought options already cost" in x for x in fs.look_of(b).values()))
        rows = [fs.etf(t, 112.0, name=f"ProShares UltraPro {t}", closeYest=112.0) for t in ("AAX", "BBX", "CCX")]
        m = fs.scene(rows, hist={r["ticker"]: UP for r in rows})
        b = go(m)
        self.assertEqual([round(t["notional"]) for t in b.trades], [10000, 5000])


class WaysOut(unittest.TestCase):
    def test_six_percent_against(self):
        m = world()
        b = go(m)
        go(fs.move(m, mm=35, A0=105.4), b)
        self.assertEqual(b.trades[0]["status"], "open")
        go(fs.move(m, hh=18, A0=105.2), b)
        self.assertEqual(b.trades[0]["exitReason"], "stop")

    def test_five_percent_off_the_best_once_it_was_six_up(self):
        m = world()
        b = go(m)
        go(fs.move(m, hh=18, A0=118.0), b)                                                             # +5.4 %: no trailing yet
        go(fs.move(m, hh=18, mm=35, A0=112.0), b)
        self.assertEqual(b.trades[0]["status"], "open")
        go(fs.move(m, hh=19, A0=123.2), b)                                                             # +10 %
        go(fs.move(m, hh=19, mm=35, A0=117.1), b)
        self.assertEqual(b.trades[0]["status"], "open")
        go(fs.move(m, hh=20, A0=117.0), b)
        self.assertEqual((b.trades[0]["exitReason"], b.trades[0]["won"]), ("trail", True))

    def test_ten_sessions(self):
        m = world()
        b = go(m)
        go(fs.move(m, day="2027-01-13"), fs.later(b, m, "VITO"), on=False)
        self.assertEqual((m.sessions("2026-12-30", m.date), b.trades[0]["status"]), (9, "open"))
        go(fs.move(m, day="2027-01-14"), fs.later(b, m, "VITO"), on=False)
        self.assertEqual(b.trades[0]["exitReason"], "time")

    def test_a_put_goes_on_the_stocks_own_move(self):
        m = world(88.0, DOWN)
        m.chain = lambda t: fs.chain(m.universe["A0"]["price"], hh=m.now.hour, mm=m.now.minute)
        b = go(m)
        go(fs.move(m, hh=18, A0=93.4), b)                                                              # the stock is up 6.1 %
        self.assertEqual((b.trades[0]["exitReason"], b.trades[0]["won"]), ("stop", False))


class HisPace(unittest.TestCase):
    def test_he_looks_at_every_pass_and_opens_three_a_day(self):
        m = world(100.0, UP, n=5)
        b = go(m)
        self.assertEqual(b.trades, [])
        go(fs.move(m, mm=35, A0=112.0, A1=112.5), b)
        self.assertEqual({t["ticker"] for t in b.trades}, {"A0", "A1"})
        go(fs.move(m, hh=18, A2=112.0, A3=112.5), b)
        self.assertEqual(len(b.trades), 3)
        go(fs.move(m, hh=18, mm=35), b)
        self.assertEqual(len(b.trades), 3)

    def test_eight_positions_and_three_in_a_sector(self):
        b = go(world(n=12), R=fs.rules("VITO", newPerSession=20))
        self.assertEqual(len(b.trades), 8)
        b = go(world(n=6, sector="Energy"), R=fs.rules("VITO", newPerSession=20))
        self.assertEqual(len(b.trades), 3)

    def test_after_a_three_percent_day_nothing_new(self):
        m = world()
        b = fs.book(m, "VITO")
        b.doc["equityCurve"] = [{"date": "2026-12-29", "value": 103200.0}]
        go(m, b)
        self.assertEqual(b.trades, [])
        self.assertIn("no new trades until the next session", " ".join(x[2] for x in b.said))


if __name__ == "__main__":
    unittest.main()
