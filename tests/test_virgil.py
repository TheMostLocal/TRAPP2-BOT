# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_virgil.py
#  z360 - VIRGIL's rules, one by one (config/floor/mandates.json, approved 12-30): how long he is, when he shorts the market
#  and with what, when he covers, what a 3 % day does, which funds he holds. Prices here are made up.
#  On real prices (S&P 500 closes, 05-1990 to 12-2026, this code; STATUS z360): 14 shorts, 5 won - the count of the test the
#  rules were approved on.
#  Run: python -m unittest discover -s tests
# ============================================================
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "pipeline"), str(ROOT / "tests")]
import floor_book as fb  # noqa: E402
import floor_pass as fp  # noqa: E402
import floor_traders as ft  # noqa: E402
import trader_virgil as tv  # noqa: E402
from test_floor_traders import market  # noqa: E402

R = ft.load_mandates()[0]["VIRGIL"]
DAYS = fp.sessions("2026-12-29", 320)


def path(*moves, base=100.0, n=320):
    """n flat closes of `base`, the last ones replaced by `moves` -> [(date, close)] through 12-29."""
    c = [base] * (n - len(moves)) + list(moves)
    return list(zip(DAYS[-n:], c))


def step(closes, weak=False, long_now=0.9, **state):
    return tv.decide(state, closes, weak, long_now, R)


