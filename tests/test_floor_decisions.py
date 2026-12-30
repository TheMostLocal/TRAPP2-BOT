# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_floor_decisions.py
#  z295: the decision log (build order #10, §1o chip 4) - data/floor/decisions.json. One record per trade from its
#  own entry fields (desk, thesis, evidence with the side each signal leaned, context labelled fact / sourced / model
#  estimate, conviction as confidence, sizing, the exit plan, what it knew when); a record is kept as first written and
#  never dropped; a closed trade's review against SPY and its sector's ETF over the same days is added once. Nothing
#  here changes how the bot trades.
#  Run: python -m unittest discover -s tests
# ============================================================
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("RUNNER_DRY_RUN", "1")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import floor as fl  # noqa: E402

# Trades shaped as the runner writes them (12-24's PLTR long and a short like 12-17's MCHI), trimmed.
LONG = {"id": "PLTR-2026-12-24-runner-1", "ticker": "PLTR", "name": "Palantir Technologies Inc.", "sector": "Technology",
        "direction": "long", "instrument": "shares", "style": "core", "mode": "explore", "status": "open",
        "entryDate": "2026-12-24", "entryAt": "2026-12-24T15:05:00+00:00", "entryQuoteAt": "2026-12-24T15:00:06+00:00",
        "entrySession": "early close (1:00 pm ET)", "entryPrice": 208.55, "currency": "USD", "stopPrice": 156.4125,
        "targetPrice": None, "minHoldDays": 15, "horizonDaysPlanned": 180, "plannedExitBy": "2027-09-02", "horizonClass": "long",
        "notional": 893.45, "allocationPct": 0.84, "leverage": 1, "fees": 0.45, "conviction": 0.309, "confidence": 0.789,
        "longTermLean": 0.709, "primaryTrigger": "trend", "entryReason": "blend", "horizonReason": "conf 0.79 on slow signals (lean 0.71)",
        "rationale": ["CORE · conf 0.79 · score 0.31. Triggers: trend +0.54, health +0.52", "second line", "third", "fourth"],
        "components": {"trend": 0.539, "health": 0.517, "meanReversion": -0.02, "momentum": 0.233, "fed": 0},
        "risk": {"riskPct": 0.209, "sizedBy": "risk budget · warning x0.90", "effStopPct": 25.0},
        "valuation": {"pe": 139.97, "peMedian": 25.82, "ps": 68.95, "psMedian": 3.1, "pb": None},
        "creditAtEntry": {"r": "A", "o": "stable", "src": "model", "asOf": "2026-12-23"},
        "mgmtAtEntry": {"score": 54, "label": "watch", "evidence": 125, "asOf": "2026-12-24T12:35:24Z"},
        "webAtEntry": {"links": 1, "n5": 1, "sum5": 7.3, "etfPct": 0.03, "chains": 3, "asOf": "2026-12-24T14:22:30Z"},
        "warningAtEntry": {"risk": 51.1, "level": "moderate", "regime": "late cycle (debt-fuelled)"},
        "regimeContext": {"regime": "neutral", "quad": 4, "botMode": "risk-on"},
        "trendsAtEntry": {"state": "sell-off", "label": "sell-off"},
        "catalyst": {"type": "earnings", "date": "2027-02-01", "days": 39},
        "filings": {"red30": [], "insiderBuyers90": 0, "insiderSellers90": 7},
        "liquidity": {"dv20": 3668000000}}
SHORT = {"id": "MCHI-2026-12-17-runner-2", "ticker": "MCHI", "sector": "Unknown", "direction": "short", "instrument": "shares",
         "status": "closed", "entryDate": "2026-12-17", "exitDate": "2026-12-22", "entryAt": "2026-12-17T15:05:01+00:00",
         "exitAt": "2026-12-22T15:35:01+00:00", "entryPrice": 46.0, "exitPrice": 46.92, "returnPct": -2.0, "realizedPL": -3.78,
         "won": False, "exitReason": "stop", "conviction": -0.355, "confidence": 0.843,
         "components": {"trend": -0.301, "momentum": -0.369, "crossAsset": -1, "meanReversion": 0.1},
         "lesson": {"verdict": "loss", "nudges": {"crossAsset": -0.025, "momentum": -0.0092, "meanReversion": 0.004}}}
