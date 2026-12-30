# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_von.py
#  z366 - VON's rules, one by one (config/floor/mandates.json, approved 12-26): each warning sign and how it is read, two of them
#  under the 50-day average, a short only where VAL could, a put otherwise, and every way out. Never a word about fraud, never a
#  short on the economy. Made-up companies.
#  Run: python -m unittest discover -s tests
# ============================================================
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "pipeline"), str(ROOT / "tests")]
import floor_scene as fs  # noqa: E402
import trader_von as tv  # noqa: E402

R = fs.RULES["VON"]
ENDS = ["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30"]
FALLING = fs.path((60, 60.0), (20, 60.0), (1, 50.0))


def fund(ocf=4e8, ni=5e8, ic=6.0, **kw):
    return dict({"end": "2026-09-30", "t": {"ocf": ocf, "ni": ni, "rev": 4e9}, "use": {"ni": "sec"}, "q": [], "te": {}, "g": {"rev": [0.05]}, "m": {"ic": ic}}, **kw)


def fin(owed=(5.2e8, 5e8), sales=(1.05e9, 1e9), debt=(1e9, 1e9), shares=(100e6, 100e6), end="2026-09-30"):
    ends = [end] + ENDS[1:]
    pick = lambda pair, i: pair[0] if i == 0 else pair[1] if i == 4 else None
    return {"incomeQuarterly": [{"date": d, "revenue": pick(sales, i), "weightedAverageShsOut": pick(shares, i)} for i, d in enumerate(ends)],
            "balanceQuarterly": [{"date": d, "netReceivables": pick(owed, i), "totalDebt": pick(debt, i)} for i, d in enumerate(ends)]}


LOW_CASH, MORE_SHARES, OWED, DEBT = dict(fu=fund(ocf=2.5e8)), dict(shares=(106e6, 100e6)), dict(owed=(6.0e8, 5e8)), dict(debt=(1.2e9, 1e9))


def world(fu=None, f=None, sec=None, second=None, price=50.0, hist=FALLING, names=("AAA",), **row):
    docs = {"data/derived/fundamentals.json": {"tickers": {t: fu or fund() for t in names}}}
    for t in names:
        docs[f"data/fin/{t}.json"], docs[f"data/sec/{t}.json"] = f or fin(), sec or {}
        if second:
            docs[f"data/financials/{t}.json"] = second
    return fs.scene([fs.row(t, price, **dict({"closeYest": 50.0, "sector": f"S{i}"}, **row)) for i, t in enumerate(names)], docs, {t: hist for t in names})


def go(m, b=None, on=True, R=R):
    b = b or fs.book(m, "VON", R)
    tv.run(b, m, R, on=on)
    return b


def on(fu=None, f=None, sec=None, second=None, **row):
    m = world(fu, f, sec, second, **row)
    u = m.universe["AAA"]
    from floor_read import files_of
    s = tv.signs("AAA", u, m, files_of(m), R)
    s["8-K"] = tv.eight_k("AAA", m, files_of(m), R)
    return {k for k, x in s.items() if x["on"]}


def said(fu=None, f=None):
    m = world(fu, f)
    from floor_read import files_of
    return {k: x.get("text") for k, x in tv.signs("AAA", m.universe["AAA"], m, files_of(m), R).items()}