class TheRule(unittest.TestCase):
    def test_long_with_the_trend_and_small_under_it(self):
        for last, want in ((101, 0.9), (99, 0.3)):
            st, p = step(path(last))
            self.assertEqual((p["mode"], p["long"], p["short"], st["decided"]), ("long", want, 0.0, "2026-12-29"))

    def test_the_short_needs_both_and_the_price(self):
        for last, weak, mode in ((99, True, "short"), (99, False, "long"), (99, None, "long"), (101, True, "long")):
            st, p = step(path(last), weak)
            self.assertEqual((p["mode"], p["short"]), (mode, 0.3 if mode == "short" else 0.0), (last, weak))
            self.assertEqual(st["shortFrom"], "2026-12-29" if mode == "short" else None)
        self.assertEqual(step(path(99), True)[1]["long"], 0.0)                                       # he sells every long

    def test_ways_out_of_the_short(self):
        S = {"mode": "short", "shortFrom": DAYS[-5], "decided": DAYS[-2]}
        go = lambda c, weak=True, **k: step(c, weak, 0.0, **dict(S, **k))[1]
        self.assertEqual(go(path(95, 90, 88, 89, 91))["mode"], "short")                              # 3.4 % off its low of 88
        p = go(path(95, 90, 88, 89, 94.2))                                                           # 7.05 % off it
        self.assertEqual((p["mode"], p["long"]), ("cash", 0.0))
        self.assertIn("off its low of $88.00", " ".join(p["why"]))
        self.assertEqual(go(path(95, 90, 88, 89, 101))["mode"], "long")                              # back above the average: long again
        self.assertEqual((go(path(95, 90, 88, 89, 91), False)["mode"], go(path(95, 90, 88, 89, 91), False)["long"]), ("long", 0.3))   # a signal cleared
        self.assertEqual(go(path(95, 90, 88, 89, 91), None)["mode"], "short")                        # no reading proves nothing
        self.assertEqual(go(path(95, 90, 88, 89, 91), shortFrom=DAYS[-70])["mode"], "cash")          # three months

    def test_after_a_cover_he_waits_in_cash_for_the_signal_to_reset(self):
        for last, weak, mode in ((95, True, "cash"), (95, None, "cash"), (95, False, "long"), (101, True, "long")):
            self.assertEqual(step(path(last), weak, 0.0, mode="cash", decided=DAYS[-2])[1]["mode"], mode, (last, weak))

    def test_a_three_percent_day_halves_him_for_ten_sessions(self):
        st, p = step(path(110, 106.6), decided=DAYS[-2])                                             # -3.1 %, still above the average
        self.assertEqual((p["long"], st["fall"]), (0.45, {"date": "2026-12-29", "cap": 0.45}))
        self.assertEqual(step(path(110, 106.8), decided=DAYS[-2])[1]["long"], 0.9)                   # -2.9 %: nothing
        calm = [106.6] * 9
        self.assertEqual(step(path(110, 106.6, *calm), long_now=0.45, decided=DAYS[-2], fall={"date": DAYS[-10], "cap": 0.45})[1]["long"], 0.45)
        st, p = step(path(110, 106.6, *calm, 106.6), long_now=0.45, decided=DAYS[-2], fall={"date": DAYS[-11], "cap": 0.45})
        self.assertEqual((p["long"], st["fall"]), (0.9, None))                                       # the tenth session: rebuilt
        st, p = step(path(110, 106.6, 107, 103), long_now=0.45, decided=DAYS[-2], fall={"date": DAYS[-3], "cap": 0.45})
        self.assertEqual((p["long"], st["fall"]["date"]), (0.225, "2026-12-29"))                     # another one: halved again, the wait starts over
        self.assertEqual(step(path(110, 106.6), long_now=0.45, decided=DAYS[-2], fall={"date": "2026-12-29", "cap": 0.45})[1]["long"], 0.45)   # acted on that evening already
        self.assertEqual(step(path(110, 106.6, 107), decided=DAYS[-3])[1]["long"], 0.45)             # a day the runner was out is looked at too
        self.assertEqual(step(path(97, 94), long_now=0.9, decided=DAYS[-2])[1]["long"], 0.3)         # under the average 30 % is less than half of 90 %

    def test_which_funds(self):
        hist = {"AAA": path(120, 121), "BBB": path(130, 131), "CCC": path(99, 99), "OLD": path(120, 121)[:-1], "NEW": path(120, 121)[-100:]}
        ranked, read = tv.rank_funds(hist.get, path(110, 110), list(hist) + ["NONE"], R)
        self.assertEqual([t for t, _ in ranked], ["BBB", "AAA"])                                     # above its own average and ahead of the S&P 500
        self.assertFalse(read["CCC"]["qualifies"])
        self.assertIn("no daily history", read["OLD"]["why"] + read["NEW"]["why"] + read["NONE"]["why"])
        ranked = [(t, 0.1) for t in ("XLK", "XLE", "INDA", "MCHI", "FXI", "EWZ")]
        self.assertEqual(tv.pick_funds(ranked, set(), 0.1125, R), ["XLK", "XLE", "INDA", "MCHI"])
        self.assertEqual(tv.pick_funds(ranked[2:], set(), 0.1125, R), ["INDA", "MCHI"])              # one fund a country, countries 25 % at most
        self.assertEqual(tv.pick_funds(ranked[2:], set(), 0.0375, R), ["INDA", "MCHI", "EWZ"])       # small slices: still one fund a country
        self.assertEqual(tv.pick_funds(ranked, {"EWZ", "XLE"}, 0.0375, R), ["XLE", "EWZ", "XLK", "INDA"])   # the ones he holds stay while they qualify
        w = tv.weights(0.9, ["XLK", "XLE"], R)
        self.assertEqual({k: round(v, 4) for k, v in w.items()}, {"XLK": 0.1125, "XLE": 0.1125, "SPY": 0.675})
        self.assertGreaterEqual(tv.weights(0.9, ["A", "B", "C", "D"], R)["SPY"], 0.45 - 1e-9)        # half or more in the S&P 500
        self.assertEqual(tv.weights(0.0, [], R), {})


def reading(m, weak=False, at=None, **kw):
    doc = {"generatedAt": at or m.now_iso, "together": dict({"banksWeak": weak, "fedWeak": weak, "both": weak}, **kw)}
    m.fetch_json = lambda url, timeout=30: doc if url.endswith("credit_context.json") else None
    return m


