# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_vance.py
#  z366 - VANCE's rules, one by one (config/floor/mandates.json, approved 12-26): what counts as new, on which side, how much of
#  the book, and every way out. Companies and people here are made up.
#  Run: python -m unittest discover -s tests
# ============================================================
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "pipeline"), str(ROOT / "tests")]
import floor_pass as fp  # noqa: E402
import floor_scene as fs  # noqa: E402
import trader_vance as tv  # noqa: E402

R = fs.RULES["VANCE"]
ago = lambda n, day=fs.DAY: fp.back(day, n)                  # n sessions back
buy = lambda who, dollars, when, role="Director": {"code": "P", "date": when, "shares": dollars / 10, "price": 10.0, "owner": who, "role": role}
sale = lambda who, dollars, when, role="Director": dict(buy(who, dollars, when, role), code="S")


def report(sessions=3, est=1.0, act=1.1, nxt="2027-02-20", day=fs.DAY):
    return {"q": {"d": ago(sessions, day), "e": est, "a": act}, "next": {"date": nxt}}


def world(price=100.0, before=95.0, cal=None, insider=None, tx=(), d13=None, s13=(), **row):
    """One company, AAA: it closed at `before` until four sessions ago (the report was three ago), then at `price`."""
    row = dict({"closeYest": price}, **row)
    m = fs.scene([fs.row("AAA", price, **row)], {"data/sec/AAA.json": {"insiderTx": list(tx), "s13": list(s13)}}, {"AAA": fs.path((4, before), (2, price))})
    m.earnings = lambda t: cal
    m.filings = lambda t: {"insider": insider or {}, "d13": d13}
    return m


def go(m, b=None, on=True, kind="session", R=R):
    b = b or fs.book(m, "VANCE", R)
    tv.run(b, m, R, on=on, kind=kind)
    return b


class News(unittest.TestCase):
    def test_a_beat_with_the_stock_up_since_is_bought_at_half_size(self):
        b = go(world(cal=report()))
        t = b.trades[0]
        self.assertEqual((t["direction"], t["notional"], t["allocationPct"], t["reason"] if "reason" in t else t["entryReason"], t["stopPrice"]), ("long", 3000.0, 3.0, "beat", 92.0))
        self.assertIn("earned $1.10 a share against $1.00 expected (+10 %)", t["case"]["see"][0])
        self.assertIn("One kind of news, so half size", t["case"]["see"][-1])

    def test_what_a_beat_has_to_be(self):
        for kw, why in (({"cal": report(act=1.04)}, "4 % over is not 5"), ({"cal": report(sessions=11)}, "eleven sessions ago"), ({"cal": report(), "before": 101.0}, "the stock is down since"),
                        ({"cal": report(est=0.02, act=0.05)}, "an estimate near zero makes anything a surprise"), ({"cal": {"q": {}, "next": None}}, "no report"), ({"cal": None}, "no calendar")):
            self.assertEqual(go(world(**kw)).trades, [], why)

    def test_a_miss_with_the_stock_down_since_is_sold_short_only_where_val_could(self):
        kw = dict(cal=report(act=0.9), before=105.0)
        t = go(world(**kw)).trades[0]
        self.assertEqual((t["direction"], t["notional"], t["entryReason"], t["stopPrice"]), ("short", 3000.0, "miss", 108.0))
        self.assertEqual(go(world(before=95.0, cal=report(act=0.9))).trades, [])                      # a miss the market liked
        b = go(world(shortPctSO=0.2, **kw))
        self.assertEqual(b.trades, [])
        self.assertIn("can't be sold short", fs.look_of(b)["AAA"])

    def test_insiders_buying(self):
        two = [buy("Doe Pat", 60000, ago(20)), buy("Roe Kim", 30000, ago(5))]
        for tx, ix, n in ((two, {"buyers": 2}, 1), ([buy("Doe Pat", 60000, ago(20))], {"buyers": 1}, 0), ([buy("Doe Pat", 60000, ago(20), "CEO")], {"buyers": 1, "ceoCfoBuy": True}, 1),
                          ([two[0], buy("Roe Kim", 900, ago(5))], {"buyers": 2}, 0),                  # a reinvested dividend isn't a buyer
                          ([two[0], buy("Fund LP", 9e6, ago(5), "10% owner")], {"buyers": 2}, 0),     # nor is a fund that only owns 10 %
                          ([two[0], buy("Roe Kim", 30000, "2026-09-25")], {"buyers": 2}, 0)):         # 96 days ago
            self.assertEqual(len(go(world(tx=tx, insider=ix)).trades), n, tx)
        t = go(world(tx=two + [sale("Poe Lee", 2e6, ago(9))], insider={"buyers": 2})).trades[0]
        self.assertIn("Against it: 1 insider sold $2.0M", " ".join(t["case"]["see"]))                 # the other side is in the case too

    def test_a_new_activist_filing(self):
        self.assertEqual(go(world(d13=["2026-12-10", "Hill Fund LP", 7.5, 77])).trades[0]["entryReason"], "activist")
        for new in (["2026-11-25", "Hill Fund LP", 7.5, 77], ["2026-12-10", "The Founder", 55.0, 77], ["2026-12-10", "Hill Fund LP", 4.0, 77], [], ["2026-12-10"]):
            self.assertEqual(go(world(d13=new)).trades, [], new)

    def test_two_kinds_agree_six_percent_two_that_dont_nothing(self):
        two = [buy("Doe Pat", 60000, ago(20)), buy("Roe Kim", 30000, ago(5))]
        t = go(world(cal=report(), tx=two, insider={"buyers": 2})).trades[0]
        self.assertEqual((t["allocationPct"], t["setup"], len(t["news"])), (6.0, "beat + insiders", 2))
        b = go(world(cal=report(act=0.9), before=105.0, tx=two, insider={"buyers": 2}))
        self.assertEqual((b.trades, fs.look_of(b)["AAA"]), ([], "the news points both ways"))

    def test_his_field_and_the_guards(self):
        for kw, word in (({"country": "Canada"}, None), ({"isetf": "true"}, None), ({"dv20USD": 1.9e7}, None)):
            b = go(world(cal=report(), **kw))
            self.assertEqual(b.trades, [], word)
        m = world(cal=report())
        m.filings = lambda t: {"insider": {}, "red30": ["4.02"]}
        b = go(m)
        self.assertIn("non-reliance", fs.look_of(b)["AAA"])
        b = go(world(cal=report(nxt=fp.sessions("2027-01-06", 1)[0])))                               # five sessions to the next one: four
        self.assertIn("the next report is due", fs.look_of(b)["AAA"])


