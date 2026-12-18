# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_management.py
#  z228: the management score in the bot (TRAPP2-ANALYTICS data/sec/management/index.json). A scored company is the
#  'management' component ((score - 60) / 40, clipped; nothing within a point of neutral); 'not scored' gives none;
#  a stale file / shadow / off give none but the trade still records mgmtAtEntry; funds have none; it is a long-term,
#  company signal with base weight 0.08 and never more than FACTOR_CAP of the blend.
#  Run: python -m unittest discover -s tests
# ============================================================
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ.setdefault("RUNNER_DRY_RUN", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
import bot_runner as br  # noqa: E402

TODAY = datetime.now(timezone.utc).strftime("%Y-%m-%d")
SCORES = {"NVDA": [54, "watch", 75], "ACN": [76, "strong", 40], "OPTU": [19, "poor", 30], "TSLA": [60, "steady", 50],
          "ABC": [61, "steady", 12], "NEWCO": [None, "not scored", 2]}


class Base(unittest.TestCase):
    def setUp(self):
        self.saved = (dict(br._MGMT), br.MANAGEMENT_MODE, br.fetch_json)

    def tearDown(self):
        br._MGMT.clear()
        br._MGMT.update(self.saved[0])
        br.MANAGEMENT_MODE = self.saved[1]
        br.fetch_json = self.saved[2]

    def load(self, scores=SCORES, as_of=TODAY + "T20:00:00Z", mode="on"):
        br.MANAGEMENT_MODE = mode
        br._MGMT.clear()
        br._MGMT.update({"loaded": False, "by": {}, "asOf": None, "stale": True, "n": 0, "scored": 0})
        br.fetch_json = lambda url, timeout=45: {"asOf": as_of, "version": 1, "scores": scores}
        return br.load_management()


class Component(Base):
    def test_scale_and_clip(self):
        m = self.load()
        self.assertEqual((m["n"], m["scored"], m["stale"]), (6, 5, False))
        self.assertEqual(br.management_signal("NVDA"), -0.15)
        self.assertEqual(br.management_signal("acn"), 0.4)
        self.assertEqual(br.management_signal("OPTU"), -1.0)           # (19 - 60) / 40 clipped

    def test_neutral_not_scored_and_unknown_give_none(self):
        self.load()
        self.assertIsNone(br.management_signal("TSLA"))                  # 60 = nothing on file
        self.assertIsNone(br.management_signal("ABC"))                   # 61: within a point of neutral
        self.assertIsNone(br.management_signal("NEWCO"))                 # not scored
        self.assertIsNone(br.management_signal("ZZZZ"))

    def test_stale_shadow_off_record_only(self):
        old = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%dT00:00:00Z")
        self.load(as_of=old)
        self.assertIsNone(br.management_signal("NVDA"))
        card = br.management_card("NVDA")
        self.assertEqual((card["score"], card["label"], card["stale"]), (54, "watch", True))
        self.load(mode="shadow")
        self.assertIsNone(br.management_signal("NVDA"))
        self.assertEqual(br.management_card("NVDA")["mode"], "shadow")
        self.load(mode="off")
        self.assertIsNone(br.management_signal("NVDA"))
        self.assertIsNone(br.management_card("NVDA"))

    def test_missing_or_broken_file(self):
        br.MANAGEMENT_MODE = "on"
        br._MGMT.clear()
        br._MGMT.update({"loaded": False, "by": {}, "asOf": None, "stale": True, "n": 0, "scored": 0})
        br.fetch_json = lambda url, timeout=45: None
        m = br.load_management()
        self.assertEqual(m["n"], 0)
        self.assertIsNone(br.management_signal("NVDA"))
        self.assertIsNone(br.management_card("NVDA"))


class Weight(Base):
    def test_registered_as_a_slow_company_signal(self):
        self.assertEqual(br.BASE_WEIGHTS["management"], 0.08)
        self.assertIn("management", br.COMPANY_SIGNALS)
        self.assertIn("management", br.LONG_TERM_SIGNALS)

    def test_never_dominant(self):
        comps = {"management": -1.0, "trend": 0.2, "momentum": 0.1, "fundamentals": 0.3, "credit": 0.1, "peerGrade": 0.1}
        alone = br.blend_score({"management": -1.0, "trend": 0.0}, {}, {})
        both = br.blend_score(comps, {}, {})
        self.assertGreater(both, alone)                                  # the other signals outweigh a -1 management
        ws = {k: br.BASE_WEIGHTS[k] * (5.0 if k == "management" else 1.0) for k in comps}   # even if learning x5 it
        capped = br._capped(ws, br.FACTOR_CAP)
        self.assertLessEqual(capped["management"] / sum(capped.values()), br.FACTOR_CAP + 1e-9)


if __name__ == "__main__":
    unittest.main()