def scene(closes, prices=None, weak=False, day="2026-12-30", hh=17, mm=5, funds=None, **kw):
    """A market where the S&P 500 fund has these closes and quotes at the last one, unless `prices` says otherwise."""
    px = {"SPY": closes[-1][1], **{t: h[-1][1] for t, h in (funds or {}).items()}, **(prices or {})}
    m = market({k: v for k, v in px.items() if v is not None}, day=day, hh=hh, mm=mm)
    h = {"SPY": closes, **(funds or {})}
    m.history = lambda t, repo: h.get(t)
    m.__dict__.update(kw)
    return reading(m, weak)


def go(m, doc=None, on=True):
    b = fb.Book("VIRGIL", m, doc, 100000.0, {k: R.get(k) for k in ft.LIMITS if R.get(k) is not None})
    tv.run(b, m, R, on=on)
    return b


def held(b):
    out = {}
    for t in b.open():                                       # a fund can be held in more than one lot
        out[t["ticker"]] = out.get(t["ticker"], 0) + b.worth(t) / b.value
    return {k: round(v, 3) for k, v in out.items()}


CHAIN = {"asOf": "2026-12-30T17:00:00Z", "spot": 90.0, "expiries": [
    {"expiry": e, "iv": 0.25, "calls": [], "puts": [{"strike": k, "bid": round(max(k - 90, 0) + x - 0.1, 2), "ask": round(max(k - 90, 0) + x + 0.1, 2), "mid": round(max(k - 90, 0) + x, 2),
                                                     "iv": 0.25, "openInterest": 5000, "volume": 900, "delta": g} for k, x, g in (
                                           (70, 0.7, -0.05), (75, 1.2, -0.1), (80, 2.0, -0.2), (85, 3.1, -0.33), (90, 4.8, -0.48), (95, 3.0, -0.63), (100, 1.9, -0.75))]}
    for e in ("2027-01-29", "2027-04-16", "2027-06-18")]}