class WaysOut(unittest.TestCase):
    def held(self, **kw):
        m = world(cal=report(), **kw)
        return m, go(m)

    def test_eight_percent_against(self):
        m, b = self.held()
        go(fs.move(m, mm=35, AAA=92.5), b)
        self.assertEqual(b.trades[0]["status"], "open")
        go(fs.move(m, hh=18, AAA=91.9), b)
        self.assertEqual((b.trades[0]["exitReason"], b.trades[0]["exitPrice"]), ("stop", 91.9))

    def test_thirty_sessions(self):
        m, b = self.held()
        fs.move(m, day=fp.sessions("2027-02-12", 1)[0])
        self.assertEqual(m.sessions("2026-12-30", m.date), 30)
        go(fs.move(m, day="2027-02-11"), fs.later(b, m, "VANCE"))
        self.assertEqual(b.trades[0]["status"], "open")
        go(fs.move(m, day="2027-02-12"), fs.later(b, m, "VANCE"))
        self.assertEqual(b.trades[0]["exitReason"], "time")

    def test_the_session_before_the_next_report(self):
        m, b = self.held()
        m.earnings = lambda t: report(nxt="2027-01-20")
        go(fs.move(m, day="2027-01-15"), fs.later(b, m, "VANCE"))                                     # a Friday; Monday is a holiday
        self.assertEqual(b.trades[0]["status"], "open")
        go(fs.move(m, day="2027-01-19"), fs.later(b, m, "VANCE"))
        self.assertEqual(b.trades[0]["exitReason"], "report-due")

    def test_the_stock_gives_the_report_back(self):
        m, b = self.held()
        h = m.history("AAA", "TRAPP2")
        m.history = lambda t, r: h + [("2026-12-30", 94.0)]
        go(fs.move(m, day="2026-12-31", AAA=96.0), fs.later(b, m, "VANCE"))
        self.assertEqual(b.trades[0]["exitReason"], "news-reversed")
        self.assertIn("back under the $95.19", b.trades[0]["exitNote"])

    def test_an_insider_he_followed_sells(self):
        two = [buy("Doe Pat", 60000, ago(20)), buy("Roe Kim", 30000, ago(5))]
        m = world(tx=two, insider={"buyers": 2})
        b = go(m)
        m.docs["data/sec/AAA.json"]["insiderTx"] += [sale("Somebody Else", 5e5, "2027-01-04")]
        go(fs.move(m, day="2027-01-05"), fs.later(b, m, "VANCE"))
        self.assertEqual(b.trades[0]["status"], "open")
        m.docs["data/sec/AAA.json"]["insiderTx"] += [sale("Doe Pat", 5e4, "2027-01-05")]
        go(fs.move(m, day="2027-01-06"), fs.later(b, m, "VANCE"))
        self.assertIn("Doe Pat bought and is now selling", b.trades[0]["exitNote"])

    def test_the_activist_leaves(self):
        m = world(d13=["2026-12-10", "Hill Fund LP", 7.5, 77], s13=[{"kind": "13D", "filed": "2026-12-10", "cik": 77, "pct": 7.5}])
        b = go(m)
        m.docs["data/sec/AAA.json"]["s13"] += [{"kind": "13D", "amend": True, "filed": "2027-01-04", "cik": 77, "pct": 3.9}]
        go(fs.move(m, day="2027-01-05"), fs.later(b, m, "VANCE"))
        self.assertIn("activist is down to 3.9 %", b.trades[0]["exitNote"])

    def test_one_of_two_reasons_still_stands(self):
        two = [buy("Doe Pat", 60000, ago(20)), buy("Roe Kim", 30000, ago(5))]
        m = world(cal=report(), tx=two, insider={"buyers": 2})
        b = go(m)
        h = m.history("AAA", "TRAPP2")
        m.history = lambda t, r: h + [("2026-12-30", 94.0)]
        go(fs.move(m, day="2026-12-31", AAA=96.0), fs.later(b, m, "VANCE"))
        self.assertEqual(b.trades[0]["status"], "open")


