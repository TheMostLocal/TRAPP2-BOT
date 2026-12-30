# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_vio.py
#  z366 - VIO's rules, one by one (config/floor/mandates.json, approved 12-26): cheap against its sector, the cash, the management
#  score, the one thing that can release the value, banks and insurers at half size, and every way out. Made-up companies.
#  Run: python -m unittest discover -s tests
# ============================================================
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "pipeline"), str(ROOT / "tests")]
import floor_pass as fp  # noqa: E402
import floor_scene as fs  # noqa: E402
import trader_vio as tv  # noqa: E402

R = fs.RULES["VIO"]
MID = {"pe": 20.0, "evEbitda": 12.0, "pb": 2.0, "ps": 2.0}
ago = lambda n: fp.back(fs.DAY, n)


def fund(fcf=4e8, ni=2e8, oi=3e8, **kw):
    return dict({"end": "2026-09-30", "t": {"fcf": fcf, "ni": ni, "oi": oi}, "use": {"ni": "sec"}, "q": []}, **kw)


def shares(now=96e6, before=100e6):
    ends = ["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30"]
    return {"incomeQuarterly": [{"date": d, "weightedAverageShsOut": before + (now - before) * (4 - i) / 4} for i, d in enumerate(ends)]}


def statements(fcf, end="2026-09-30"):
    return {"cashflowQuarterly": [{"date": d, "operatingCashFlow": fcf / 4 + 1e7, "capitalExpenditure": -1e7} for d in (end, "2026-06-30", "2026-03-31", "2025-12-31")]}


def world(mult=None, fu=None, fin=None, sec=None, second=None, score=62, names=("AAA",), **row):
    docs = {"data/derived/fundamentals.json": {"tickers": {t: fu or fund() for t in names}}}
    for t in names:
        docs[f"data/fin/{t}.json"], docs[f"data/sec/{t}.json"] = shares() if fin is None else fin, sec or {}
        if second:
            docs[f"data/financials/{t}.json"] = second
    m = fs.scene([fs.row(t, 50.0, **dict({"marketcapUSD": 5e9}, **row)) for t in names], docs)
    m.multiples = lambda u: mult or {"pe": 12.0, "evEbitda": 8.0, "pb": 1.0}
    m.sector_mid = lambda s: MID
    m.management = lambda t: None if score is None else [score, "steady", 20]
    return m


def go(m, b=None, on=True, R=R):
    b = b or fs.book(m, "VIO", R)
    tv.run(b, m, R, on=on)
    return b


class Cheap(unittest.TestCase):
    def test_all_four_and_five_percent(self):
        t = go(world()).trades[0]
        self.assertEqual((t["allocationPct"], t["setup"], t["cheapOn"], t["stopPrice"], t["risk"]["riskPct"]), (5.0, "cheap, buyback", ["pe", "evEbitda"], 37.5, 1.25))
        self.assertIn("price to earnings 12.0 against 20.0 for the middle of its sector (-40 %)", t["case"]["see"][0])
        self.assertIn("4.0 % fewer shares than a year ago", t["case"]["see"][2])

    def test_each_of_the_four_alone_stops_it(self):
        for kw in ({"mult": {"pe": 16.1, "evEbitda": 9.7}}, {"fu": fund(fcf=2.9e8)}, {"score": 59}, {"score": None}, {"fin": shares(99e6)}, {"marketcapUSD": 4.9e8}, {"country": "Canada"}):
            self.assertEqual(go(world(**kw)).trades, [], kw)
        self.assertEqual(len(go(world(mult={"pe": 30.0, "evEbitda": 9.6})).trades), 1)                 # one of the two measures is enough
        self.assertEqual(len(go(world(mult={"pe": 16.0})).trades), 1)

    def test_the_lower_of_two_cash_flows(self):
        self.assertEqual(go(world(second=statements(2.5e8))).trades, [])
        t = go(world(second=statements(3.2e8))).trades[0]
        self.assertIn("6.4 % of its market value (the filing gives $400.0M, Yahoo's statements $320.0M: the lower one counts)", t["case"]["see"][1])

    def test_a_profit_from_something_sold_is_not_cheap(self):
        """Profit above the operating profit: it won't be earned again, so the price to earnings says nothing."""
        self.assertEqual(go(world(mult={"pe": 5.0, "evEbitda": 11.0}, fu=fund(ni=9e8, oi=3e8))).trades, [])
        self.assertEqual(go(world(mult={"pe": 5.0, "evEbitda": 8.0}, fu=fund(ni=9e8, oi=3e8))).trades[0]["cheapOn"], ["evEbitda"])

    def test_banks_and_insurers_on_earnings_and_book_at_half_size(self):
        bank = {"sector": "Financial Services", "industry": "Banks - Regional"}
        t = go(world(mult={"pe": 12.0, "pb": 1.5}, fu=fund(fcf=None), **bank)).trades[0]
        self.assertEqual((t["allocationPct"], t["cheapOn"]), (2.5, ["pe", "pb"]))
        self.assertEqual(go(world(mult={"pe": 12.0, "pb": 1.7}, **bank)).trades, [])                   # both have to be cheap


