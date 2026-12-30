# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_vex.py
#  z366 - VEX's rules, one by one (config/floor/mandates.json, approved 12-26): only supported patterns with a five-session window
#  that fired at the last close, equal sizes, longs and shorts within 15 % of each other, out when the window is over, and a pattern
#  that loses over 60 trades is off.
#  Run: python -m unittest discover -s tests
# ============================================================
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "pipeline"), str(ROOT / "tests")]
import floor_scene as fs  # noqa: E402
import trader_vex as tv  # noqa: E402

R = fs.RULES["VEX"]
LAST = "2026-12-29"


def event(t, s="rsi2_washout", side="buy", scope="equity", d=LAST, h=5, verdict="supported", mean=49.0, tstat=3.7, close=100.0):
    return {"t": t, "s": s, "side": side, "d": d, "scope": scope, "h": h, "v": {"close": close}, "verdict": verdict, "exp": {"h": h, "mean": mean, "t": tstat, "hit": 53.7}}


SELL = dict(s="rsi2_exhaustion", side="sell", mean=66.9, tstat=4.4)


def world(events, session=LAST, prices=None, sh=True, **row):
    names = sorted({e["t"] for e in events if e["t"] not in ("SPY", "IVV")})
    rows = [fs.row(t, 100.0, **dict({"sector": f"S{i}"}, **row)) for i, t in enumerate(names)] + [fs.etf("SPY", 700.0), fs.etf("IVV", 703.0)]
    rows += [fs.etf("SH", 36.0, name="ProShares Short S&P500")] if sh else []
    return fs.scene(rows, {"data/signals/active.json": {"session": session, "events": events}})


def go(m, b=None, on=True, R=R):
    b = b or fs.book(m, "VEX", R)
    tv.run(b, m, R, on=on)
    return b


class Patterns(unittest.TestCase):
    def test_only_supported_fresh_and_five_sessions(self):
        for kw in ({"verdict": "inconclusive"}, {"verdict": "rejected"}, {"d": "2026-12-28"}, {"h": 10}, {"mean": -5.0}, {"scope": "etf"}, {"scope": "commodity"}):
            self.assertEqual(go(world([event("AAA", **kw)])).trades, [], kw)
        t = go(world([event("AAA")])).trades[0]
        self.assertEqual((t["notional"], t["direction"], t["setup"], t["firedOn"], t["stopPrice"]), (3000.0, "long", "rsi2_washout", LAST, 92.0))
        self.assertIn("+0.49 % over 5 sessions better than the stock's own average, right 53.7 %", t["case"]["see"][1])

    def test_a_library_behind_the_last_session_opens_nothing_and_he_tries_again(self):
        m = world([event("AAA", d="2026-12-28")], session="2026-12-28")
        b = go(m)
        self.assertEqual(b.trades, [])
        self.assertIn("reaches Dec 28, 2026, not the last session", b.said[0][2])
        m.docs["data/signals/active.json"].update(session=LAST, events=[event("AAA")])
        go(fs.move(m, mm=35), b)
        self.assertEqual(len(b.trades), 1)

    def test_us_stocks_and_the_sp_500_through_one_fund(self):
        b = go(world([event("SPY", scope="index", close=700.0), event("IVV", scope="index", close=703.0), event("QQQ", scope="index")]))
        self.assertEqual([t["ticker"] for t in b.trades], ["SPY"])
        self.assertIn("at a close of $700.00", b.trades[0]["case"]["see"][0])
        self.assertEqual([t["ticker"] for t in go(world([event("IVV", scope="index", close=703.0)])).trades], ["SPY"])
        self.assertEqual(go(world([event("AAA")], country="Canada")).trades, [])
        self.assertEqual(go(world([event("SPY", scope="index", side="sell")])).trades, [])

    def test_a_close_that_is_not_the_books_and_both_ways_at_once(self):
        b = go(world([event("AAA", close=50.0)]))
        self.assertIn("the pattern fired on a close of $50.00", fs.look_of(b)["AAA"])
        self.assertEqual(go(world([event("AAA"), event("AAA", **SELL)])).trades, [])

    def test_shorts_under_vals_borrow_rules(self):
        self.assertEqual(go(world([event("AAA", **SELL)])).trades[0]["direction"], "short")
        self.assertIn("can't be sold short", fs.look_of(go(world([event("AAA", **SELL)], marketcapUSD=1e9)))["AAA"])