class Signs(unittest.TestCase):
    def test_what_he_says_reads_right_below_zero_too(self):
        self.assertEqual(said(fund(ocf=2.5e8))["cash"], "cash from operations $250.0M, 50 % of its profit of $500.0M (twelve months to Sep 30, 2026)")
        self.assertEqual(said(fund(ocf=-3.15e7))["cash"], "its operations used up $31.5M of cash, against its profit of $500.0M (twelve months to Sep 30, 2026)")
        self.assertEqual(said(fund(ic=1.5), fin(debt=(1.2e9, 1e9)))["debt"], "debt $1.20B, up from $1.00B a year ago, while profit covers the interest 1.5 times (to Sep 30, 2026)")
        self.assertIn("while there is no operating profit to pay the interest from (to", said(fund(ic=-43.2), fin(debt=(1.2e9, 1e9)))["debt"])
        from floor_read import money
        self.assertEqual([money(x) for x in (-3.15e7, 1.5e9, -2e9, -950)], ["-$31.5M", "$1.50B", "-$2.00B", "-$950"])

    def test_none_in_an_ordinary_company(self):
        self.assertEqual(on(), set())

    def test_cash_under_sixty_percent_of_profit(self):
        self.assertEqual(on(fund(ocf=2.99e8)), {"cash"})
        self.assertEqual(on(fund(ocf=3.01e8)), set())
        self.assertEqual(on(fund(ocf=-1e8, ni=-5e8)), set())                                           # no profit to compare it with
        self.assertEqual(on(fund(ocf=1e8, use={})), set())                                             # the filing and Yahoo disagree on the profit
        yahoo = {"cashflowQuarterly": [{"date": d, "operatingCashFlow": 1.2e8, "capitalExpenditure": -1e7} for d in ENDS[:4]]}
        self.assertEqual(on(fund(ocf=1e8), second=yahoo), set())                                       # the second source says $480M: the kinder one counts

    def test_customers_owing_ten_points_more_than_sales_grew(self):
        self.assertEqual(on(f=fin(owed=(5.8e8, 5e8))), {"receivables"})                                # +16 % against +5 %
        self.assertEqual(on(f=fin(owed=(5.7e8, 5e8))), set())
        self.assertEqual(on(fund(g={"rev": [0.12]}), fin(owed=(5.8e8, 5e8))), set())                   # twelve months of sales grew 12 %: the kinder one counts
        self.assertEqual(on(f=fin(owed=(5.8e7, 5e7))), set())                                          # 1.5 % of a year's sales: too small to say anything

    def test_debt_up_and_interest_barely_covered(self):
        self.assertEqual(on(fund(ic=1.9), fin(**DEBT)), {"debt"})
        for ic, debt in ((2.1, (1.2e9, 1e9)), (1.9, (1e9, 1e9)), (1.9, (9e8, 1e9)), (None, (1.2e9, 1e9))):
            self.assertEqual(on(fund(ic=ic), fin(debt=debt)), set(), (ic, debt))
        self.assertEqual(on(fund(ic=-0.5), fin(**DEBT)), {"debt"})                                     # an operating loss covers nothing

    def test_five_percent_more_shares_and_no_split(self):
        self.assertEqual(on(f=fin(**MORE_SHARES)), {"shares"})
        self.assertEqual(on(f=fin(shares=(104.9e6, 100e6))), set())
        for s in (200e6, 1000e6, 150e6):
            self.assertEqual(on(f=fin(shares=(s, 100e6))), set(), s)

    def test_the_8_ks(self):
        ev = lambda item, d="2026-10-20": {"events": [{"date": d, "items": [item, "9.01"]}]}
        for item in ("4.02", "4.01", "2.06", "2.04"):
            self.assertEqual(on(sec=ev(item)), {"8-K"}, item)
        self.assertEqual(on(sec=ev("5.02")), set())
        self.assertEqual(on(sec=ev("4.01", "2026-06-20")), set())                                      # 193 days ago

    def test_a_banks_cash_customers_and_interest_say_nothing(self):
        self.assertEqual(on(fund(ocf=-9e9, ic=0.5), fin(owed=(9e8, 5e8), debt=(2e9, 1e9), shares=(107e6, 100e6)), sector="Financial Services"), {"shares"})

    def test_old_figures_say_nothing(self):
        old = fund(ocf=1e8, end="2026-05-31")
        self.assertEqual(on(old), set())


