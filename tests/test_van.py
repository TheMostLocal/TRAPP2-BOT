# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_van.py
#  z366 - VAN's rules, one by one (config/floor/mandates.json, approved 12-26): the mix, when a group is moved and by how much, the
#  three months he keeps what he buys, the one signal that cuts stock funds, and the review.
#  Run: python -m unittest discover -s tests
# ============================================================
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "pipeline"), str(ROOT / "tests")]
import floor_scene as fs  # noqa: E402
import trader_van as tv  # noqa: E402

R = fs.RULES["VAN"]
PX = {"SPY": 700.0, "IEF": 90.0, "LQD": 102.0, "GLD": 400.0, "IAU": 66.0, "BIL": 91.0, "SHY": 81.0, **{t: 100.0 for t in R["sectorFunds"]}}


def signal(weak, at="2026-12-30T12:00:00+00:00"):
    return {"generatedAt": at, "together": {"banksWeak": weak, "fedWeak": weak, "both": weak}}


def world(weak=False, drop=()):
    m = fs.scene([fs.etf(t, p) for t, p in PX.items() if t not in drop], {"data/derived/credit_context.json": signal(weak)})
    m.actions = None
    return m


def go(m, b=None, on=True, R=R, weak=None):
    if weak is not None:
        m.docs["data/derived/credit_context.json"] = signal(weak, m.now.isoformat())
    b = b or fs.book(m, "VAN", R)
    tv.run(b, m, R, on=on)
    return b


def next_day(b, m, day, weak=False, on=True, R=R, **px):
    fs.move(m, day=day, **px)
    return go(m, fs.later(b, m, "VAN", R), on, R, weak)


mix = lambda b: {g: round(v * 100, 1) for g, v in tv.shares_of(b, R).items()}


class TheMix(unittest.TestCase):
    def test_the_first_mix_is_bought_at_once(self):
        b = go(world())
        self.assertEqual(mix(b), {"stocks": 50.0, "bonds": 35.0, "gold": 5.0, "bills": 10.0})
        by = {t["ticker"]: t["allocationPct"] for t in b.trades}
        self.assertEqual((by["SPY"], by["XLK"], by["IEF"], by["LQD"], by["GLD"], by["BIL"], len(by)), (20.0, 2.73, 17.5, 17.5, 5.0, 10.0, 16))
        self.assertLessEqual(max(by.values()), 25)
        self.assertGreaterEqual(b.cash, 0)
        self.assertEqual(b.state["opened"], "2026-12-30")

    def test_without_the_laptops_book_the_next_fund_on_the_list(self):
        b = go(world(drop=("BIL", "GLD")))
        self.assertEqual({t["ticker"] for t in b.trades} & {"BIL", "GLD", "SHY", "IAU"}, {"SHY", "IAU"})
        m = world(drop=("BIL", "GLD"))
        m.direct = lambda t: fs.etf(t, PX[t], repo=None, asOf="2026-12-30T17:05:00Z") if t in ("BIL", "GLD") else None       # Yahoo's own quote
        for t in ("BIL", "GLD"):
            m.universe[t] = m.fresh[t] = m.direct(t)
        self.assertEqual({t["ticker"] for t in go(m).trades} & {"BIL", "GLD", "SHY", "IAU"}, {"BIL", "GLD"})

    def test_a_fund_without_a_quote_is_bought_later(self):
        m = world()
        lqd = m.fresh.pop("LQD")
        b = go(m)
        self.assertEqual((mix(b)["bonds"], b.state.get("opened"), b.state.get("looked")), (17.5, None, None))
        m.fresh["LQD"] = lqd
        go(fs.move(m, mm=35), b)
        self.assertEqual((mix(b)["bonds"], b.state["opened"]), (35.0, "2026-12-30"))

    def test_no_quote_for_a_day_is_a_gap_the_rule_closes(self):
        m = world(drop=("GLD", "IAU"))
        b = go(m)
        b = next_day(b, m, "2026-12-31")
        self.assertEqual((b.state["opened"], mix(b).get("gold")), ("2026-12-31", None))
        for t in ("GLD", "IAU"):
            m.universe[t] = dict(fs.etf(t, PX[t]), asOf="x")
        b = next_day(b, m, "2027-01-04")
        self.assertEqual(mix(b)["gold"], 5.0)                                                         # 5 points off its target: moved like any other group