class Balance(unittest.TestCase):
    def test_the_lighter_side_first(self):
        ev = [event(f"S{i}", **SELL) for i in range(4)] + [event(f"L{i}") for i in range(4)]
        b = go(world(ev))
        self.assertEqual([t["direction"] for t in b.trades], ["short", "long"] * 3)
        self.assertAlmostEqual(tv.lean(b), 0, places=4)

    def test_shorts_alone_are_balanced_with_the_sp_500_fund(self):
        m = world([event(f"S{i}", **SELL) for i in range(9)])
        b = go(m, R=fs.rules("VEX", newPerSession=20))
        bal = [t for t in b.trades if t.get("role") == "balance"]
        self.assertEqual((len(b.trades) - len(bal), [t["ticker"] for t in bal]), (9, ["SPY"]))
        self.assertAlmostEqual(tv.lean(b, picks_only=True), -0.27, places=3)
        self.assertAlmostEqual(tv.lean(b), -0.10, places=3)
        go(fs.move(m, mm=35), b)
        self.assertEqual(len(b.trades), 10)                                                           # inside the band: nothing to do
        fs.move(m, day="2027-01-06", hh=20, mm=35)                                                    # the window is over at the day's last pass
        b = go(m, fs.later(b, m, "VEX"))
        self.assertEqual({t["exitReason"] for t in b.trades if not t.get("role")}, {"time"})
        self.assertEqual([t["exitReason"] for t in b.trades if t.get("role")], ["balance"])
        self.assertEqual(b.open(), [])

    def test_longs_alone_take_the_inverse_fund_or_stop_at_the_band(self):
        ev = [event(f"L{i}") for i in range(9)]
        R20 = fs.rules("VEX", newPerSession=20)
        b = go(world(ev), R=R20)
        self.assertEqual([t["ticker"] for t in b.trades if t.get("role")], ["SH"])
        self.assertAlmostEqual(tv.lean(b), 0.10, places=3)
        b = go(world(ev, sh=False), R=R20)
        self.assertEqual((len(b.trades), {t.get("role") for t in b.trades}), (5, {None}))              # 15 % and no more

    def test_twenty_places_and_never_more_than_the_cash(self):
        m = world([event(f"S{i:02d}", **SELL) for i in range(40)], marketcapUSD=9e9)
        b = go(m, R=fs.rules("VEX", newPerSession=20))
        self.assertGreaterEqual(b.cash, 0)
        self.assertLessEqual(len([t for t in b.trades if not t.get("role")]), 20)
        self.assertLessEqual(abs(tv.lean(b)), 0.151)

    def test_off_keeps_the_ways_out(self):
        m = world([event(f"S{i}", **SELL) for i in range(9)])
        b = go(m, R=fs.rules("VEX", newPerSession=20))
        go(fs.move(m, day="2027-01-07"), fs.later(b, m, "VEX"), on=False)
        self.assertEqual(b.open(), [])


class WaysOut(unittest.TestCase):
    def test_the_windows_fifth_session_at_the_last_pass(self):
        m = world([event("AAA")])
        b = go(m)
        self.assertEqual(m.sessions(LAST, "2027-01-06"), 5)
        go(fs.move(m, day="2027-01-06", hh=20, mm=5), fs.later(b, m, "VEX"), on=False)
        self.assertEqual(b.trades[0]["status"], "open")
        go(fs.move(m, hh=20, mm=35), fs.later(b, m, "VEX"), on=False)
        self.assertEqual(b.trades[0]["exitReason"], "time")

    def test_eight_percent_against_either_way(self):
        for side, bad in (({}, 91.9), (SELL, 108.1)):
            m = world([event("AAA", **side)])
            b = go(m)
            go(fs.move(m, mm=35, AAA=bad), b)
            self.assertEqual(b.trades[0]["exitReason"], "stop")


class SwitchedOff(unittest.TestCase):
    def test_a_pattern_whose_last_sixty_trades_lose_is_off_until_collin_says(self):
        m = world([event("AAA"), event("BBB", **SELL)])
        b = fs.book(m, "VEX")
        old = lambda i, pnl: {"id": f"x{i}", "ticker": "X", "status": "closed", "setup": "rsi2_washout", "exitDate": "2026-12-01", "exitAt": f"2026-12-01T15:{i // 60:02d}:{i % 60:02d}Z", "entryDate": "2026-11-20",
                              "pnl": pnl, "realizedPL": pnl, "notional": 3000.0}
        b.trades.extend([old(i, 500.0) for i in range(5)] + [old(5 + i, -1.0) for i in range(59)])
        self.assertEqual(tv.switched_off(b, R), {})                                                   # the last sixty still hold one of the winners
        b.trades.append(old(64, -1.0))
        self.assertEqual(tv.switched_off(b, R), {"rsi2_washout": -60.0})
        go(m, b)
        self.assertEqual([t["ticker"] for t in b.open()], ["BBB"])
        self.assertIn("the pattern 'sold hard for two days in an uptrend' is off", fs.look_of(b)["AAA"])
        self.assertEqual({x["setup"] for x in b.doc["look"]["names"] if x["t"] == "AAA"}, {"sold hard for two days in an uptrend"})
        self.assertEqual(tv.switched_off(b, fs.rules("VEX", patternsFrom={"rsi2_washout": "2026-12-30"})), {})


if __name__ == "__main__":
    unittest.main()
