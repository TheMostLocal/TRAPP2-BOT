# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_business_links.py
#  z214: the Business Web in the risk book - circular money loops and controlling stakes count as one bet in the
#  cluster check (risk_book.business_links / Book.linked_with / Book.check; bot_runner.load_links / build_risk).
#  Run: python -m unittest discover -s tests
# ============================================================
import math
import os
import random
import sys
import unittest
from pathlib import Path

os.environ.setdefault("RUNNER_DRY_RUN", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
import risk_book as rb  # noqa: E402

# the shape of TRAPP2-ANALYTICS data/web/money.json (12-10: 16 loops, 221 edges) - a few of its real rows
MONEY = {"asOf": "2026-12-10T14:22:19Z",
         "loops": [{"path": ["AMD", "ANT", "MSFT", "OPENAI", "AMD"], "edges": ["R006", "R012", "R019", "R022"]},
                   {"path": ["ANT", "MSFT", "OPENAI", "NVDA", "ANT"], "edges": []},
                   {"path": ["ANT", "GOOGL", "ANT"], "edges": []},
                   {"path": ["AMD", "META", "AMD"], "edges": []},
                   {"path": ["CRWV", "NVDA", "CRWV"], "edges": []}],
         "edges": [{"type": "owns", "from": "BN", "to": "BAM", "pct": 72.8},
                   {"type": "owns", "from": "BRK-A", "to": "OXY", "pct": 32.7},
                   {"type": "owns", "from": "OXY", "to": "WES", "pct": 38.3},
                   {"type": "owns", "from": "BRK-A", "to": "BAC", "pct": 6.6},          # a 13G stake: not control
                   {"type": "owns", "from": "GOOGL", "to": "ANT", "pct": 14.0},         # already on a loop
                   {"type": "owns", "from": "NVDA", "to": "ANT", "pct": None},
                   {"type": "commits", "from": "ANT", "to": "AVGO", "pct": 50.0}]}      # only 'owns' is a stake


def rets(seed, n=120):
    """Independent daily returns (corr ~ 0 with each other): the links must bind without help from correlation."""
    g = random.Random(seed)
    return {f"2026-{1 + k // 28:02d}-{1 + k % 28:02d}": 0.02 * g.gauss(0, 1) for k in range(n)}


class Links(unittest.TestCase):
    def test_loops_and_control(self):
        links, meta = rb.business_links(MONEY, control_pct=20)
        self.assertEqual(meta["asOf"], "2026-12-10T14:22:19Z")
        self.assertEqual(links["AMD"]["MSFT"], "money loop AMD → ANT → MSFT → OPENAI → AMD")
        self.assertEqual(links["MSFT"]["AMD"], links["AMD"]["MSFT"])                       # both directions
        self.assertEqual(links["NVDA"]["ANT"], "money loop ANT → MSFT → OPENAI → NVDA → ANT")
        self.assertEqual(links["ANT"]["MSFT"], "money loop AMD → ANT → MSFT → OPENAI → AMD")   # the first reason kept
        self.assertEqual(links["BAM"]["BN"], "BN owns 72.8 % of BAM")
        self.assertEqual(links["OXY"]["BRK-A"], "BRK-A owns 32.7 % of OXY")
        self.assertNotIn("BAC", links)                                                       # 6.6 %: a stake, not control
        self.assertNotIn("AVGO", links.get("ANT", {}))                                       # a commitment isn't a stake
        self.assertEqual(meta["controlPairs"], 3)
        # loops: {AMD,ANT,MSFT,OPENAI} 6 + {ANT,MSFT,OPENAI,NVDA} 3 new (NVDA's) + {ANT,GOOGL} 1 + {AMD,META} 1 + {CRWV,NVDA} 1
        self.assertEqual(meta["loopPairs"], 12)

    def test_unreadable(self):
        self.assertEqual(rb.business_links(None), ({}, {"asOf": None, "loopPairs": 0, "controlPairs": 0}))
        self.assertEqual(rb.business_links({"loops": "x", "edges": [None, {"type": "owns", "pct": "n/a"}]})[0], {})

    def test_share_classes_are_one_name(self):
        self.assertEqual([rb.link_key(t) for t in ("goog", "BRK.B", "BRK-B", "FOX", "nvda")],
                         ["GOOGL", "BRK-A", "BRK-A", "FOXA", "NVDA"])


class Check(unittest.TestCase):
    B = 100_000

    def book(self, *held):
        bk = rb.Book(self.B)
        bk.links, bk.links_meta = rb.business_links(MONEY, control_pct=20)
        for i, (t, d) in enumerate(held):
            bk.add(t, f"S{i}", d, 1_000, 1_000 if d == "long" else -1_000, rets=rets(10 + i))
        return bk

    def test_a_third_ai_loop_long_is_one_bet(self):
        bk = self.book(("MSFT", "long"), ("NVDA", "long"))
        self.assertEqual(bk.cluster_of(rets(99), 1), [])                                    # returns alone: no cluster
        ok, why = bk.check("ANT", "Tech", "long", 1_000, 1_000, 1.0, rets(99), 10)
        self.assertFalse(ok)
        self.assertTrue(why.startswith("linked (Business Web): MSFT - money loop"), why)
        self.assertIn("NVDA - money loop ANT → MSFT → OPENAI → NVDA → ANT", why)
        self.assertEqual(bk.rejects, {"linked (Business Web)": 1})
        self.assertTrue(bk.check("ANT", "Tech", "short", 1_000, -1_000, 1.0, rets(99), 10)[0], "a short isn't the same bet")
        self.assertTrue(bk.check("META", "Tech", "long", 1_000, 1_000, 1.0, rets(99), 10)[0], "META's loop is AMD's - not held")

    def test_one_link_is_not_a_cluster(self):
        bk = self.book(("MSFT", "long"), ("XOM", "long"))
        self.assertTrue(bk.check("ANT", "Tech", "long", 1_000, 1_000, 1.0, rets(99), 10)[0])

    def test_a_link_plus_a_correlated_name(self):
        common = rets(1)
        twin = {k: v + 0.002 * random.Random(k).gauss(0, 1) for k, v in common.items()}
        bk = rb.Book(self.B)
        bk.links, _ = rb.business_links(MONEY, control_pct=20)
        bk.add("XLK", "Tech", "long", 1_000, 1_000, rets=common)                           # moves with the candidate
        bk.add("MSFT", "Tech2", "long", 1_000, 1_000, rets=rets(3))                         # linked to it
        ok, why = bk.check("ANT", "Tech3", "long", 1_000, 1_000, 1.0, twin, 10)
        self.assertFalse(ok)
        self.assertTrue(why.startswith("linked (Business Web): moves with XLK (+"), why)
        self.assertIn("MSFT - money loop", why)

    def test_correlation_alone_keeps_its_old_reason(self):
        common = rets(1)
        bk = rb.Book(self.B)
        bk.links, _ = rb.business_links(MONEY, control_pct=20)
        for i, t in enumerate(("MPC", "VLO")):
            bk.add(t, "Energy", "long", 1_000, 1_000, rets={k: v + 0.001 * random.Random(i * 1000 + j).gauss(0, 1)
                                                            for j, (k, v) in enumerate(common.items())})
        ok, why = bk.check("PSX", "Industrials", "long", 1_000, 1_000, 1.0, common, 10)
        self.assertFalse(ok)
        self.assertTrue(why.startswith("cluster: moves with MPC"), why)

    def test_controlling_stakes_and_share_classes(self):
        bk = self.book(("BRK-B", "long"), ("WES", "long"))                                 # BRK-B = BRK-A's business
        self.assertEqual([t for t, _ in bk.linked_with("OXY", 1)], ["BRK-B", "WES"])
        ok, why = bk.check("OXY", "Energy", "long", 1_000, 1_000, 1.0, rets(99), 10)
        self.assertFalse(ok)
        self.assertIn("BRK-B - BRK-A owns 32.7 % of OXY", why)
        self.assertIn("WES - OXY owns 38.3 % of WES", why)
        bk2 = self.book(("GOOG", "long"), ("MSFT", "long"))
        self.assertFalse(bk2.check("ANT", "Tech", "long", 1_000, 1_000, 1.0, rets(99), 10)[0])   # GOOG is GOOGL

    def test_the_same_name_held_is_not_a_link(self):
        bk = self.book(("ANT", "long"), ("MSFT", "long"))
        self.assertEqual([t for t, _ in bk.linked_with("ANT", 1)], ["MSFT"])

    def test_off_switch(self):
        bk = self.book(("MSFT", "long"), ("NVDA", "long"))
        old = rb.LINKS_ON
        try:
            rb.LINKS_ON = False
            self.assertTrue(bk.check("ANT", "Tech", "long", 1_000, 1_000, 1.0, rets(99), 10)[0])
        finally:
            rb.LINKS_ON = old

    def test_options_and_rateless_positions_count(self):
        bk = rb.Book(self.B)
        bk.links, _ = rb.business_links(MONEY, control_pct=20)
        bk.add("MSFT", "Tech", "long", 500, 500, instrument="option")                       # no returns on file
        bk.add("NVDA", "Tech", "long", 1_000, 1_000)
        self.assertFalse(bk.check("ANT", "Tech", "long", 1_000, 1_000, 1.0, None, 10)[0])

    def test_summary_and_knobs(self):
        bk = self.book(("MSFT", "long"))
        self.assertEqual(bk.summary()["businessLinks"]["controlPairs"], 3)
        self.assertEqual(rb.knobs()["businessLinks"], {"on": rb.LINKS_ON, "controlPct": rb.LINK_CONTROL_PCT})


class Runner(unittest.TestCase):
    def setUp(self):
        import bot_runner as br
        self.br = br
        self.saved = (br.fetch_json, br._LINKS.copy())
        br._LINKS.update(loaded=False, links={}, meta={})

    def tearDown(self):
        self.br.fetch_json = self.saved[0]
        self.br._LINKS.clear()
        self.br._LINKS.update(self.saved[1])

    def test_load_once(self):
        calls = []
        self.br.fetch_json = lambda url, timeout=45: calls.append(url) or MONEY
        a = self.br.load_links()
        b = self.br.load_links()
        self.assertIs(a, b)
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].endswith("/TRAPP2-ANALYTICS/main/data/web/money.json"))
        self.assertIn("MSFT", a["links"]["AMD"])

    def test_unreadable_is_correlation_only(self):
        self.br.fetch_json = lambda url, timeout=45: None
        self.assertEqual(self.br.load_links()["links"], {})

    def test_a_risk_book_from_before_z214(self):
        saved = rb.business_links
        try:
            del rb.business_links
            self.br.fetch_json = lambda url, timeout=45: self.fail("no read without business_links")
            self.assertEqual(self.br.load_links()["links"], {})
        finally:
            rb.business_links = saved

    def test_build_risk_hands_the_links_to_the_book(self):
        self.br.fetch_json = lambda url, timeout=45: MONEY
        saved = self.br.trend_beta_scale
        try:
            self.br.trend_beta_scale = lambda: (1.0, None)
            state = {"bankroll": 100_000, "trades": [
                {"ticker": "MSFT", "status": "open", "direction": "long", "shares": 10, "entryPrice": 400, "sector": "Technology"},
                {"ticker": "NVDA", "status": "open", "direction": "long", "shares": 10, "entryPrice": 180, "sector": "Technology"}]}
            risk = self.br.build_risk(state, {}, None, None, False)
        finally:
            self.br.trend_beta_scale = saved
        bk = risk["book"]
        self.assertEqual(bk.links_meta["controlPairs"], 3)
        self.assertEqual([t for t, _ in bk.linked_with("ANT", 1)], ["MSFT", "NVDA"])
        ok, why = bk.check("ANT", "Communication Services", "long", 1_000, 1_000, 1.0, None, 10)
        self.assertFalse(ok)
        self.assertIn("linked (Business Web)", why)


if __name__ == "__main__":
    unittest.main()
