# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_macro_stale.py
#  z215: stale macro = no macro. A TRAPP2-1 regime_certainty.json / macro/quad.json that missed a whole session (the
#  Chromebook asleep or off - the mirror still serves the old file) is read as unreadable: regime-agnostic, the quad
#  from the market-implied proxy. Run: python -m unittest discover -s tests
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
        br.NOW_UTC = utc(2026, 12, 15)                                          # Tue 10:00 ET

    def tearDown(self):
        br.fetch_json, br.NOW_UTC, br.compute_quad_proxy = self.saved
        br.MACRO_STALE.clear()

    def test_regime_certainty(self):
        doc = {"asOf": "2026-12-11", "generatedAt": "2026-12-11T23:02:35+00:00", "certainty": 0.81, "dialedIn": True}
        br.fetch_json = lambda url, timeout=45: dict(doc)
        self.assertIsNone(br.load_regime_certainty())                           # Friday's call on Tuesday: set aside
        self.assertIn("regime_certainty.json", br.MACRO_STALE)
        doc["generatedAt"] = "2026-12-14T16:32:00+00:00"                        # Monday 11:32 ET mid-day run
        self.assertEqual(br.load_regime_certainty()["certainty"], 0.81)
        self.assertNotIn("regime_certainty.json", br.MACRO_STALE)
        br.fetch_json = lambda url, timeout=45: None
        self.assertIsNone(br.load_regime_certainty())                           # unreadable: as before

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


if __name__ == "__main__":
    unittest.main()
