# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_quant_events.py
#  z217: the quant signal library in the bot (TRAPP2-ANALYTICS data/signals/active.json). A SUPPORTED event inside its
#  horizon is the quantEvent component (+ buy / - sell, x strength x the share of the horizon still ahead, clipped);
#  an unsupported one only goes on the journal; shadow / off modes; a stale file is not used; the base weight.
#  Run: python -m unittest discover -s tests
# ============================================================
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("RUNNER_DRY_RUN", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
import bot_runner as br  # noqa: E402


def ev(t, s="rsi2_washout", side="buy", d="2026-12-16", h=5, verdict="supported", tt=3.55, z=-0.6):
    return {"t": t, "s": s, "side": side, "d": d, "h": h, "verdict": verdict, "scope": "equity",
            "exp": {"h": h, "mean": 47.7, "t": tt, "hit": 53.7}, "v": {"close": 100.0, "z": z}}


class Base(unittest.TestCase):
    def setUp(self):
        self.saved = (dict(br._QEV), br.QUANT_EVENTS_MODE, br.fetch_json)

    def tearDown(self):
        br._QEV.clear()
        br._QEV.update(self.saved[0])
        br.QUANT_EVENTS_MODE = self.saved[1]
        br.fetch_json = self.saved[2]

    def load(self, events, session="2026-12-16", today="2026-12-17", mode="on"):
        br.QUANT_EVENTS_MODE = mode
        br._QEV.clear()
        br._QEV.update({"loaded": False, "by": {}, "session": None, "stale": None, "n": 0, "supported": 0})
        br.fetch_json = lambda url, timeout=45: {"session": session, "events": events}
        return br.load_quant_events(today)


class Component(Base):
    def test_supported_buy_fades_over_its_horizon(self):
        self.load([ev("AAPL")])
        self.assertAlmostEqual(br.quant_event_signal("AAPL", "2026-12-17"), round(0.8875 * 1.0, 3))   # t 3.55 / 4, day 1 of 5
        self.assertAlmostEqual(br.quant_event_signal("AAPL", "2026-12-21"), round(0.8875 * 3 / 5, 3))  # session 3 of 5 (Thu, Fri, Mon): 3 / 5 left
        self.assertIsNone(br.quant_event_signal("AAPL", "2026-12-28"))                                  # past day 5 (Christmas out)
        self.assertIsNone(br.quant_event_signal("AAPL", "2026-12-16"))                                  # the event's own session

    def test_sell_is_negative_several_add_and_clip(self):
        self.load([ev("JBL", s="sigma_spike", side="sell", tt=2.72), ev("JBL", s="rsi2_exhaustion", side="sell", tt=4.48),
                   ev("JBL", s="stretch_above", side="sell", h=10, tt=2.94)])
        self.assertEqual(br.quant_event_signal("JBL", "2026-12-17"), -1.0)
        self.assertIsNone(br.quant_event_signal("MSFT", "2026-12-17"))

    def test_unsupported_events_are_journal_only(self):
        self.load([ev("XOM", verdict="inconclusive"), ev("XOM", s="five_down", verdict="too few")])
        self.assertIsNone(br.quant_event_signal("XOM", "2026-12-17"))
        card = br.quant_events_card("XOM", "2026-12-17")
        self.assertEqual([c["signal"] for c in card], ["rsi2_washout", "five_down"])
        self.assertEqual(card[0]["sessionsIn"], 1)
        self.assertEqual(card[0]["verdict"], "inconclusive")
        self.assertIsNone(br.quant_events_card("XOM", "2026-12-28"))

    def test_shadow_and_off(self):
        self.load([ev("AAPL")], mode="shadow")
        self.assertIsNone(br.quant_event_signal("AAPL", "2026-12-17"))
        self.assertEqual(len(br.quant_events_card("AAPL", "2026-12-17")), 1)     # still on the journal
        self.load([ev("AAPL")], mode="off")
        self.assertEqual(br._QEV["by"], {})
        self.assertIsNone(br.quant_event_signal("AAPL", "2026-12-17"))

    def test_a_stale_file_is_not_used(self):
        q = self.load([ev("AAPL", d="2026-12-09")], session="2026-12-09", today="2026-12-17")
        self.assertIn("not used", q["stale"])
        self.assertEqual(q["by"], {})

    def test_unreadable_file(self):
        br.QUANT_EVENTS_MODE = "on"
        br._QEV.update({"loaded": False, "by": {}})
        br.fetch_json = lambda url, timeout=45: None
        self.assertEqual(br.load_quant_events("2026-12-17")["by"], {})

    def test_weight_and_blend(self):
        self.assertEqual(br.BASE_WEIGHTS["quantEvent"], 0.10)
        s = br.blend_score({"quantEvent": 1.0, "trend": 0.0}, {}, {})
        self.assertGreater(s, 0)


if __name__ == "__main__":
    unittest.main()
