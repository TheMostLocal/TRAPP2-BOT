# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_vik.py
#  z366 - VIK's rules, one by one (config/floor/mandates.json, approved 12-26): dear options sold and cheap ones bought, always as a
#  spread whose worst case is known, no report before the expiry of a sold one, on chains read in this session, and the ways out.
#  Run: python -m unittest discover -s tests
# ============================================================
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "pipeline"), str(ROOT / "tests")]
import floor_scene as fs  # noqa: E402
import trader_vik as tv  # noqa: E402

R = fs.RULES["VIK"]
RISING, FALLING = fs.path((60, 90.0), (1, 100.0)), fs.path((60, 110.0), (1, 100.0))


def world(iv=0.5, hv=30.0, hist=RISING, names=("AAA",), report="2027-02-25", ladder="full", session="2026-12-29", live=True, price=100.0, chain_iv=None, **row):
    opts = {t: {"ladder": ladder, "atmIv30": iv, "session": session} for t in names}
    stats = {t: {"d": "2026-12-29", "px": 100.0, "n": 300, "h52": [112.0, "x"], "l52": [80.0, "x"], "m50": sum(c for _, c in hist[-50:]) / 50, "r": {"1m": 2.0}, "s20": hv} for t in names}
    m = fs.scene([fs.row(t, price, **dict({"closeYest": 100.0, "sector": f"S{i}"}, **row)) for i, t in enumerate(names)],
                 {"data/options/summary.json": {"tickers": opts}, "data/derived/market.json": {"date": "2026-12-29", "tickers": stats}}, {t: hist for t in names})
    m.earnings = lambda t: {"next": {"date": report}} if report else {}
    m.chain = lambda t: fs.chain(m.universe[t]["price"], day=m.date, hh=m.now.hour, mm=max(0, m.now.minute - 2), iv=chain_iv or iv, step=2.5) if live else None
    return m


def go(m, b=None, on=True, R=R):
    b = b or fs.book(m, "VIK", R)
    tv.run(b, m, R, on=on)
    return b


