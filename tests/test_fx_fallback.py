#!/usr/bin/env python3
# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_fx_fallback.py
#  z251 (build order #23): the official FX fallback - TRAPP2-1's rates.json and the ECB's fixing (TRAPP2-ANALYTICS
#  data/fx/official.json): per currency the newer dated rate wins; an FX:<CCY> priced from the fixing is held / marked but
#  not opened; FX history falls back to the ECB series when TRAPP2-1 has none. Offline.
# ============================================================
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
import bot_runner as br  # noqa: E402

LIVE = {"updatedAt": "2026-12-22T15:30:00Z", "rates": {"EUR": {"usdPer": 1.0451}, "JPY": {"usdPer": 0.00639}, "BRL": {"usdPer": 0.16}}}
OFF = {"latestDate": "2026-12-21", "rates": {
    "EUR": {"usdPer": 1.0449, "date": "2026-12-21", "fixedAt": "2026-12-21T13:15:00Z"},
    "KRW": {"usdPer": 0.000686, "date": "2026-12-21", "fixedAt": "2026-12-21T13:15:00Z"},
    "BRL": {"usdPer": 0, "date": "2026-12-21", "fixedAt": "2026-12-21T13:15:00Z"}}}


class FxFallback(unittest.TestCase):
    def test_newer_dated_rate_wins_per_currency(self):
        fx = br.merge_fx(LIVE, OFF)
        self.assertEqual(fx["USD"], 1.0)
        self.assertEqual(fx["EUR"], 1.0451)                      # TRAPP2-1 today 1530Z is newer than the 12-21 fixing
        self.assertEqual(br.FX_SRC["EUR"]["src"], "live")
        self.assertEqual(fx["KRW"], 0.000686)                    # TRAPP2-1 lacks it: the ECB's
        self.assertEqual(br.FX_SRC["KRW"], {"src": "official", "at": "2026-12-21T13:15:00Z"})
        self.assertEqual(fx["BRL"], 0.16)                        # a bad official rate never replaces a good live one
        # the local runner off since 12-19: its file is older than the fixing
        old = dict(LIVE, updatedAt="2026-12-19T21:00:00Z")
        fx = br.merge_fx(old, OFF)
        self.assertEqual((fx["EUR"], br.FX_SRC["EUR"]["src"]), (1.0449, "official"))
        self.assertEqual((fx["JPY"], br.FX_SRC["JPY"]["src"]), (0.00639, "live"))   # no official JPY in this fixture
        # neither file: USD only (as before)
        self.assertEqual(br.merge_fx(None, None), {"USD": 1.0})
        self.assertEqual(br.merge_fx(None, OFF)["EUR"], 1.0449)

    def test_z268_the_log_says_why(self):
        """Live check #875 (12-23): with the Chromebook up every pass logged 'FX: 3 currencies from the ECB's official fixing'
        - ISK, RON (ECB) and LKR (the Fed's H.10), which TRAPP2-1's rates.json doesn't carry. The line now says so."""
        off = {"rates": {"EUR": {"usdPer": 1.0449, "fixedAt": "2026-12-22T13:15:00Z", "src": "ECB euro reference rate (via USD per euro)"},
                         "ISK": {"usdPer": 0.00786, "fixedAt": "2026-12-22T13:15:00Z", "src": "ECB euro reference rate (via USD per euro)"},
                         "RON": {"usdPer": 0.1999, "fixedAt": "2026-12-22T13:15:00Z", "src": "ECB euro reference rate (via USD per euro)"},
                         "LKR": {"usdPer": 0.0030, "fixedAt": "2026-12-18T17:00:00Z", "src": "Federal Reserve H.10 noon rate (FRED DEXSLUS)"}}}
        live = {"updatedAt": "2026-12-23T12:32:14Z", "rates": {"EUR": {"usdPer": 1.0671}, "JPY": {"usdPer": 0.00618}}}
        br.merge_fx(live, off)
        lines = br.fx_log_lines(live, off, br.FX_SRC, live["updatedAt"])
        self.assertEqual(lines, ["FX: 3 currencies TRAPP2-1's rates.json doesn't carry, from the official fixings: ISK (ECB), LKR (Fed H.10), RON (ECB)"])
        old = dict(live, updatedAt="2026-12-19T21:00:00Z")            # the local runner off: EUR's fixing is newer
        br.merge_fx(old, off)
        lines = br.fx_log_lines(old, off, br.FX_SRC, old["updatedAt"])
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[1], "FX: 1 currency from the official fixings because TRAPP2-1's rates.json (updated 2026-12-19T21:00:00Z) "
                                   "is older - is TRAPP2-1 publishing? EUR (ECB)")
        br.merge_fx(None, off)
        self.assertEqual(br.fx_log_lines(None, off, br.FX_SRC, None),
                         ["FX: 4 currencies from the official fixings - TRAPP2-1's rates.json not read: EUR (ECB), ISK (ECB), LKR (Fed H.10), RON (ECB)"])
        br.merge_fx(dict(live, rates={"EUR": {"usdPer": 1.0671}, "ISK": {"usdPer": 0.0079}, "RON": {"usdPer": 0.2}, "LKR": {"usdPer": 0.003}}), off)
        self.assertEqual(br.fx_log_lines(live, off, br.FX_SRC, live["updatedAt"]), [], "nothing from the fixings - no line")

    def test_fx_on_a_fixing_is_priced_not_opened(self):
        old = dict(LIVE, updatedAt="2026-12-19T21:00:00Z")
        fx = br.merge_fx(old, OFF)
        rows = {}
        br.add_fx_instruments(rows, fx)
        self.assertTrue(rows["FX:JPY"]["scan"])                      # a live rate: tradable as before
        self.assertEqual(rows["FX:JPY"]["repo"], "TRAPP2-1")
        self.assertFalse(rows["FX:EUR"]["scan"])                     # the fixing: held positions are marked, nothing new
        self.assertEqual(rows["FX:EUR"]["asOf"], "2026-12-21T13:15:00Z")
        self.assertEqual(rows["FX:EUR"]["fxSource"], "ECB reference rate")
        self.assertFalse(rows["FX:KRW"]["scan"])

    def test_history_falls_back_to_the_ecb_series(self):
        calls = []
        ecb = {"ticker": "USDKRW=X", "src": "ECB", "history": [[f"2026-{m:02d}-{d:02d}", 1450.0 + d] for m in (10, 11) for d in range(1, 29)]}

        def fake(url, timeout=30):
            calls.append(url)
            return ecb if url.endswith("/TRAPP2-ANALYTICS/main/data/fx/history/USDKRW=X.json") else None
        save = br.fetch_json
        br.fetch_json = fake
        try:
            br._HIST.clear()
            got = br._load_history_dated("FX:KRW", "TRAPP2-1")
        finally:
            br.fetch_json = save
        self.assertEqual(len(got), 56)
        self.assertAlmostEqual(got[0][1], 1 / 1451.0)                # USD per KRW (the pair inverted)
        self.assertEqual(got[0][0], "2026-10-01")
        self.assertEqual(br.FX_HISTORY["FX:KRW"], ("ECB USDKRW=X", True))
        self.assertTrue(any("/TRAPP2-1/" in u for u in calls))      # TRAPP2-1 asked first
        self.assertTrue(calls.index(next(u for u in calls if "TRAPP2-ANALYTICS" in u)) > 0)


if __name__ == "__main__":
    unittest.main()