class ADay(unittest.TestCase):
    def many(self, n=8, sector=lambda i: f"S{i}"):
        rows = [fs.row(f"A{i}", 100.0, sector=sector(i), dv20USD=1e8 - i * 1e6) for i in range(n)]
        m = fs.scene(rows, hist={r["ticker"]: fs.path((4, 95.0), (2, 100.0)) for r in rows})
        m.earnings = lambda t: report()
        return m

    def test_four_a_session_one_look_a_session_and_one_sector_isnt_the_book(self):
        m = self.many()
        b = go(m)
        self.assertEqual([t["ticker"] for t in b.trades], ["A0", "A1", "A2", "A3"])
        go(fs.move(m, mm=35), b)
        self.assertEqual(len(b.trades), 4)
        b = go(fs.move(m, day="2026-12-31"), fs.later(b, m, "VANCE"))
        self.assertEqual(len(b.trades), 8)
        b = go(self.many(sector=lambda i: "Energy"))
        m = b.m
        b = go(fs.move(m, day="2026-12-31"), fs.later(b, m, "VANCE"))
        self.assertEqual(len(b.trades), 4)
        self.assertIn("4 positions the same way in Energy already", fs.look_of(b).values())

    def test_off_opens_nothing_and_a_name_he_closed_waits(self):
        m = self.many(1)
        self.assertEqual(go(m, on=False).trades, [])
        b = go(m)
        go(fs.move(m, mm=35, A0=91.0), b)
        self.assertEqual(b.trades[0]["exitReason"], "stop")
        m.universe["A0"]["closeYest"] = 100.0
        b = go(fs.move(m, day="2026-12-31", A0=100.0), fs.later(b, m, "VANCE"))
        self.assertIn("10 sessions pass before it may be opened again", fs.look_of(b)["A0"])

    def test_a_two_percent_down_day_stops_new_trades(self):
        m = self.many(1)
        b = fs.book(m, "VANCE")
        b.doc["equityCurve"] = [{"date": "2026-12-29", "value": 102100.0}]
        go(m, b)
        self.assertEqual((b.trades, fs.look_of(b)["A0"]), ([], "no new trades now"))


if __name__ == "__main__":
    unittest.main()