class DearOrCheap(unittest.TestCase):
    def test_sells_at_1_35_buys_at_0_90_nothing_between(self):
        for iv, what in ((0.405, "sold spread"), (0.40, None), (0.28, None), (0.27, "bought spread")):
            b = go(world(iv=iv))
            self.assertEqual([x["setup"] for x in b.trades], [what] if what else [], iv)
            self.assertEqual(list(fs.look_of(b)), ["AAA"] if what else [], iv)                          # nothing between is on his list at all

    def test_the_chain_he_trades_on_must_say_the_same_as_last_nights_list(self):
        for listed, now, state in ((0.5, 0.41, "opened"), (0.5, 0.40, "it is 1.33 times: not dear enough any more"), (0.5, 0.2, "it is 0.67 times: not dear enough any more"), (0.5, 1.2, "it is 4.00 times: a quote is wrong, or the market knows of something"),
                                   (0.2, 0.26, "opened"), (0.2, 0.28, "it is 0.93 times: not cheap enough any more"), (0.2, 1.2, "it is 4.00 times: a quote is wrong, or the market knows of something")):
            b = go(world(iv=listed, chain_iv=now))
            self.assertIn(state, fs.look_of(b)["AAA"])
            self.assertEqual(len(b.trades), state == "opened")
            if b.trades:
                self.assertIn(f"The chain he trades on says {now * 100:.0f} %", " ".join(b.trades[0]["case"]["see"]))
        m = world()
        c = m.chain("AAA")
        for e in c["expiries"]:
            for o in e["calls"] + e["puts"]:
                if o["strike"] == 100.0:
                    o["iv"] = None                                                                     # nothing to read at the money: the next strike speaks
        m.chain = lambda t: c
        self.assertEqual(len(go(m).trades), 1)
        self.assertIsNone(tv.now_iv(c, 100.0, "2030-01-01"))
        self.assertIsNone(tv.now_iv({"expiries": [{"expiry": "2027-01-29", "calls": [{"strike": 100, "iv": 0.4, "bid": 0, "ask": 3}], "puts": []}]}, 100.0, "2027-01-29"))      # no bid

    def test_an_earnings_day_behind_it_does_not_make_an_option_cheap(self):
        jump = [(d, round(c * (1.0 if d < "2026-12-10" else 1.25), 4)) for d, c in fs.path((60, 78.0), (1, 80.0))]      # quiet but for +25 % on Dec 10
        w = lambda **k: world(iv=0.4, hv=88.0, hist=jump, **k)
        self.assertEqual(go(w()).trades[0]["setup"], "bought spread")                                   # no report there: a real move, and options price in half of it
        for cal in ({"q": {"d": "2026-12-09"}}, {"q": {"d": "2026-12-10"}}, {"next": {"date": "2026-12-09"}, "q": {"d": "2026-09-09"}}):
            m = w()
            m.earnings = lambda t, cal=cal: cal
            b = go(m)
            self.assertEqual((b.trades, fs.look_of(b)), ([], {}), cal)
            self.assertIn("cheap at 0 (1 more only because of an earnings day)", b.said[-1][2])
            self.assertEqual(len(go(m, R=fs.rules("VIK", reportDayOut=False)).trades), 1)
            self.assertLess(tv.quiet("AAA", m), 0.2)
        m = w()
        m.earnings = lambda t: {"q": {"d": "2026-12-15"}}                                              # the jump came before that report: it stays in
        self.assertEqual(len(go(m).trades), 1)
        m.earnings = lambda t: {"q": {"d": "2026-11-20"}}                                              # a report older than the 20 sessions
        self.assertIsNone(tv.quiet("AAA", m))
        m = world(iv=0.95, hv=60.0, hist=jump)
        m.earnings = lambda t: {"q": {"d": "2026-12-09"}, "next": {"date": "2027-03-09"}}
        self.assertEqual(go(m).trades[0]["setup"], "sold spread")                                       # what he sells is held against all of it, the jump too

    def test_too_dear_to_be_true_is_left_alone(self):
        self.assertEqual(len(go(world(iv=0.9)).trades), 1)                                             # 3 times
        b = go(world(iv=0.91))
        self.assertEqual((b.trades, fs.look_of(b)["AAA"]), ([], "3.03 times: the market knows of something, or a quote is wrong"))
        self.assertEqual(b.doc["watch"], [])                                                           # and nobody reads its chain for him

    def test_the_way_it_points_comes_from_the_fifty_day_average(self):
        for iv, hist, name, way in ((0.5, RISING, "bull_put_credit", "long"), (0.5, FALLING, "bear_call_credit", "short"), (0.2, RISING, "bull_call_debit", "long"), (0.2, FALLING, "bear_put_debit", "short")):
            t = go(world(iv=iv, hist=hist)).trades[0]
            self.assertEqual((t["optionStructure"], t["direction"], len(t["optionLegs"])), (name, way, 2))

    def test_never_an_uncovered_option_and_the_worst_case_is_half_a_percent(self):
        for iv, hist in ((0.5, RISING), (0.5, FALLING), (0.2, RISING), (0.2, FALLING)):
            b = go(world(iv=iv, hist=hist))
            t = b.trades[0]
            lo, sh = (next(x for x in t["optionLegs"] if x["side"] == s) for s in ("long", "short"))
            self.assertLessEqual(t["maxLoss"], 500)
            self.assertEqual(t["notional"], t["maxLoss"])
            self.assertAlmostEqual(t["maxLoss"], t["optionContracts"] * 100 * (abs(lo["strike"] - sh["strike"]) + min(0, t["optionNet"]) if t["optionCredit"] else t["optionNet"]), places=2)
            dte = tv._dte(b.m.date, t["optionExpiry"])
            self.assertTrue(14 <= dte <= 49, dte)
            if t["optionCredit"]:
                self.assertGreaterEqual(-t["optionNet"], 0.2 * t["optionWidth"])                      # a fifth of the width, trade_book's rule
            else:
                self.assertGreaterEqual(t["maxGainPerShare"], t["maxLossPerShare"])

    def test_no_report_before_the_expiry_of_a_sold_one(self):
        self.assertEqual(go(world(report="2027-01-20")).trades[0]["optionExpiry"], "2027-01-15")       # the only one ahead of it
        b = go(world(report="2027-01-13"))
        self.assertIn("before its report on Jan 13, 2027", fs.look_of(b)["AAA"])
        b = go(world(report=None))
        self.assertIn("its next earnings date isn't known", fs.look_of(b)["AAA"])
        self.assertEqual(len(go(world(iv=0.2, report="2027-01-13")).trades), 1)                        # a bought one may sit through a report
        m = world(report=None, isetf="true", name="AAA ETF")
        self.assertEqual(len(go(m).trades), 1)                                                         # a fund doesn't report

    def test_only_full_chains_read_by_the_last_session(self):
        for kw in ({"ladder": "sparse"}, {"session": "2026-12-28"}):
            b = go(world(**kw))
            self.assertEqual((b.trades, b.state.get("looked")), ([], None), kw)