class Trades(unittest.TestCase):
    TWO = dict(fu=fund(ocf=2.5e8), f=fin(**MORE_SHARES))

    def test_two_signs_under_the_average(self):
        t = go(world(**self.TWO)).trades[0]
        self.assertEqual((t["direction"], t["notional"], t["setup"], t["stopPrice"], t["targetPrice"], t["signs"]),
                         ("short", 4000.0, "cash + shares", 56.0, 37.5, {"cash": "2026-09-30", "shares": "2026-09-30"}))
        self.assertEqual(go(world(fu=fund(ocf=2.5e8))).trades, [])
        self.assertEqual(go(world(price=60.5, hist=fs.path((1, 60.0)), closeYest=60.0, **self.TWO)).trades, [])     # above its average

    def test_he_never_calls_anything_fraud(self):
        m = world(**self.TWO)
        b = go(m)
        words = " ".join(m.lines + [x[2] for x in b.said] + b.trades[0]["case"]["see"] + b.trades[0]["case"]["wrongIf"])
        self.assertIsNone(re.search(r"fraud|cheat|scam|crime|fake|lie[sd]?\b|manipulat", words, re.I))

    def test_a_put_when_it_cannot_be_shorted(self):
        m = world(shortPctSO=0.2, **self.TWO)
        b = go(m)
        self.assertEqual((b.trades, b.doc["watch"]), ([], ["AAA"]))
        m.chain = lambda t: fs.chain(50.0, mm=30, iv=0.3, step=2.5)
        go(fs.move(m, mm=35), b)
        t = b.trades[0]
        self.assertEqual((t["optionStructure"], t["direction"], b.doc["watch"]), ("long_put", "short", []))
        self.assertLessEqual(t["notional"], 500)
        self.assertGreaterEqual(t["optionExpiry"], "2027-02-10")                                       # trade_book's middle window
        self.assertIn("It can't be sold short", t["case"]["see"][2])

    def test_the_second_source_has_its_say_before_he_does(self):
        yahoo = {"cashflowQuarterly": [{"date": d, "operatingCashFlow": 1.2e8, "capitalExpenditure": -1e7} for d in ENDS[:4]]}
        self.assertEqual(go(world(second=yahoo, **self.TWO)).trades, [])

    def test_size_and_totals(self):
        names = [f"A{i}" for i in range(16)]
        m = world(names=names, **self.TWO)
        b = go(m, R=fs.rules("VON", newPerSession=20, maxPerSector=20, maxPositions=20))
        self.assertEqual((len(b.trades), sum(t["notional"] for t in b.trades)), (13, 50000.0))          # half the book: twelve and a half
        b = go(world(names=names, **self.TWO), R=fs.rules("VON", newPerSession=20, maxPerSector=20))
        self.assertEqual(len(b.trades), 12)
        self.assertEqual(len(go(world(names=names, **self.TWO)).trades), 2)                             # two a session


class WaysOut(unittest.TestCase):
    def later(self, day="2027-02-10", price=50.0, change=lambda m: None):
        m = world(**Trades.TWO)
        b = go(m)
        change(m)
        go(fs.move(m, day=day, AAA=price), fs.later(b, m, "VON"), on=False)
        return b.trades[0]

    def test_up_twelve_down_twenty_five_or_six_months(self):
        for price, out in ((55.9, "open"), (56.1, "stop"), (37.6, "open"), (37.4, "target")):
            self.assertEqual(self.later(price=price)["exitReason"], out, price)
        self.assertEqual((self.later(day="2027-06-29")["exitReason"], self.later(day="2027-07-01")["exitReason"]), ("open", "time"))

    def test_a_newer_filing_clears_a_sign(self):
        same = lambda m: m.docs.update({"data/fin/AAA.json": fin(shares=(101e6, 100e6))})               # the same quarter restated: no newer filing
        self.assertEqual(self.later(change=same)["exitReason"], "open")
        t = self.later(change=lambda m: m.docs.update({"data/fin/AAA.json": {"incomeQuarterly": [{"date": "2026-12-31", "weightedAverageShsOut": 101e6}, {"date": "2025-12-31", "weightedAverageShsOut": 100e6}]}}))
        self.assertEqual(t["exitReason"], "sign-cleared")
        self.assertIn("1.0 % more shares than a year ago", t["exitNote"])
        gone = lambda m: m.docs.clear()                                                                # nothing can be read: that clears nothing
        self.assertEqual(self.later(change=gone)["exitReason"], "open")


if __name__ == "__main__":
    unittest.main()