SPY = [("2026-12-15", 700.0), ("2026-12-16", 702.0), ("2026-12-17", 690.0), ("2026-12-18", 695.0), ("2026-12-22", 714.0),
       ("2026-12-23", 716.0)]
XLK = [("2026-12-16", 300.0), ("2026-12-22", 309.0)]


def closes(tk):
    return {"SPY": SPY, "XLK": XLK}.get(tk)


class Record(unittest.TestCase):
    def test_long_record_from_its_entry_fields(self):
        r = fl.decision_record(LONG, "2026-12-24T15:07:29Z")
        self.assertEqual((r["desk"], r["atEntry"], r["status"], r["review"]), ("VAL", True, "open", None))
        self.assertEqual(r["thesis"]["kind"], fl.OPINION)
        self.assertTrue(r["thesis"]["text"].startswith("CORE · conf 0.79"))
        self.assertEqual(r["thesis"]["more"], ["second line", "third"])
        self.assertEqual([(e["signal"], e["leaned"]) for e in r["evidence"]],
                         [("trend", "its way"), ("health", "its way"), ("momentum", "its way"), ("meanReversion", "against")])
        self.assertTrue(all(e["kind"] == fl.MODEL for e in r["evidence"]))                   # a zero signal is left out
        ctx = {c["what"]: c for c in r["context"]}
        self.assertEqual((ctx["price"]["kind"], ctx["price"]["asOf"]), (fl.FACT, "2026-12-24T15:00:06+00:00"))
        self.assertEqual(ctx["valuation (vs the sector's median)"]["value"], "P/E 140 vs 25.8 · P/S 69 vs 3.1")
        self.assertEqual(ctx["credit"]["kind"], fl.MODEL)                                     # TRAPP2-CREDIT's own model
        self.assertEqual(ctx["management (SEC filings)"]["value"], "54 (watch), 125 filings")
        self.assertEqual(ctx["Business Web (SEC filings)"]["kind"], fl.SOURCED)
        self.assertEqual(ctx["Business Web (SEC filings)"]["value"], "money links 1 · supply chains 3 · the books' ETFs hold 0.03 %")
        self.assertEqual(ctx["next catalyst"]["value"], "earnings 2027-02-01 (39 days)")
        self.assertEqual(ctx["SEC filings"]["value"], "insiders 90 d: 0 buying, 7 selling")
        self.assertEqual(ctx["liquidity"]["value"], "$3,668M a day (20 d)")
        self.assertEqual(r["conviction"]["note"], "confidence in the call - not a probability of winning")
        self.assertEqual((r["sizing"]["riskPct"], r["sizing"]["sizedBy"]), (0.209, "risk budget · warning x0.90"))
        self.assertEqual((r["exit"]["stop"], r["exit"]["minHoldDays"], r["exit"]["plannedExitBy"]), (156.4125, 15, "2027-09-02"))
        self.assertFalse(r["exit"]["asStood"])
        self.assertEqual(r["knew"]["web"], "2026-12-24T14:22:30Z")
        self.assertEqual(r["knew"]["decided"], "2026-12-24T15:05:00+00:00")

    def test_a_record_written_later_says_so(self):
        r = fl.decision_record(LONG, "2026-12-26T15:05:00Z")
        self.assertFalse(r["atEntry"])
        self.assertTrue(r["exit"]["asStood"])
        self.assertFalse(fl.decision_record(dict(LONG, entryAt=None), "2026-12-24T15:07:29Z")["atEntry"])

    def test_short_signals_lean_by_the_trades_sign(self):
        r = fl.decision_record(SHORT, "2026-12-23T00:00:00Z")
        lean = {e["signal"]: e["leaned"] for e in r["evidence"]}
        self.assertEqual(lean, {"crossAsset": "its way", "momentum": "its way", "trend": "its way", "meanReversion": "against"})
        self.assertEqual(r["context"], [{"what": "price", "value": "46", "kind": fl.FACT}])  # what it had, nothing invented