class APass(unittest.TestCase):
    def test_a_new_book_goes_to_its_size_and_the_next_pass_leaves_it(self):
        f = {"XLV": path(*[100 + i * 0.5 for i in range(60)]), "XLE": path(*[100 - i * 0.1 for i in range(60)])}
        m = scene(path(*[100 + i * 0.1 for i in range(60)]), funds=f)
        b = go(m)
        self.assertEqual(held(b), {"SPY": 0.787, "XLV": 0.112})
        b = go(scene(path(*[100 + i * 0.1 for i in range(60)]), funds=f, mm=35), b.doc)
        self.assertEqual((len(b.trades), b.opened, b.trimmed), (2, [], []))

    def test_banks_and_the_fed_weak_under_the_average_sell_every_long_and_short(self):
        b = go(scene(path(101), weak=False))
        self.assertEqual(held(b), {"SPY": 0.9})
        c = path(101)[:-1] + [("2026-12-29", 101.0), ("2026-12-30", 99.6)]
        b = go(scene(c, {"SH": 40.0}, weak=True, day="2026-12-31"), b.doc)
        self.assertEqual({t["ticker"]: t["status"] for t in b.trades}, {"SPY": "closed", "SH": "open"})
        self.assertAlmostEqual(held(b)["SH"], 0.3, places=2)

    def test_without_the_inverse_fund_a_put_spread_that_costs_three_percent_at_most(self):
        b = go(scene(path(90.0), weak=True, chain=lambda t: CHAIN))
        t = b.open()[0]
        self.assertEqual((t["ticker"], t["instrument"], t["optionStructure"], t["optionExpiry"]), ("SPY", "option", "bear_put_debit", "2027-04-16"))   # past the 3 months he may hold it
        self.assertLessEqual(t["maxLoss"], 3000.0)
        self.assertGreater(t["maxLoss"], 1500.0)
        self.assertEqual(len(b.open()), 1)

    def test_a_spread_about_to_expire_is_replaced_while_the_short_stands(self):
        b = go(scene(path(99.5), {"SPY": 90.0}, weak=True, chain=lambda t: CHAIN))
        b.trades[0]["optionExpiry"] = "2027-01-05"                                                   # six days left
        late = dict(CHAIN, asOf="2026-12-31T17:00:00Z", expiries=CHAIN["expiries"] + [dict(CHAIN["expiries"][1], expiry="2027-01-05")])
        b = go(scene(path(99.5) + [("2026-12-30", 90.0)], {"SPY": 90.0}, weak=True, day="2026-12-31", chain=lambda t: late), b.doc)
        self.assertEqual([(t["status"], t["exitReason"], t["optionExpiry"]) for t in b.trades], [("closed", "expiry", "2027-01-05"), ("open", "open", "2027-04-16")])

    def test_switched_off_with_a_short_on_he_still_covers_and_buys_nothing(self):
        b = go(scene(path(99.5), {"SH": 40.0}, weak=True))
        b = go(scene(path(99.5) + [("2026-12-30", 100.7)], {"SH": 39.5}, weak=True, day="2026-12-31"), b.doc, on=False)
        self.assertEqual([(t["ticker"], t["status"], t["exitReason"]) for t in b.trades], [("SH", "closed", "cover")])

    def test_switched_off_when_the_signal_comes_on_he_sells_and_does_not_short(self):
        b = go(scene(path(101)))
        c = path(101) + [("2026-12-30", 99.6)]
        b = go(scene(c, {"SH": 40.0}, weak=True, day="2026-12-31"), b.doc, on=False)
        self.assertEqual([(t["ticker"], t["status"]) for t in b.trades], [("SPY", "closed")])

    def test_with_neither_he_stays_in_cash_says_so_and_tries_again(self):
        b = go(scene(path(90.0), weak=True))
        self.assertEqual((b.open(), b.state["todo"], b.state["mode"]), ([], True, "short"))
        self.assertIn("the short is not on yet", " ".join(s for _, _, s in b.said))
        b = go(scene(path(90.0), {"SH": 40.0}, weak=True, mm=35), b.doc)                             # half an hour later there is a quote
        self.assertEqual(([t["ticker"] for t in b.open()], b.state["todo"]), (["SH"], False))

    def test_a_cover_and_back_to_long(self):
        b = go(scene(path(99.5), {"SH": 40.0}, weak=True))
        nxt = path(99.5) + [("2026-12-30", 100.7)]
        b = go(scene(nxt, {"SH": 39.5}, weak=True, day="2026-12-31"), b.doc)
        self.assertEqual({t["ticker"]: (t["status"], t["exitReason"]) for t in b.trades}, {"SH": ("closed", "cover"), "SPY": ("open", "open")})
        self.assertAlmostEqual(held(b)["SPY"], 0.9, places=2)

    def test_a_reading_that_is_missing_half_known_or_old_opens_nothing(self):
        old = reading(scene(path(90.0), {"SH": 40.0}), True, at="2026-12-24T12:00:00Z")
        none = scene(path(90.0), {"SH": 40.0})
        none.fetch_json = lambda url, timeout=30: None
        half = reading(scene(path(90.0), {"SH": 40.0}), True, both=None, fedWeak=None)               # the banks weak, the Fed unknown
        for m in (old, none, half):
            self.assertEqual(held(go(m)), {"SPY": 0.3})
        self.assertIsNotNone(tv.banks_and_fed(reading(scene(path(90.0)), True, at="2026-12-26T12:00:00Z"), R)["weak"])

    def test_a_three_percent_day_is_acted_on_before_the_close_and_not_before(self):
        b = go(scene(path(101.0)))
        b = go(scene(path(101.0), {"SPY": 97.5}, hh=19, mm=35), b.doc)                               # 14:35 in New York: -3.5 %, he waits
        self.assertEqual(held(b), {"SPY": 0.897})
        b = go(scene(path(101.0), {"SPY": 97.5}, hh=20, mm=35, entries_open=False), b.doc)           # 15:35, the last pass
        self.assertAlmostEqual(held(b)["SPY"], 0.448, places=2)
        self.assertEqual(b.state["fall"]["date"], "2026-12-30")
        n = len(b.trades[0]["trims"])
        nxt = path(101.0) + [("2026-12-30", 97.6)]
        b = go(scene(nxt, day="2026-12-31"), b.doc)                                                  # the same fall is not counted again
        self.assertEqual((len(b.trades[0]["trims"]) - n, b.state["fall"]["date"]), (1, "2026-12-30"))    # under its average now: 30 %, less than the half
        self.assertAlmostEqual(held(b)["SPY"], 0.3, places=2)

    def test_a_fund_that_stops_qualifying_is_sold_and_a_small_drift_is_left(self):
        f = {"XLV": path(*[100 + i * 0.12 for i in range(60)])}
        spy = path(*[100 + i * 0.1 for i in range(60)])
        b = go(scene(spy, funds=f))
        self.assertEqual({k: round(v, 2) for k, v in held(b).items()}, {"SPY": 0.79, "XLV": 0.11})
        same = {"XLV": f["XLV"] + [("2026-12-30", 108.0)]}
        b = go(scene(spy + [("2026-12-30", 106.1)], funds=same, day="2026-12-31"), b.doc)            # still ahead, sizes a hair off: left alone
        self.assertEqual((b.opened, b.closed, b.trimmed), ([], [], []))
        later = {"XLV": same["XLV"] + [("2026-12-31", 105.5)]}                                       # behind the S&P 500 over 6 months
        b = go(scene(spy + [("2026-12-30", 106.1), ("2026-12-31", 106.0)], funds=later, day="2027-01-04"), b.doc)
        self.assertEqual(next(t for t in b.trades if t["ticker"] == "XLV")["exitReason"], "fund-out")
        self.assertAlmostEqual(held(b)["SPY"], 0.9, places=2)

    def test_only_funds_from_his_list_and_never_more_than_he_has(self):
        f = {t: path(*[100 + i * 0.5 for i in range(60)]) for t in ("AAPL", "XLV", "XLE", "XLP", "XLU", "XLK", "INDA", "SH")}
        b = go(scene(path(*[100 + i * 0.1 for i in range(60)]), funds=f))
        ours = {R["coreFund"], R["inverseFund"], *R["marketFunds"], *R["sectorFunds"], *R["countryFunds"]}
        self.assertLessEqual(set(held(b)), ours)
        self.assertEqual(len(held(b)), 5)
        self.assertNotIn("SH", held(b))
        self.assertGreaterEqual(b.cash, 9999.0)
        self.assertAlmostEqual(held(b)["SPY"], 0.45, places=3)

    def test_a_history_a_day_behind_uses_the_quotes_own_last_close(self):
        c = path(101.0, 102.0)
        m = scene(c[:-1])
        m.universe["SPY"]["closeYest"] = 102.0
        self.assertEqual(tv.finished(m, "SPY")[-1], ("2026-12-29", 102.0))
        b = go(scene(c[:-2]))                                                                        # two behind: no decision, no trade
        self.assertEqual((b.trades, b.doc.get("plan")), ([], None))
        self.assertIn("no decision this pass", " ".join(s for _, _, s in b.said))

    def test_a_pause_far_below_his_high_lets_him_cut_and_not_add(self):
        b = go(scene(path(101.0)))
        b.doc["equityCurve"] = [{"date": "2026-06-01", "value": 130000.0}, {"date": "2026-12-29", "value": 100000.0}]
        up = path(99.0) + [("2026-12-30", 99.0)]
        b = go(scene(up, day="2026-12-31"), b.doc)                                                   # under the average: down to 30 % is allowed
        self.assertAlmostEqual(held(b)["SPY"], 0.3, places=1)
        back = up + [("2026-12-31", 103.0)]
        b = go(scene(back, day="2027-01-04"), b.doc)                                                 # above it again: he may not go back to 90 %
        self.assertLess(held(b)["SPY"], 0.35)
        self.assertIn("it adds nothing", " ".join(s for _, _, s in b.said))
        self.assertEqual(b.doc["reviews"][0]["kind"], "drawdown")


if __name__ == "__main__":
    unittest.main()
