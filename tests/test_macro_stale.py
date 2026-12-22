# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_macro_stale.py
#  z215: stale macro = no macro. A TRAPP2-1 regime_certainty.json / macro/quad.json that missed a whole session (the
#  Chromebook asleep or off - the mirror still serves the old file) is read as unreadable: regime-agnostic, the quad
#  from the market-implied proxy. Run: python -m unittest discover -s tests
#  z260 (#23 item 2): the last good copy - a file that CAN'T BE READ this pass is replaced by the copy the journal kept,
#  judged by z215 exactly like the file (a stale copy is set aside); malformed files, the switch, the journal round trip.
# ============================================================
import os
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("RUNNER_DRY_RUN", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
import bot_runner as br  # noqa: E402


def utc(y, mo, d, h=15, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=timezone.utc)


class Reason(unittest.TestCase):
    def setUp(self):
        self.saved = br.MACRO_MAX_SESSIONS

    def tearDown(self):
        br.MACRO_MAX_SESSIONS = self.saved

    def r(self, stamp, now):
        return br.macro_stale_reason(stamp, now_utc=now)

    def test_friday_is_current_on_monday_not_tuesday(self):
        fri = "2026-12-11T23:00:00+00:00"                                     # Fri 18:00 ET
        self.assertIsNone(self.r(fri, utc(2026, 12, 14)))                       # Mon 10:00 ET
        why = self.r(fri, utc(2026, 12, 15))                                    # Tue 10:00 ET: Monday was missed
        self.assertTrue(why.startswith("written 2026-12-11, before the 2026-12-14 session"), why)

    def test_holidays_are_not_sessions(self):
        self.assertIsNone(self.r("2026-12-24T18:00:00Z", utc(2026, 12, 28)))   # Thu -> Mon over Christmas
        self.assertIsNone(self.r("2027-01-15T22:00:00Z", utc(2027, 1, 19)))    # Fri -> Tue over MLK Day
        self.assertIsNotNone(self.r("2026-11-25T22:00:00Z", utc(2026, 11, 30)))  # Wed -> Mon: Friday 11-27 (a half day) was a session

    def test_the_eastern_day_counts(self):
        self.assertIsNone(self.r("2026-12-15T03:30:00Z", utc(2026, 12, 15)))   # Mon 22:30 ET, read Tue: Monday's
        self.assertIsNotNone(self.r("2026-12-12T04:30:00Z", utc(2026, 12, 15)))  # Fri 23:30 ET (Sat by UTC), read Tue

    def test_dates_and_junk(self):
        self.assertIsNone(self.r("2026-12-11", utc(2026, 12, 14)))
        self.assertIsNotNone(self.r("2026-12-11", utc(2026, 12, 15)))
        self.assertEqual(self.r(None, utc(2026, 12, 14)), "no timestamp")
        self.assertTrue(self.r("soon", utc(2026, 12, 14)).startswith("unreadable timestamp"))

    def test_two_sessions_allowed(self):
        br.MACRO_MAX_SESSIONS = 2
        self.assertIsNone(self.r("2026-12-14T20:00:00Z", utc(2026, 12, 16)))   # Mon file, Wed read
        self.assertIsNotNone(self.r("2026-12-11T20:00:00Z", utc(2026, 12, 16)))

    def test_latest_stamp(self):
        self.assertEqual(br._latest_stamp("2026-12-10T03:00:00Z", None, "2026-12-10T21:30:00+00:00", "x"), "2026-12-10T21:30:00+00:00")
        self.assertEqual(br._latest_stamp("2026-12-09", "2026-12-08T23:00:00Z"), "2026-12-09")
        self.assertIsNone(br._latest_stamp(None, "", "junk"))


class Loaders(unittest.TestCase):
    def setUp(self):
        self.saved = (br.fetch_json, br.NOW_UTC, br.compute_quad_proxy)
        br.MACRO_STALE.clear()
        br.load_lastgood({})                                                    # z260: no copies kept
        br.NOW_UTC = utc(2026, 12, 15)                                          # Tue 10:00 ET

    def tearDown(self):
        br.fetch_json, br.NOW_UTC, br.compute_quad_proxy = self.saved
        br.MACRO_STALE.clear()
        br.load_lastgood({})

    def test_regime_certainty(self):
        doc = {"asOf": "2026-12-11", "generatedAt": "2026-12-11T23:02:35+00:00", "certainty": 0.81, "dialedIn": True}
        br.fetch_json = lambda url, timeout=45: dict(doc)
        self.assertIsNone(br.load_regime_certainty())                           # Friday's call on Tuesday: set aside
        self.assertIn("regime_certainty.json", br.MACRO_STALE)
        doc["generatedAt"] = "2026-12-14T16:32:00+00:00"                        # Monday 11:32 ET mid-day run
        self.assertEqual(br.load_regime_certainty()["certainty"], 0.81)
        self.assertNotIn("regime_certainty.json", br.MACRO_STALE)
        br.fetch_json = lambda url, timeout=45: None
        self.assertEqual(br.load_regime_certainty()["certainty"], 0.81)        # z260: unreadable - the copy just read
        br.load_lastgood({})
        self.assertIsNone(br.load_regime_certainty())                           # no copy kept: unreadable, as before

    def test_quad_falls_back_to_the_proxy(self):
        qd = {"generated_at": "2026-12-11T14:16:00+00:00", "nowcast_generated_at": "2026-12-11T22:31:00+00:00",
              "current": {"quad": 2, "label": "Reflation", "asOf": "2026-12-11", "method": "market-nowcast"}}
        br.fetch_json = lambda url, timeout=45: dict(qd)
        q, note = br.load_real_quad()
        self.assertIsNone(q)
        self.assertTrue(note.startswith("quad.json stale (written 2026-12-11"), note)
        br.compute_quad_proxy = lambda xa, mode: (3, "market-implied proxy")
        self.assertEqual(br.resolve_quad({}, "trending"), (3, "market-implied proxy"))
        qd["nowcast_generated_at"] = "2026-12-14T22:31:00+00:00"                # Monday's 17:30 nowcast
        q, note = br.load_real_quad()
        self.assertEqual(q, 2)
        self.assertIn("market nowcast", note)
        self.assertNotIn("macro/quad.json", br.MACRO_STALE)

    def test_the_risk_report_says_so(self):
        br.MACRO_STALE["regime_certainty.json"] = "written 2026-12-11, before the 2026-12-14 session …"
        import risk_book as rb
        risk = {"book": rb.Book(100_000), "dd": {"scale": 1.0}, "dayChange": None}
        self.assertEqual(br.risk_report(risk, "2026-12-15T15:00:00Z")["macroStale"],
                         {"regime_certainty.json": "written 2026-12-11, before the 2026-12-14 session …"})
        br.MACRO_STALE.clear()
        self.assertIsNone(br.risk_report(risk, "2026-12-15T15:00:00Z")["macroStale"])



class LastGood(unittest.TestCase):
    """z260: the journal's copy of quad.json / regime_certainty.json / fed/monitor.json for a pass that can't read them."""

    QUAD = {"generated_at": "2026-12-14T14:16:00+00:00", "nowcast_generated_at": "2026-12-14T22:31:00+00:00",
            "current": {"quad": 2, "label": "Reflation", "asOf": "2026-12-14", "method": "market-nowcast", "drivers": [1, 2]},
            "official": {"quad": 3, "asOf": "2026-11-01", "gdpQuarter": "2026-07-01"}, "agree": {"note": "disagree on growth"},
            "history": list(range(50))}
    RC = {"asOf": "2026-12-14", "generatedAt": "2026-12-14T16:32:00+00:00", "certainty": 0.81, "dialedIn": True,
          "threshold": 0.65, "mode": "regime-aware", "regime": "expansion", "quadNowcast": 2, "quadOfficial": 3,
          "why": ["a", "b", "c", "d", "e", "f"], "calls": [{"date": "2026-11-12", "correct": True}]}
    FED = {"generatedAt": "2026-12-14T21:00:00+00:00",
           "balanceSheet": {"stance": "QT", "monthlyPaceBn": -25, "netLiquidityBn": 5800, "netLiquidity": [[i, i] for i in range(20)]},
           "statement": {"tone": "neutral", "toneChange": 0, "date": "2026-12-10"}}

    def setUp(self):
        self.saved = (br.fetch_json, br.NOW_UTC, br.MACRO_LASTGOOD_ON)
        br.MACRO_STALE.clear()
        br.load_lastgood({})
        br.NOW_UTC = utc(2026, 12, 15)                                          # Tue 10:00 ET

    def tearDown(self):
        br.fetch_json, br.NOW_UTC, br.MACRO_LASTGOOD_ON = self.saved
        br.MACRO_STALE.clear()
        br.load_lastgood({})

    def serve(self, doc):
        br.fetch_json = lambda url, timeout=45: (dict(doc) if isinstance(doc, dict) else doc)

    def test_quad_copy_when_unreadable(self):
        self.serve(self.QUAD)
        self.assertEqual(br.load_real_quad()[0], 2)
        kept = br.MACRO_LASTGOOD["macro/quad.json"]
        self.assertEqual(kept["firstRead"], "2026-12-15T15:00:00Z")
        self.assertNotIn("history", kept["doc"])                                 # only the fields the bot reads
        self.assertEqual(kept["doc"]["current"], {"quad": 2, "method": "market-nowcast", "label": "Reflation", "asOf": "2026-12-14"})
        br.NOW_UTC = utc(2026, 12, 15, 15, 30)
        br.load_real_quad()                                                      # unchanged content: firstRead stays
        self.assertEqual(br.MACRO_LASTGOOD["macro/quad.json"]["firstRead"], "2026-12-15T15:00:00Z")
        self.serve(None)                                                         # the mirror and GitHub both fail
        q, note = br.load_real_quad()
        self.assertEqual(q, 2)
        self.assertTrue(note.startswith("quad 2 (market nowcast, Reflation, as of 2026-12-14) · official Q3 as of 2026-11-01"), note)
        self.assertTrue(note.endswith("· the last good copy (first read 2026-12-15T15:00:00Z; quad.json unreadable this pass)"), note)
        self.assertEqual(br.MACRO_COPY, {"macro/quad.json": "2026-12-15T15:00:00Z"})

    def test_a_stale_copy_is_set_aside_like_a_stale_file(self):
        self.serve(self.QUAD)
        br.load_real_quad()
        self.serve(None)
        br.NOW_UTC = utc(2026, 12, 17)                                           # Thursday: Monday's quad missed Wednesday
        q, note = br.load_real_quad()
        self.assertIsNone(q)
        self.assertTrue(note.startswith("quad.json stale (written 2026-12-14"), note)
        self.assertIn("the last good copy", note)
        self.assertIn("macro/quad.json", br.MACRO_STALE)
        self.assertEqual(br.MACRO_COPY, {})

    def test_no_copy_no_file_as_before(self):
        self.serve(None)
        self.assertEqual(br.load_real_quad(), (None, "no quad file"))
        self.assertIsNone(br.load_regime_certainty())
        self.assertIsNone(br.fed_context())
        self.assertEqual(br.MACRO_COPY, {})

    def test_regime_copy(self):
        self.serve(self.RC)
        self.assertEqual(br.load_regime_certainty()["certainty"], 0.81)
        doc = br.MACRO_LASTGOOD["regime_certainty.json"]["doc"]
        self.assertNotIn("calls", doc)
        self.assertEqual(doc["why"], ["a", "b", "c", "d", "e"])
        self.serve(None)
        rc = br.load_regime_certainty()
        self.assertEqual((rc["certainty"], rc["dialedIn"], rc["regime"], rc["quadNowcast"]), (0.81, True, "expansion", 2))
        self.assertEqual(br.MACRO_COPY, {"regime_certainty.json": "2026-12-15T15:00:00Z"})
        self.assertEqual(br.regime_call_outcomes(rc), {})                       # the ex-post marks wait for the file
        br.NOW_UTC = utc(2026, 12, 17)
        br.MACRO_COPY.clear()
        self.assertIsNone(br.load_regime_certainty())                           # stale copy: regime-agnostic, as for the file
        self.assertIn("regime_certainty.json", br.MACRO_STALE)
        self.assertEqual(br.MACRO_COPY, {})

    def test_a_malformed_file_is_not_covered(self):
        self.serve(self.RC)
        br.load_regime_certainty()
        self.serve({"error": "half a file"})
        self.assertIsNone(br.load_regime_certainty())
        self.assertEqual(br.MACRO_COPY, {})

    def test_fed_copy_only_while_current(self):
        self.serve(self.FED)
        ctx = br.fed_context()
        self.assertEqual((ctx["stance"], ctx["netLiquidity13wBn"], ctx["asOf"]), ("QT", 13, "2026-12-14T21:00:00+00:00"))
        self.serve(None)
        c = br.fed_context()
        self.assertEqual(c, dict(ctx, fromCopy="2026-12-15T15:00:00Z"))
        self.assertEqual(br.MACRO_COPY, {"fed/monitor.json": "2026-12-15T15:00:00Z"})
        br.MACRO_COPY.clear()
        br.NOW_UTC = utc(2026, 12, 17)
        self.assertIsNone(br.fed_context())
        self.assertEqual(br.MACRO_COPY, {})

    def test_switch_off(self):
        self.serve(self.RC)
        br.load_regime_certainty()
        br.MACRO_LASTGOOD_ON = False
        self.serve(None)
        self.assertIsNone(br.load_regime_certainty())
        self.assertIn("regime_certainty.json", br.MACRO_LASTGOOD)                # still kept

    def test_journal_round_trip_and_the_risk_report(self):
        self.serve(self.RC)
        br.load_regime_certainty()
        state = {"trades": []}
        br.save_lastgood(state)
        self.assertEqual(list(state["macroLastGood"]), ["regime_certainty.json"])
        br.load_lastgood({})
        self.assertEqual(br.MACRO_LASTGOOD, {})
        br.load_lastgood({"macroLastGood": dict(state["macroLastGood"], junk=5, bad={"doc": 3})})
        self.assertEqual(list(br.MACRO_LASTGOOD), ["regime_certainty.json"])
        self.serve(None)
        self.assertEqual(br.load_regime_certainty()["certainty"], 0.81)          # a new pass, the file unreadable
        import risk_book as rb
        risk = {"book": rb.Book(100_000), "dd": {"scale": 1.0}, "dayChange": None}
        self.assertEqual(br.risk_report(risk, "2026-12-15T15:00:00Z")["macroCopy"], {"regime_certainty.json": "2026-12-15T15:00:00Z"})
        empty = {}
        br.load_lastgood({})
        br.save_lastgood(empty)
        self.assertEqual(empty, {})                                              # nothing kept: no key written


if __name__ == "__main__":
    unittest.main()