class Review(unittest.TestCase):
    def test_short_against_the_market_and_its_lesson(self):
        rv = fl.post_trade_review(SHORT, closes)
        # SPY: the close before 12-17 (702) -> 12-22 (714) = +1.71 %; the short's stock move: 46 -> 46.92 = -2.0 % its way
        self.assertEqual((rv["marketPct"], rv["stockPct"], rv["vsMarketPts"]), (1.71, -2.0, -0.29))
        self.assertEqual(rv["read"], "lost and trailed the market")
        self.assertEqual((rv["holdDays"], rv["sectorEtf"], rv["sectorPct"]), (5, None, None))      # no sector ETF
        self.assertEqual(rv["lesson"], {"verdict": "loss", "validated": ["meanReversion"], "misled": ["crossAsset", "momentum"]})
        self.assertEqual((rv["kind"], rv["stockFrom"], rv["pl"]), (fl.FACT, "prices", -3.78))
        # won / lost as the ledger counts it (exit + trims - the floor's numbers), when given: an old partial sell can win
        rv = fl.post_trade_review(SHORT, closes, pl=12.5)
        self.assertEqual((rv["won"], rv["pl"], rv["read"]), (True, 12.5, "won, but the market did as well or better - its move more than the pick"))
        # an older exit that kept no price (rebalance-cash): the booked return stands in for shares, never a 0
        rv = fl.post_trade_review(dict(SHORT, exitPrice=None, returnPct=5.24, won=True), closes)
        self.assertEqual((rv["stockPct"], rv["stockFrom"], rv["vsMarketPts"]), (5.24, "booked return", 6.95))
        rv = fl.post_trade_review(dict(SHORT, exitPrice=None, returnPct=0), closes)
        self.assertEqual((rv["stockPct"], rv["vsMarketPts"], rv["read"]), (None, None, "no stock move on file - the market's move only"))
        self.assertIsNone(fl.post_trade_review(dict(SHORT, exitPrice=None, instrument="option", returnPct=40.0), closes)["stockPct"])

    def test_long_with_its_sector_and_the_reads(self):
        t = dict(LONG, status="closed", exitDate="2026-12-22", entryDate="2026-12-17", exitPrice=229.405, realizedPL=90.0, won=True)
        rv = fl.post_trade_review(t, closes, "XLK")
        self.assertEqual((rv["stockPct"], rv["marketPct"], rv["vsMarketPts"]), (10.0, 1.71, 8.29))
        self.assertEqual((rv["sectorEtf"], rv["sectorPct"], rv["vsSectorPts"]), ("XLK", 3.0, 7.0))
        self.assertEqual(rv["read"], "won and beat the market")
        rv = fl.post_trade_review(dict(t, exitPrice=210.0), closes, "XLK")                 # +0.7 % while SPY +1.71 %
        self.assertEqual(rv["read"], "won, but the market did as well or better - its move more than the pick")
        rv = fl.post_trade_review(dict(t, exitPrice=207.0, won=False, realizedPL=-1.0), closes)
        self.assertEqual(rv["read"], "lost and trailed the market")
        rv = fl.post_trade_review(dict(t, exitPrice=207.0, won=False, realizedPL=-1.0), lambda tk: [("2026-12-16", 700.0), ("2026-12-22", 680.0)])
        self.assertEqual(rv["read"], "lost, but less than the market moved against it - the market's move")

    def test_no_review_without_spy_or_while_open(self):
        self.assertIsNone(fl.post_trade_review(LONG, closes))                                # open
        self.assertIsNone(fl.post_trade_review(SHORT, lambda tk: None))                     # no SPY - asked again later
        self.assertIsNone(fl.post_trade_review(SHORT, lambda tk: [("2026-12-20", 1.0)]))    # no close before the entry
        self.assertEqual(fl.move_pct(SPY, "2026-12-17", "2026-12-21"), round((695 / 702 - 1) * 100, 2))   # last close on or before