class Triggers(unittest.TestCase):
    def test_each_of_them(self):
        no = shares(100e6)
        holder = {"s13": [{"kind": "13D", "filed": "2026-05-04", "name": "Hill Fund LP", "cik": "77", "pct": 8.0}]}
        buyers = {"insiderTx": [{"code": "P", "date": ago(9), "shares": 4000, "price": 10.0, "owner": o, "role": "Director"} for o in ("Doe Pat", "Roe Kim")]}
        boss = {"k502": [{"name": "Kim Roe", "action": "appointed", "titles": ["Chief Executive Officer"], "filed": ago(100), "key": "roe kim"}]}
        for sec, kind in ((holder, "activist"), (buyers, "insiders"), (boss, "boss")):
            self.assertEqual(go(world(fin=no, sec=sec)).trades[0]["setup"], f"cheap, {kind}")
        for sec in ({}, {"s13": [dict(holder["s13"][0], pct=61.0)]}, {"s13": [dict(holder["s13"][0], kind="13G")]}, {"k502": [dict(boss["k502"][0], interim=True)]},
                    {"k502": [dict(boss["k502"][0], filed="2025-11-30")]}):
            self.assertEqual(go(world(fin=no, sec=sec)).trades, [], sec)

    def test_a_split_is_not_a_buyback(self):
        self.assertEqual(go(world(fin=shares(50e6))).trades, [])
        self.assertEqual(go(world(fin={"incomeQuarterly": shares()["incomeQuarterly"][:3]})).trades, [])     # no count a year ago


class WaysOut(unittest.TestCase):
    def later(self, change, m=None, day="2027-02-10", price=None):
        m = m or world()
        b = go(m)
        self.assertEqual(len(b.trades), 1)
        change(m)
        go(fs.move(m, day=day, **({"AAA": price} if price else {})), fs.later(b, m, "VIO"), on=False)
        return b.trades[0]

    def test_the_middle_of_its_sector(self):
        for mult, out in (({"pe": 19.9, "evEbitda": 12.5}, "open"), ({"pe": 20.0, "evEbitda": 12.0}, "target"), ({"pe": 25.0}, "open")):
            t = self.later(lambda m: setattr(m, "multiples", lambda u: mult))
            self.assertEqual(t["exitReason"], out, mult)                                               # both measures it was cheap on, and both known

    def test_the_reason_is_gone(self):
        end = lambda now: {"incomeQuarterly": [{"date": "2026-12-31", "weightedAverageShsOut": now}] + shares()["incomeQuarterly"][:4]}
        self.assertEqual(self.later(lambda m: m.docs.update({"data/fin/AAA.json": end(98e6)}))["exitReason"], "open")
        t = self.later(lambda m: m.docs.update({"data/fin/AAA.json": end(98.7e6)}))                    # 99 M a year earlier
        self.assertEqual((t["exitReason"], "The buyback has ended" in t["exitNote"]), ("reason-gone", True))
        holder = lambda pct, d: {"kind": "13D", "filed": d, "name": "Hill Fund LP", "cik": "77", "pct": pct, "amend": pct < 8}
        t = self.later(lambda m: m.docs["data/sec/AAA.json"]["s13"].append(holder(2.0, "2027-01-20")), world(fin=shares(100e6), sec={"s13": [holder(8.0, "2026-05-04")]}))
        self.assertIn("The active holder is down to 2 %", t["exitNote"])

    def test_the_score_the_stop_and_the_clock(self):
        self.assertEqual(self.later(lambda m: setattr(m, "management", lambda t: [44, "weak", 20]))["exitReason"], "management")
        self.assertEqual(self.later(lambda m: setattr(m, "management", lambda t: [45, "watch", 20]))["exitReason"], "open")
        self.assertEqual(self.later(lambda m: None, price=37.4)["exitReason"], "stop")
        self.assertEqual(self.later(lambda m: None, price=37.6)["exitReason"], "open")
        self.assertEqual(self.later(lambda m: None, day="2028-06-30")["exitReason"], "time")
        self.assertEqual(self.later(lambda m: None, day="2028-06-23")["exitReason"], "open")


class ADay(unittest.TestCase):
    def test_three_a_session_and_a_quarter_of_the_book_in_a_sector(self):
        names = [f"A{i}" for i in range(12)]
        m = world(names=names)
        b = go(m)
        self.assertEqual(len(b.trades), 3)
        for d in ("2026-12-31", "2027-01-04", "2027-01-05"):
            b = go(fs.move(m, day=d), fs.later(b, m, "VIO"))
        self.assertEqual((len(b.trades), "not enough room for it now" in fs.look_of(b).values()), (5, True))

    def test_without_the_filed_figures_he_waits_for_the_next_pass(self):
        m = world()
        docs = m.docs.pop("data/derived/fundamentals.json")
        b = go(m)
        self.assertEqual((b.trades, b.state.get("looked")), ([], None))
        m.docs["data/derived/fundamentals.json"] = docs
        go(fs.move(m, mm=35), b)
        self.assertEqual(len(b.trades), 1)


if __name__ == "__main__":
    unittest.main()
