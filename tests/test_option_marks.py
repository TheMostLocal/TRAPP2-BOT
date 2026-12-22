# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_option_marks.py
#  z229: an option is marked from the chain only when the quote can be real. EOG on 12-02: the 145 / 155 bull call
#  spread (debit 5.60, expiry 2027-01-15) was marked 0.60 and closed at -0.15/sh as a "spread-stop" with the stock at
#  155 - worth about 6 - a -103 % "loss" no market gave (-$2,310, December's largest). Now: a chain whose own spot is
#  5 %+ away is another day's; a mid below intrinsic is stale or mismatched; a vertical outside 0..width means its two
#  quotes don't belong together - the model prices those, and a debit spread is never closed below 0.
#  Run: python -m unittest discover -s tests
# ============================================================
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
import trade_book as tb  # noqa: E402

TODAY = "2026-12-02"
EOG = {"instrument": "option", "optionStructure": "bull_call_debit", "optionType": "call", "optionStrike": 145.0,
       "optionExpiry": "2027-01-15", "optionContracts": 4, "optionNet": 5.6, "optionPremium": 5.6, "optionCredit": False,
       "optionIV": 0.3491, "optionWidth": 10.0, "maxLossPerShare": 5.6, "maxGainPerShare": 4.4,
       "optionLegs": [{"type": "call", "strike": 145.0, "side": "long", "price": 10.7, "mid": 10.1, "iv": 0.3765},
                      {"type": "call", "strike": 155.0, "side": "short", "price": 5.1, "mid": 5.45, "iv": 0.3491}]}


def chain(spot, quotes, expiry="2027-01-15"):
    return {"spot": spot, "asOf": "2026-12-02T15:00:00Z",
            "expiries": [{"expiry": expiry, "calls": [{"strike": k, "mid": m, "bid": b, "ask": round(2 * m - b, 4)} for k, (m, b) in quotes.items()], "puts": []}]}


class Marks(unittest.TestCase):
    def test_eog_replay_no_phantom_stop(self):
        bad = chain(155.0, {145.0: (0.85, 0.80), 155.0: (0.25, 0.20)})          # 145 call below its 10.0 intrinsic
        v, x, src = tb.spread_value(EOG, bad, 155.47, TODAY)
        self.assertTrue(src.startswith("model"), src)
        self.assertTrue(5.0 < v <= 10.0 and 0.0 <= x <= v, (v, x))           # deep in the money, 44 days left
        reason = tb.spread_exit(EOG, v, 44, "medium")
        self.assertNotEqual(reason, "spread-stop (half the debit lost)")                # the stop no market gave
        self.assertTrue(reason is None or reason.startswith("spread-target"), reason)

    def test_inconsistent_pair_priced_by_the_model(self):
        # each leg above its intrinsic, but the short leg worth more than the long one: no vertical is worth < 0
        odd = chain(155.0, {145.0: (11.0, 10.8), 155.0: (11.6, 11.4)})
        v, x, src = tb.spread_value(EOG, odd, 155.47, TODAY)
        self.assertEqual(src, "model (quotes inconsistent)")
        self.assertTrue(0.0 <= v <= 10.0 and x >= 0.0)

    def test_another_days_chain_is_not_a_mark(self):
        stale = chain(120.0, {145.0: (1.2, 1.1), 155.0: (0.3, 0.2)})            # the chain's own spot 120, the stock 155
        m, b, src = tb.option_mark({**EOG, "optionStrike": 145.0}, stale, 155.47, TODAY)
        self.assertTrue(src.startswith("model"), src)
        self.assertGreater(m, 10.0)

    def test_a_good_chain_is_used_as_before(self):
        good = chain(154.0, {145.0: (13.0, 12.8), 155.0: (6.5, 6.3)})
        v, x, src = tb.spread_value(EOG, good, 155.47, TODAY)
        self.assertTrue(src.startswith("chain"), src)
        self.assertAlmostEqual(v, 6.5, places=4)
        self.assertAlmostEqual(x, 12.8 - (6.5 + (6.5 - 6.3)), places=4)
        m, b, src = tb.option_mark({**EOG}, good, 155.47, TODAY)
        self.assertEqual((m, b), (13.0, 12.8))

    def test_debit_spread_never_closes_below_zero(self):
        thin = chain(140.0, {145.0: (0.30, 0.05), 155.0: (0.12, 0.02)})        # far out of the money, wide (two-sided) markets
        v, x, src = tb.spread_value(EOG, thin, 140.0, TODAY)
        self.assertTrue(src.startswith("chain"), src)
        self.assertGreaterEqual(x, 0.0)
        # z250: a leg with no bid isn't a market - that leg (and so the pair) is priced by the model, still never below 0
        nobid = chain(140.0, {145.0: (0.30, 0.05), 155.0: (0.12, 0.0)})
        v, x, src = tb.spread_value(EOG, nobid, 140.0, TODAY)
        self.assertFalse(src.startswith("chain"), src)
        self.assertGreaterEqual(x, 0.0)

    def test_z250_one_sided_quote_is_not_a_mark(self):
        """A 11-09 0950 ET: no bid, an ask near 11.20 - the old 'mid' 5.60 set off a -61 % stop and was booked as the exit."""
        a = {"optionType": "call", "optionStrike": 180.0, "optionExpiry": "2027-01-15", "optionIV": 0.4074, "optionPremium": 14.4}
        one = {"asOf": "2026-11-09T14:50:00Z", "spot": 176.13,
               "expiries": [{"expiry": "2027-01-15", "calls": [{"strike": 180.0, "bid": 0.0, "ask": 11.2, "mid": 5.6}], "puts": []}]}
        m, b, src = tb.option_mark(a, one, 176.13, "2026-11-09")
        self.assertTrue(src.startswith("model"), src)
        self.assertGreater(m, 10.0)                                             # the model, not half the ask
        self.assertEqual(tb.two_sided({"bid": 0, "ask": 11.2}), (None, None))
        self.assertEqual(tb.two_sided({"bid": 2.7, "ask": 2.6}), (None, None))   # crossed
        self.assertEqual(tb.two_sided({"bid": 10.9, "ask": 11.3}), (10.9, 11.3))
        both = {**one, "expiries": [{"expiry": "2027-01-15", "calls": [{"strike": 180.0, "bid": 10.9, "ask": 11.3, "mid": None}], "puts": []}]}
        m, b, src = tb.option_mark(a, both, 176.13, "2026-11-09")
        self.assertEqual((m, b, src[:5]), (11.1, 10.9, "chain"))               # the mid from the two sides, sold at the bid

    def test_credit_spread_bounds(self):
        bear = {**EOG, "optionStructure": "bear_call_credit", "optionCredit": True, "optionNet": -3.0,
                "optionLegs": [{"type": "call", "strike": 145.0, "side": "short", "iv": 0.35}, {"type": "call", "strike": 155.0, "side": "long", "iv": 0.35}]}
        good = chain(150.0, {145.0: (8.0, 7.8), 155.0: (3.5, 3.3)})
        v, x, src = tb.spread_value(bear, good, 150.0, TODAY)
        self.assertTrue(src.startswith("chain") and -10.0 <= v <= 0.0, (v, src))
        odd = chain(150.0, {145.0: (8.0, 7.8), 155.0: (19.0, 18.8)})            # the long wing above the short: worth > 0
        v, x, src = tb.spread_value(bear, odd, 150.0, TODAY)
        self.assertEqual(src, "model (quotes inconsistent)")


if __name__ == "__main__":
    unittest.main()