class Fresh(unittest.TestCase):
    def test_a_chain_from_yesterday_waits_on_the_watch_list(self):
        m = world(live=False)
        b = go(m)
        self.assertEqual((b.trades, b.doc["watch"]), ([], ["AAA"]))
        m.chain = lambda t: fs.chain(100.0, hh=17, mm=30, iv=0.5, step=2.5)
        go(fs.move(m, mm=35), b)
        self.assertEqual((len(b.trades), b.doc["watch"]), (1, []))

    def test_the_watch_list_is_ten_names_the_clearest_first(self):
        m = world(live=False, names=[f"A{i:02d}" for i in range(14)])
        m.docs["data/options/summary.json"]["tickers"]["A13"]["atmIv30"] = 0.9
        b = go(m)
        self.assertEqual((len(b.doc["watch"]), b.doc["watch"][0]), (10, "A13"))


class Totals(unittest.TestCase):
    def test_three_a_session_twelve_in_all_three_in_a_sector(self):
        m = world(names=[f"A{i:02d}" for i in range(20)])
        b = go(m)
        self.assertEqual(len(b.trades), 3)
        go(fs.move(m, mm=35), b)
        self.assertEqual(len(b.trades), 3)
        b = go(m, R=fs.rules("VIK", newPerSession=20))
        self.assertEqual((len(b.trades), tv.at_risk(b) <= 6000), (12, True))
        b = go(world(names=[f"A{i:02d}" for i in range(6)], sector="Energy"), R=fs.rules("VIK", newPerSession=20))
        self.assertEqual(len(b.trades), 3)
        b = go(world(names=[f"A{i:02d}" for i in range(8)]), R=fs.rules("VIK", newPerSession=20, maxRiskPct=2))
        self.assertLessEqual(tv.at_risk(b), 2000)


class WaysOut(unittest.TestCase):
    def test_half_the_credit_or_twice_it(self):
        m = world()
        b = go(m)
        t = b.trades[0]
        self.assertTrue(t["optionCredit"])
        fs.move(m, hh=18, AAA=112.0)
        m.chain = lambda k: fs.chain(112.0, hh=18, mm=3, iv=0.5, step=2.5)
        go(m, b)
        self.assertEqual((t["exitReason"], t["won"]), ("credit-target", True))
        m = world()
        b = go(m)
        t = b.trades[0]
        for hh, mm in ((18, 5), (18, 35)):                                                             # a stop takes two quotes
            fs.move(m, hh=hh, mm=mm, AAA=70.0)
            m.chain = lambda k, a=hh, c=mm: fs.chain(70.0, hh=a, mm=c - 2, iv=0.5, step=2.5)
            go(m, b)
            self.assertEqual(t["status"], "open" if mm == 5 else "closed")
        self.assertEqual((t["exitReason"], t["won"]), ("credit-stop", False))
        self.assertGreaterEqual(t["pnl"], -t["maxLoss"] - 4 * 0.65 * t["optionContracts"])

    def test_sixty_percent_of_the_gain_or_half_the_cost(self):
        for price, out in ((125.0, "spread-target"), (85.0, "spread-stop")):
            m = world(iv=0.2)
            b = go(m)
            t = b.trades[0]
            for hh, mm in ((18, 5), (18, 35)):
                fs.move(m, hh=hh, mm=mm, AAA=price)
                m.chain = lambda k, a=hh, c=mm: fs.chain(price, hh=a, mm=c - 2, iv=0.2, step=2.5)
                go(m, b)
            self.assertEqual(t["exitReason"], out)

    def test_seven_days_before_the_expiry(self):
        for iv, price in ((0.5, 97.0), (0.2, 101.0)):                                                  # one he sold, one he bought
            m = world(iv=iv)
            b = go(m)
            t = b.trades[0]
            self.assertEqual((t["optionExpiry"], t["optionCredit"]), ("2027-01-29", iv == 0.5))
            for day, st in (("2027-01-21", "open"), ("2027-01-22", "closed")):
                fs.move(m, day=day, AAA=price)
                m.chain = lambda k: None                                                               # no chain at all: the model at today's price
                go(m, fs.later(b, m, "VIK"), on=False)
                self.assertEqual(t["status"], st, (iv, day, t.get("exitReason"), t["pnl"]))
            self.assertEqual(t["exitReason"], "time")


if __name__ == "__main__":
    unittest.main()