class Moving(unittest.TestCase):
    def test_the_rule_by_itself(self):
        want = tv.targets(False, R)
        self.assertEqual(want, {"stocks": 0.5, "bonds": 0.35, "gold": 0.05, "bills": 0.1})
        self.assertEqual({k: round(v, 4) for k, v in tv.targets(True, R).items()}, {"stocks": 0.3, "bonds": 0.35, "gold": 0.05, "bills": 0.3})
        plan = lambda have, moved=0.0, w=want: {k: round(v, 4) for k, v in tv.plan(have, w, moved, False, R).items()}
        self.assertEqual(plan({"stocks": 0.549, "bonds": 0.31, "gold": 0.046, "bills": 0.095}), {})         # 4.9 points: left alone
        self.assertEqual(plan({"stocks": 0.55, "bonds": 0.31, "gold": 0.045, "bills": 0.095}), {"stocks": -0.05, "bonds": 0.04, "gold": 0.005, "bills": 0.005})
        self.assertEqual(plan({"stocks": 0.62, "bonds": 0.25, "gold": 0.04, "bills": 0.09})["stocks"], -0.1)      # ten points at most
        self.assertEqual(plan({"stocks": 0.62, "bonds": 0.25, "gold": 0.04, "bills": 0.09}, moved=0.07)["stocks"], -0.03)
        self.assertEqual(plan({"stocks": 0.62, "bonds": 0.25, "gold": 0.04, "bills": 0.09}, moved=0.10), {})

    def test_five_points_off_and_three_months_kept(self):
        m = world()
        b = go(m)
        up = {t: p * 1.25 for t, p in PX.items() if t == "SPY" or t in R["sectorFunds"]}
        for day in ("2027-01-20", "2027-03-26"):                                                       # stock funds 5.6 points over: bought under three months ago
            b = next_day(b, m, day, **up)
            self.assertGreater(mix(b)["stocks"], 55)
        self.assertIn("what he buys stays 3 months", " ".join(x[2] for x in b.said))
        b = next_day(b, m, "2027-04-02", **up)
        self.assertEqual((mix(b)["stocks"], mix(b)["bonds"]), (50.0, 35.0))
        self.assertAlmostEqual(b.state["moves"][-1]["points"], 5.6, delta=0.1)
        self.assertLessEqual(max(tv.in_fund(b, t) for t in b.held()), 0.25)

    def test_once_a_session(self):
        m = world()
        b = go(m)
        n = len(b.said)
        go(fs.move(m, mm=35), b)
        self.assertEqual(len(b.said), n)