class Doc(unittest.TestCase):
    def test_kept_as_first_written_and_reviewed_once(self):
        st = {"trades": [LONG, SHORT, {"id": "X-void", "status": "void", "exitReason": "busted (C-1): no fill was possible"}, {"no": "id"}]}
        d1, n1 = fl.decisions_doc(st, None, closes, "2026-12-24T15:07:29Z", lambda t: None)
        self.assertEqual(n1, {"new": 3, "reviewed": 1})
        self.assertEqual(list(d1["records"]), [LONG["id"], SHORT["id"], "X-void"])
        self.assertEqual(d1["counts"], {"records": 3, "atEntry": 1, "withReview": 1})
        self.assertIn("asStood", d1["exitNote"])
        self.assertIn("booked return", d1["reviewBasis"])
        self.assertEqual(d1["desks"], {"VAL": {"records": 3, "open": 1, "closed": 1, "reviewed": 1, "beatMarket": 0}})
        self.assertEqual(d1["records"]["X-void"]["void"], "busted (C-1): no fill was possible")
        # the next pass: PLTR's stop trailed, its thesis text changed, and it closed - the entry part stays as first written
        later = dict(LONG, stopPrice=190.0, rationale=["rewritten"], status="closed", exitDate="2026-12-31", exitPrice=220.0,
                     won=True, realizedPL=50.0)
        prev = json.loads(json.dumps(d1))
        d2, n2 = fl.decisions_doc({"trades": [later, SHORT]}, prev, closes, "2026-12-31T21:00:00Z")
        r = d2["records"][LONG["id"]]
        self.assertEqual((r["exit"]["stop"], r["thesis"]["text"][:4], r["recordedAt"]), (156.4125, "CORE", "2026-12-24T15:07:29Z"))
        self.assertEqual(r["status"], "closed")
        self.assertEqual(r["review"]["marketPct"], 0.0)                                     # 12-23's close both ends: the last on file
        self.assertEqual(n2, {"new": 0, "reviewed": 1})
        self.assertIn("X-void", d2["records"])                                              # never dropped
        self.assertEqual(d2["records"][SHORT["id"]]["review"], d1["records"][SHORT["id"]]["review"])   # reviewed once
        d3, n3 = fl.decisions_doc({"trades": [later, SHORT]}, json.loads(json.dumps(d2)), lambda tk: [("2026-12-01", 1.0), ("2026-12-31", 2.0)], "t")
        self.assertEqual(d3["records"], json.loads(json.dumps(d2))["records"])                # nothing re-reviewed
        self.assertEqual(n3, {"new": 0, "reviewed": 0})

    def test_unreadable_previous_file_and_the_writer(self):
        d, n = fl.decisions_doc({"trades": [SHORT]}, {"records": ["not", "a", "dict"]}, None, "t")
        self.assertEqual((n, d["records"][SHORT["id"]]["review"]), ({"new": 1, "reviewed": 0}, None))  # no closes: no review yet
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "floor" / "decisions.json"
            self.assertTrue(fl.write(d, p))
            self.assertFalse(fl.write(dict(d, asOf="later"), p))                               # only asOf changed
            self.assertEqual(json.loads(p.read_text())["records"][SHORT["id"]]["ticker"], "MCHI")


class Runner(unittest.TestCase):
    def test_written_with_the_floor_file_and_staged(self):
        src = (ROOT / "pipeline" / "bot_runner.py").read_text()
        self.assertIn("    write_decisions(dict(state, trades=", src)                         # after write_floor's own file; z360: with the other traders' trades
        self.assertIn('STATE_FILE.parent / "floor" / "decisions.json"', src)
        self.assertIn('load_history_dated(tk, "TRAPP2-1")', src)
        self.assertIn('lambda t: SECTOR_TO_ETF.get(t.get("sector")), _trade_pl)', src)                # the floor's P/L
        for wf in ("bot-runner.yml", "bot-actions.yml"):                                     # data/floor - the folder
            self.assertIn("git add -A data/floor", (ROOT / ".github" / "workflows" / wf).read_text())


if __name__ == "__main__":
    unittest.main()