class TheSignal(unittest.TestCase):
    def test_both_weak_stock_funds_go_to_thirty_ten_points_at_a_time_and_back(self):
        m = world()
        b = go(m)
        b = next_day(b, m, "2027-01-05", weak=True)
        self.assertEqual((mix(b)["stocks"], mix(b)["bills"]), (40.0, 20.0))                            # lots a week old are sold: the signal turned
        b = next_day(b, m, "2027-01-06", weak=True)
        self.assertEqual(mix(b)["stocks"], 40.0)                                                       # ten points in 30 days
        b = next_day(b, m, "2027-02-05", weak=True)
        self.assertEqual((mix(b)["stocks"], mix(b)["bills"]), (30.0, 30.0))
        self.assertEqual({t["ticker"] for t in b.open()} & {"BIL", "SHY"}, {"BIL", "SHY"})            # no fund above 25 %: the rest in the next one
        self.assertLessEqual(max(tv.in_fund(b, t) for t in b.held()), 0.2501)
        b = next_day(b, m, "2027-02-08", weak=True)
        self.assertNotIn("turnedOn", b.state)
        b = next_day(b, m, "2027-03-10", weak=False)
        self.assertEqual(mix(b)["stocks"], 40.0)
        b = next_day(b, m, "2027-04-12", weak=False)
        self.assertEqual((mix(b)["stocks"], mix(b)["bills"]), (50.0, 10.0))

    def test_only_one_of_the_two_or_an_unknown_or_old_reading_changes_nothing(self):
        m = world()
        b = go(m)
        for i, doc in enumerate(({"generatedAt": "2027-01-05T12:00:00Z", "together": {"banksWeak": True, "fedWeak": False, "both": False}}, {"generatedAt": "2027-01-06T12:00:00Z", "together": {"both": None}},
                                 signal(True, "2026-12-30T12:00:00Z"), None)):
            m.docs["data/derived/credit_context.json"] = doc
            fs.move(m, day=("2027-01-05", "2027-01-06", "2027-01-07", "2027-01-08")[i])
            b = go(m, fs.later(b, m, "VAN"))
            self.assertEqual(mix(b)["stocks"], 50.0, i)


    def test_an_unknown_reading_while_both_were_weak_keeps_the_cut(self):
        m = world(weak=True)
        b = go(m)
        self.assertEqual(mix(b)["stocks"], 30.0)
        for day, doc in (("2027-01-05", None), ("2027-01-06", signal(False, "2026-12-30T12:00:00Z")), ("2027-02-10", {"generatedAt": "2027-02-10T12:00:00Z", "together": {"both": None}})):
            m.docs["data/derived/credit_context.json"] = doc
            b = go(fs.move(m, day=day), fs.later(b, m, "VAN"))
            self.assertEqual((mix(b)["stocks"], b.state["weak"]), (30.0, True), day)


class KeepingCapital(unittest.TestCase):
    def test_eight_percent_below_his_high_he_adds_nothing_and_writes_a_review(self):
        m = world()
        b = go(m)
        down = {t: p * 0.8 for t, p in PX.items() if t == "SPY" or t in R["sectorFunds"]}
        n = len(b.trades)
        b = next_day(b, m, "2027-04-05", **down)                                                       # -10 %; stock funds 5.6 points under
        self.assertEqual((len(b.trades), len(b.doc["reviews"])), (n, 1))
        self.assertIn("the mix stays as it is", " ".join(x[2] for x in b.said))
        b = next_day(b, m, "2027-04-06", weak=True, **down)                                            # the signal still cuts stock funds
        self.assertLess(mix(b)["stocks"], 40)

    def test_switched_off_he_buys_nothing(self):
        m = world()
        self.assertEqual(go(m, on=False).trades, [])
        b = go(m)
        n = len(b.trades)
        up = {t: p * 1.3 for t, p in PX.items() if t == "SPY"}
        b = next_day(b, m, "2027-05-05", on=False, **up)
        self.assertEqual((len(b.trades), {t["status"] for t in b.trades}), (n, {"open"}))
        b = next_day(b, m, "2027-05-06", weak=True, on=False, **up)
        self.assertLess(mix(b)["stocks"], 45)
        self.assertEqual(len(b.trades), n)

    def test_dividends_are_put_to_work(self):
        m = world()
        b = go(m)
        b.trades[0]["dividendIncome"] = 0
        b.doc["transactions"].append({"type": "dividend"})
        t = next(t for t in b.trades if t["ticker"] == "LQD")
        t["dividends"] = [{"exDate": "2027-01-04", "amount": 1500.0}]
        t["dividendIncome"] = 1500.0
        b = next_day(b, m, "2027-01-05")
        self.assertLess(b.cash / b.value, 0.0101)


if __name__ == "__main__":
    unittest.main()
