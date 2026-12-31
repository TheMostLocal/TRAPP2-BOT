# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_floor_meeting.py
#  z413 - the floor's meeting: what each trader says about a position by his own rules, long and short; who is asked at all; the
#  stress test; once a session, a late position, a clock that runs out; first views kept and judged; and the runner's whole pass,
#  where VAL's journal is the same bytes with the meeting and without it. Companies and people here are invented.
#  Run: python -m unittest discover -s tests
# ============================================================
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "pipeline"), str(ROOT / "tests")]
import floor_meeting as fm  # noqa: E402
import floor_pass as fp  # noqa: E402
import floor_scene as fs  # noqa: E402
import test_floor_traders as tft  # noqa: E402

RULES = fs.RULES
SEC, FIN = "data/sec/%s.json", "data/fin/%s.json"
FUND, STATS, OPT = "data/derived/fundamentals.json", "data/derived/market.json", "data/options/summary.json"


def pos(tk, up=True, px=100.0, **kw):
    return dict({"id": f"{tk}-1", "ticker": tk, "status": "open", "instrument": "shares", "direction": "long" if up else "short", "entryPrice": px, "shares": 10.0, "notional": 10 * px,
                 "entryDate": "2026-12-01", "sector": "Industrials", "pnl": 0.0, "lastReview": {"decision": "hold", "reason": "thesis intact"}, "scoreNow": 0.3}, **kw)


def journal(*trades):
    return {"startingBankroll": 100000.0, "bankroll": 100000.0, "trades": list(trades), "transactions": [], "equityCurve": [{"date": "2026-12-29", "value": 100000.0}]}


def world(rows, files=None, trades=(), **kw):
    kw.setdefault("val", lambda: journal(*trades))
    return fs.scene(list(rows) + [fs.etf("SPY", 700.0)], files, **kw)


def say(who, m, tk="AAA", up=True, t=None):
    """What one trader says about a position in tk."""
    m.meeting_funds, m.meeting_patterns = getattr(m, "meeting_funds", {"read": {}, "of": lambda u: (None, None), "through": None, "spy": None}), getattr(m, "meeting_patterns", (None, ""))
    v = fm.ASK[who](m, fm.files_of(m), RULES[who], dict(pos(tk, up), **(t or {})), m.universe[tk], up)
    return (v["stance"], v["text"]) if v else None


class Voices(unittest.TestCase):
    """Each by the rules he trades by; a short turns for and against around."""

    def both(self, who, m, good, words, tk="AAA", t=None):
        """good: the reading favours a higher price."""
        a, b = say(who, m, tk, True, t), say(who, m, tk, False, t)
        self.assertEqual((a[0], b[0]), (fm.FOR, fm.AGAINST) if good else (fm.AGAINST, fm.FOR), (who, a, b))
        self.assertIn(words, a[1])

    def test_vance_on_news(self):
        beat = {"q": {"d": "2026-12-18", "e": 1.0, "a": 1.3}, "next": {"date": "2027-03-10"}}
        up = {"AAA": fs.path((9, 90.0), (1, 99.0))}
        m = world([fs.row("AAA", 101.0)], hist=up, earnings=lambda t: beat)
        self.both("VANCE", m, True, "Earned $1.30 a share against $1.00 expected (+30 %)")
        miss = {"q": {"d": "2026-12-18", "e": 1.0, "a": 0.7}, "next": {"date": "2027-03-10"}}
        self.both("VANCE", world([fs.row("AAA", 80.0)], hist={"AAA": fs.path((9, 90.0), (1, 81.0))}, earnings=lambda t: miss), False, "against $1.00 expected (-30 %)")
        ins = {SEC % "AAA": {"insiderTx": [{"date": "2026-12-10", "code": "P", "shares": 1000, "price": 60, "owner": "Doe Pat", "role": "CEO"}]}}
        m = world([fs.row("AAA", 80.0)], ins, hist={"AAA": fs.path((9, 90.0), (1, 81.0))}, earnings=lambda t: miss, filings=lambda t: {"insider": {"buyers": 1, "ceoCfoBuy": True}})
        self.assertEqual(say("VANCE", m)[0], fm.CAREFUL)                                                 # a miss, and the CEO buys: both ways
        soon = {"next": {"date": "2027-01-04"}}
        self.assertEqual(say("VANCE", world([fs.row("AAA", 80.0)], earnings=lambda t: soon)), (fm.CAREFUL, "It reports on Jan 4, 2027, 2 sessions away. He holds nothing through a report."))
        self.assertEqual(say("VANCE", world([fs.row("AAA", 80.0)]))[0], fm.NONE)

    def test_vito_on_the_run(self):
        self.both("VITO", world([fs.row("AAA", 100.0)], hist={"AAA": fs.path((23, 85.0), (1, 100.0))}), True, "a move he would join")
        self.both("VITO", world([fs.row("AAA", 60.0)], hist={"AAA": fs.path((23, 80.0), (1, 60.0))}), False, "a move he would bet against")
        self.assertEqual(say("VITO", world([fs.row("AAA", 100.0)], hist={"AAA": fs.path((23, 99.0), (1, 100.0))}))[0], fm.NONE)

    def test_vio_on_the_price(self):
        mult = lambda pe, ev: dict(multiples=lambda u: {"pe": pe, "evEbitda": ev}, sector_mid=lambda s: {"pe": 20.0, "evEbitda": 10.0})
        fund = lambda fcf: {FUND: {"tickers": {"AAA": {"end": "2026-09-30", "t": {"fcf": fcf, "ni": 1e8, "oi": 3e8}, "use": {"ni": "filed"}, "q": []}}}}
        buyback = {FIN % "AAA": {"incomeQuarterly": [{"date": "2026-09-30", "weightedAverageShsOut": 95e6}, {"date": "2025-09-30", "weightedAverageShsOut": 100e6}]}}
        m = world([fs.row("AAA", 100.0)], {**fund(5e8), **buyback}, management=lambda t: [70], **mult(12.0, 6.0))
        self.both("VIO", m, True, "What can release the value: 5.0 % fewer shares")
        self.assertIn("nothing on file would release the value", say("VIO", world([fs.row("AAA", 100.0)], fund(5e8), management=lambda t: [70], **mult(12.0, 6.0)))[1])
        self.assertIn("management score is 52, she asks 60", say("VIO", world([fs.row("AAA", 100.0)], {**fund(5e8), **buyback}, management=lambda t: [52], **mult(12.0, 6.0)))[1])
        self.both("VIO", world([fs.row("AAA", 100.0)], fund(5e7), management=lambda t: [70], **mult(40.0, 25.0)), False, "Dear: price to earnings 40.0 against 20.0")
        self.assertEqual(say("VIO", world([fs.row("AAA", 100.0)], fund(5e8), management=lambda t: [70], **mult(40.0, 25.0)))[0], fm.NONE)      # dear by the multiples, but it earns the cash
        self.both("VIO", world([fs.row("AAA", 100.0)], fund(5e7), management=lambda t: [40], **mult(18.0, 9.0)), False, "under 45 she sells")
        self.assertEqual(say("VIO", world([fs.row("AAA", 100.0)]))[0], fm.NONE)

    def test_von_on_the_filings(self):
        fund = {FUND: {"tickers": {"AAA": {"end": "2026-09-30", "t": {"ni": 1e8, "ocf": 2e7, "oi": 5e7, "rev": 1e9}, "use": {"ni": "filed", "rev": "filed"}, "q": [], "g": {"rev": [0.05]}, "m": {"ic": 1.2}, "te": {}}}}}
        q = lambda d, sh, debt: {"date": d, "weightedAverageShsOut": sh}
        fin = {FIN % "AAA": {"incomeQuarterly": [q("2026-09-30", 110e6, 0), q("2025-09-30", 100e6, 0)],
                             "balanceQuarterly": [{"date": "2026-09-30", "totalDebt": 9e8}, {"date": "2025-09-30", "totalDebt": 7e8}]}}
        falling, rising = {"AAA": fs.path((40, 100.0), (1, 80.0))}, {"AAA": fs.path((40, 70.0), (1, 80.0))}
        self.both("VON", world([fs.row("AAA", 80.0)], {**fund, **fin}, hist=falling), False, "3 warning signs in its filings, and the stock is under its 50-day average")
        a, b = (say("VON", world([fs.row("AAA", 80.0)], {**fund, **fin}, hist=rising), up=x) for x in (True, False))
        self.assertEqual((a[0], b[0]), (fm.CAREFUL, fm.NONE))
        self.assertIn("He waits for the price to fall", a[1])
        clean = {FIN % "AAA": {"incomeQuarterly": [q("2026-09-30", 100e6, 0), q("2025-09-30", 100e6, 0)], "balanceQuarterly": [{"date": "2026-09-30", "totalDebt": 5e8}, {"date": "2025-09-30", "totalDebt": 7e8}]}}
        good = {FUND: {"tickers": {"AAA": dict(fund[FUND]["tickers"]["AAA"], t={"ni": 1e8, "ocf": 2e8, "oi": 2e8, "rev": 1e9}, m={"ic": 9.0})}}}
        a, b = (say("VON", world([fs.row("AAA", 80.0)], {**good, **clean}, hist=falling), up=x) for x in (True, False))
        self.assertEqual((a[0], b[0]), (fm.NONE, fm.AGAINST))                                            # no sign: nothing against a long, a lot against a short
        self.assertIn("Too few figures", say("VON", world([fs.row("AAA", 80.0)]))[1])
        for v in (a, b):
            self.assertNotRegex(v[1].lower(), "fraud|cheat|lie")

    def test_vex_only_where_a_pattern_fired(self):
        ev = lambda side: {"t": "AAA", "s": "rsi2_washout", "side": side, "exp": {"mean": 49.0, "hit": 53.7}}
        m = world([fs.row("AAA", 100.0), fs.row("BBB", 50.0)])
        m.meeting_patterns = ([ev("buy")], "2026-12-29")
        self.both("VEX", m, True, "'sold hard for two days in an uptrend' fired on Dec 29, 2026: up, +0.49 %")
        self.assertIsNone(say("VEX", m, "BBB"))
        m.meeting_patterns = ([ev("sell")], "2026-12-29")
        self.both("VEX", m, False, "fired on Dec 29, 2026: down")

    def test_vik_on_what_options_price_in(self):
        o = lambda iv: {OPT: {"tickers": {"AAA": {"atmIv30": iv, "session": "2026-12-29"}}}, STATS: {"date": "2026-12-29", "tickers": {"AAA": {"d": "2026-12-29", "s20": 30.0}}}}
        call = {"instrument": "option", "optionType": "call", "optionStrike": 100, "optionStructure": "long_call"}
        credit = {"instrument": "option", "optionStructure": "bull_put_credit", "optionLegs": []}
        dear, cheap, far, near = world([fs.row("AAA", 100.0)], o(0.6)), world([fs.row("AAA", 100.0)], o(0.24)), lambda t: {"next": {"date": "2027-03-10"}}, lambda t: {"next": {"date": "2027-01-20"}}
        dear.earnings = far
        self.assertEqual([say("VIK", dear, t=x)[0] for x in (None, call, credit)], [fm.CAREFUL, fm.AGAINST, fm.FOR])
        self.assertEqual([say("VIK", cheap, t=x)[0] for x in (None, call, credit)], [fm.NONE, fm.FOR, fm.AGAINST])
        dear.earnings = near                                                                              # the report is what the price is for
        self.assertEqual([say("VIK", dear, t=x)[0] for x in (None, call, credit)], [fm.NONE] * 3)
        self.assertIsNone(say("VIK", world([fs.row("AAA", 100.0)])))

    def test_vince_only_in_his_two_groups(self):
        tech = dict(sector="Technology", industry="Software - Application", marketcapUSD=6e9)
        m = world([fs.row("AAA", 100.0, **tech), fs.row("BBB", 50.0)], {FUND: {"tickers": {"AAA": fp.tech_row()}}})
        self.both("VINCE", m, True, "His numbers are right: sales, twelve months +20.0 %")
        self.assertIsNone(say("VINCE", m, "BBB"))
        self.both("VINCE", world([fs.row("AAA", 100.0, **tech)], {FUND: {"tickers": {"AAA": fp.tech_row(growth=-0.2)}}}), False, "Its sales fell 20 %; under 5 % growth he sells")
        self.assertEqual(say("VINCE", world([fs.row("AAA", 100.0, **tech)], {FUND: {"tickers": {"AAA": fp.tech_row(growth=0.08)}}})), (fm.NONE, "Not one he would buy: sales grew 8.0 %, not 10 %."))
        self.both("VINCE", world([fs.row("AAA", 100.0, **tech)], {FUND: {"tickers": {"AAA": fp.tech_row()}}}, management=lambda t: [30]), False, "its management score is 30".capitalize())

    def test_virgil_on_the_sector_or_the_country(self):
        line = lambda a, b: fs.path((250, a), (1, b), n=320)
        rows = [fs.row("AAA", 100.0, sector="Energy"), fs.row("BBB", 50.0, sector="Technology"), fs.row("CCC", 50.0, sector="Utilities"), fs.row("TATA", 20.0, country="India"), fs.row("ULVR", 20.0, country="United Kingdom"),
                fs.etf("XLE", 90.0), fs.etf("XLK", 200.0), fs.etf("INDA", 50.0), fs.etf("XLU", 60.0)]
        m = world(rows, hist={"SPY": line(600.0, 700.0), "XLE": line(50.0, 90.0), "XLK": line(260.0, 200.0), "INDA": line(30.0, 50.0), "XLU": line(58.0, 60.0)})
        m.meeting_funds = fm.funds_read(m, RULES["VIRGIL"])
        self.both("VIRGIL", m, True, "Energy (XLE) is above its 200-day average")
        self.both("VIRGIL", m, False, "Technology (XLK) is under its 200-day average", "BBB")
        self.assertEqual(say("VIRGIL", m, "TATA")[0], fm.FOR)
        self.assertEqual(say("VIRGIL", m, "CCC")[0], fm.NONE)                                            # above its average, but behind the S&P 500: neither
        self.assertIsNone(say("VIRGIL", m, "ULVR"))                                                      # no fund for that country: nothing said

    def test_only_who_knows_this_kind_of_thing_is_asked(self):
        rows = [fs.row("AAA", 100.0), fs.row("UKCO", 20.0, country="United Kingdom"), fs.etf("GDX", 40.0), fs.row("GC=F", 4000.0, assetClass="Future", country=""), fs.row("BNK", 40.0, sector="Financial Services", industry="Banks - Regional")]
        m = world(rows)
        ask = lambda tk: [n for n in fm.ASK if fm.in_field(n, RULES[n], tk, m.universe[tk])]
        self.assertEqual(ask("AAA"), ["VANCE", "VITO", "VIO", "VON", "VEX", "VIK", "VIRGIL"])
        self.assertEqual(ask("BNK"), ["VANCE", "VITO", "VIO", "VON", "VEX", "VIK", "VINCE", "VIRGIL"])
        self.assertEqual((ask("UKCO"), ask("GDX"), ask("GC=F")), (["VIK", "VIRGIL"], ["VIK"], []))


class TheFloor(unittest.TestCase):
    def table(self, trades, betas, extra=(), **kw):
        rows = [fs.row("AAA", 100.0, sector="Energy"), fs.row("BBB", 50.0, sector="Technology"), fs.row("CC=F", 10.0, assetClass="Future", country="")] + list(extra)
        m = world(rows, {STATS: {"date": "2026-12-29", "tickers": {t: {"d": "2026-12-29", "b1": [b, 252, 0.5]} for t, b in betas.items()}}}, trades, **kw)
        return m, fm.Table(m, {}, m.val(), RULES["VERA"])

    def test_stress_by_beta_with_options_repriced(self):
        call = {"id": "o", "ticker": "AAA", "status": "open", "instrument": "option", "direction": "long", "optionType": "call", "optionStrike": 100.0, "optionExpiry": "2027-06-18", "optionIV": 0.4, "optionContracts": 1,
                "notional": 1200.0, "maxLoss": 1200.0, "entryDate": "2026-12-01", "pnl": 0.0}
        m, F = self.table([pos("AAA", shares=100.0), pos("BBB", False, 50.0, shares=100.0), call, pos("CC=F", px=10.0)], {"AAA": 1.0, "BBB": 2.5})      # a stock's beta is pulled a third of the way to 1: 1.0 and 2.0
        x = fm.stress(F)
        at = {s["spx"]: s for s in x["shocks"]}
        lost = fm.reprice(call, 100.0, 90.0, m.date)
        self.assertTrue(-700 < lost < -400, lost)                                                        # less than the 1,000 the shares behind it lose
        self.assertAlmostEqual(at[-10]["dollars"], -1000 + 1000 + lost, delta=1)                         # the long -10 %, the short -20 % of 50
        self.assertTrue(at[10]["dollars"] > 0 and at[-20]["dollars"] < 2 * at[-10]["dollars"] or lost)
        self.assertEqual((x["left"], at[-10]["most"][0]["ticker"], at[-10]["books"]), (["CC=F"], "AAA", {"VAL": at[-10]["dollars"]}))
        self.assertGreaterEqual(fm.reprice(call, 100.0, 1.0, m.date), -1300)                             # a bought option loses what it is worth, not more
        spread = dict(call, optionLegs=[{"type": "put", "strike": 90, "side": "short", "iv": 0.4}, {"type": "put", "strike": 85, "side": "long", "iv": 0.4}])
        self.assertTrue(-500 < fm.reprice(spread, 100.0, 50.0, m.date) < -200)                           # 5 dollars wide: never more than 500
        self.assertIsNone(fm.reprice({"optionContracts": 1}, 100.0, 90.0, m.date))

    def test_vera_says_the_loss_and_what_is_over_her_limits(self):
        m, F = self.table([pos("AAA", shares=300.0)], {"AAA": 1.0})
        v, s, _ = fm.vera(m, F, RULES["VERA"])
        self.assertEqual(v["stance"], fm.CAREFUL)
        self.assertIn("it would lose about $3,000", v["text"])
        self.assertIn("Over her limit of 20 % a sector: Energy +30 %", v["text"])
        m, F = self.table([pos("BBB", False, 50.0, shares=100.0)], {"BBB": 1.0})
        self.assertIn("would make it about $500", fm.vera(m, F, RULES["VERA"])[0]["text"])

    def test_the_market_is_virgils_and_vans(self):
        ctx = lambda weak: {"data/derived/credit_context.json": {"generatedAt": "2026-12-30T12:00:00+00:00", "together": {"banksWeak": weak, "fedWeak": weak, "both": weak}}}
        def said(weak, spy, trades=()):
            m = world([fs.row("AAA", 100.0)], ctx(weak), trades, hist={"SPY": spy})
            m.meeting_funds = fm.funds_read(m, RULES["VIRGIL"])
            return {v["who"]: v for v in fm.market_views(m, RULES, fm.Table(m, {}, m.val(), RULES["VERA"]))}
        up, down = fs.path((250, 500.0), (1, 700.0), n=320), fs.path((250, 900.0), (1, 700.0), n=320)
        self.assertEqual([said(w, h)["VIRGIL"]["stance"] for w, h in ((False, up), (False, down), (True, down))], [fm.FOR, fm.CAREFUL, fm.AGAINST])
        self.assertIn("He would be 30 % long.", said(False, down)["VIRGIL"]["text"])
        rich = [pos("AAA", shares=700.0)]
        self.assertEqual([said(w, up, rich)["VAN"]["stance"] for w in (False, True)], [fm.CAREFUL] * 2)
        self.assertIn("He would hold 30 %, the smaller share", said(True, up, rich)["VAN"]["text"])
        self.assertEqual(said(False, up)["VAN"]["stance"], fm.NONE)


class TheMeeting(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "floor"
        self.dir.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def doc(self, name="meeting.json"):
        return json.loads((self.dir / name).read_text())

    def lines(self, d="2026-12-30"):
        return [json.loads(x) for x in (self.dir / "meetings" / f"{d}.jsonl").read_text().splitlines()]

    RUN = {"AAA": fs.path((23, 85.0), (1, 100.0)), "BBB": fs.path((23, 80.0), (1, 60.0))}

    def scene(self, *trades, **kw):
        return world([fs.row("AAA", 100.0), fs.row("BBB", 60.0)], None, trades, hist=kw.pop("hist", dict(self.RUN)), **kw)

    def test_once_a_session_and_a_late_position_after_it(self):
        a, b = pos("AAA", px=90.0), pos("BBB", px=70.0)
        m = self.scene(a)
        self.assertEqual(fm.due(self.dir, m.date, ["AAA-1"]), "today's")
        fm.hold(m, self.dir)
        d = self.doc()
        p = d["positions"][0]
        self.assertEqual((d["date"], d["before"], p["who"], p["what"], p["move"], p["holder"]["decision"]), ("2026-12-30", None, "VAL", "long 10 shares", 11.11, "hold"))
        self.assertEqual({v["who"]: v["stance"] for v in p["views"]}["VITO"], fm.FOR)
        self.assertIsNone(fm.due(self.dir, m.date, ["AAA-1"]))
        self.assertIsNone(fm.hold(self.scene(a), self.dir))
        opened = d["openedAt"]
        self.assertEqual(fm.due(self.dir, m.date, ["AAA-1", "BBB-1"]), "more")
        m = self.scene(a, b)
        fm.hold(m, self.dir)
        d = self.doc()
        self.assertEqual(([p["ticker"] for p in d["positions"]], d["openedAt"], len([x for x in self.lines() if "meeting" in x])), (["AAA", "BBB"], opened, 1))
        self.assertTrue(any(x.startswith("VITO · note BBB: against VAL's long. ") for x in m.lines), m.lines)
        self.assertFalse(any(" · scan: " in x for x in m.lines))                                         # the market was said once
        fm.hold(self.scene(b), self.dir)                                                                  # one sold since: nothing new, nothing written
        self.assertEqual(len(self.doc()["positions"]), 2)

    def test_the_next_day_says_what_changed(self):
        fm.hold(self.scene(pos("AAA"), pos("BBB")), self.dir)
        flat = dict(self.RUN, AAA=fs.path((24, 99.0), (1, 100.0), day="2026-12-31"))
        m = world([fs.row("AAA", 100.0), fs.row("BBB", 60.0)], None, [pos("AAA"), pos("BBB")], hist=flat, day="2026-12-31")
        fm.hold(m, self.dir)
        d = self.doc()
        self.assertEqual((d["date"], d["before"]), ("2026-12-31", "2026-12-30"))
        self.assertIn({"who": "VITO", "was": "for", "now": "none"}, [{k: c[k] for k in ("who", "was", "now")} for c in d["changes"] if c["ticker"] == "AAA"])
        self.assertFalse([c for c in d["changes"] if c["ticker"] == "BBB" and c["who"] == "VITO"])       # he says the same: not a change
        self.assertTrue((self.dir / "meetings" / "2026-12-30.jsonl").exists() and self.lines("2026-12-31"))

    def test_a_clock_that_runs_out_goes_on_at_the_next_pass(self):
        rows = [fs.row(f"T{i}", 100.0) for i in range(4)]
        trades = [pos(f"T{i}", shares=20.0 - i) for i in range(4)]
        m, n = world(rows, None, trades), []
        old, until = fm.put, [None]

        def slow(m_, *a):
            if len(n) == 2:
                raise TimeoutError("his time for this pass is used up")
            n.append(a[-1]["ticker"])
            return old(m_, *a)
        fm.put = slow
        try:
            fm.hold(m, self.dir)
        finally:
            fm.put = old
        d = self.doc()
        self.assertEqual(([p["ticker"] for p in d["positions"]], d["waiting"]), (["T0", "T1"], 2))
        self.assertIn("2 wait for the next pass", " ".join(m.lines))
        self.assertEqual(fm.due(self.dir, m.date, [t["id"] for t in trades]), "more")
        fm.hold(world(rows, None, trades), self.dir)
        self.assertEqual(([p["ticker"] for p in self.doc()["positions"]], self.doc()["waiting"]), (["T0", "T1", "T2", "T3"], 0))
        self.assertIsNone(until[0])

    def test_a_voice_that_runs_out_of_time_stops_the_meeting_not_the_voice(self):
        old, n = fm.ASK["VITO"], []

        def slow(*a):
            n.append(1)
            if len(n) == 2:
                raise TimeoutError("used up")
            return old(*a)
        fm.ASK["VITO"] = slow
        try:
            fm.hold(self.scene(pos("AAA", shares=20.0), pos("BBB")), self.dir)
        finally:
            fm.ASK["VITO"] = old
        d = self.doc()
        self.assertEqual(([p["ticker"] for p in d["positions"]], d["waiting"], "failed" in d["positions"][0]), (["AAA"], 1, False))

    def test_the_guard_on_reading_is_taken_off_again(self):
        m = self.scene(pos("AAA"))
        fetch, hist = m.fetch_json, m.history
        fm.hold(m, self.dir)
        self.assertIs(m.fetch_json, fetch)
        self.assertIs(m.history, hist)
        m = self.scene(pos("AAA"), pos("BBB"))
        fetch, hist = m.fetch_json, m.history
        fm.hold(m, self.dir)                                                                              # a late position, the market already said
        self.assertEqual((m.fetch_json is fetch, m.history is hist, len(self.doc()["positions"])), (True, True, 2))
        t0 = time.monotonic()
        self.assertRaises(TimeoutError, fm.ft._within(fetch, t0 - 1), "x")

    def test_one_broken_voice_is_named_and_the_others_are_heard(self):
        old = fm.ASK["VITO"]
        fm.ASK["VITO"] = lambda *a: 1 / 0
        try:
            fm.hold(self.scene(pos("AAA")), self.dir)
        finally:
            fm.ASK["VITO"] = old
        p = self.doc()["positions"][0]
        self.assertEqual(p["failed"], ["VITO (ZeroDivisionError)"])
        self.assertIn("VANCE", [v["who"] for v in p["views"]])

    def test_the_holder_is_not_asked_and_a_name_without_a_price_is_said(self):
        (self.dir / "books").mkdir()
        m = self.scene()
        b = fs.book(m, "VITO")
        b.buy("AAA", m.quote("AAA"), 5000.0, "near its high, rising")
        b.save(self.dir / "books" / "VITO.json")
        m = self.scene(pos("GONE"))
        fm.hold(m, self.dir)
        by = {p["ticker"]: p for p in self.doc()["positions"]}
        self.assertEqual((by["AAA"]["who"], "VITO" in [v["who"] for v in by["AAA"]["views"]]), ("VITO", False))
        self.assertEqual((by["GONE"]["views"], by["GONE"]["note"]), ([], "no price in the books this pass: nobody was asked"))

    def test_the_first_view_stays_and_is_judged_when_the_trade_is_over(self):
        fm.hold(self.scene(pos("AAA"), pos("BBB")), self.dir)                                            # VITO: for AAA at 100, against BBB at 60
        v = self.doc("views.json")
        self.assertEqual({k: t["views"]["VITO"]["stance"] for k, t in v["trades"].items()}, {"AAA-1": "for", "BBB-1": "against"})
        turned = {"AAA": fs.path((24, 130.0), (1, 100.0), day="2026-12-31"), "BBB": self.RUN["BBB"]}
        fm.hold(world([fs.row("AAA", 100.0), fs.row("BBB", 60.0)], None, [pos("AAA"), pos("BBB")], hist=turned, day="2026-12-31"), self.dir)
        self.assertEqual(self.doc("views.json")["trades"]["AAA-1"]["views"]["VITO"], {"stance": "for", "on": "2026-12-30", "price": 100.0})      # his first word, not his last
        over = lambda tk, px, **k: pos(tk, status="closed", exitPrice=px, exitDate="2027-01-04", **k)
        m = world([fs.row("AAA", 100.0), fs.row("BBB", 60.0), fs.row("CCC", 10.0)], None, [over("AAA", 95.0), over("BBB", 54.0), pos("CCC", px=10.0)], hist=self.RUN, day="2027-01-04")
        fm.hold(m, self.dir)
        v = self.doc("views.json")
        self.assertEqual([(t["views"]["VITO"]["after"], t["views"]["VITO"]["right"]) for t in (v["trades"]["AAA-1"], v["trades"]["BBB-1"])], [(-5.0, False), (-10.0, True)])
        self.assertEqual(v["score"]["VITO"], {"for": {"said": 1, "right": 0}, "against": {"said": 1, "right": 1}})

    def test_switched_off_or_unreadable_means_no_meeting(self):
        p = self.dir / "m.json"
        for text in ('{"meeting": {"on": false}}', '{"meeting": {"on": "yes"}}', "{}", "not json"):
            p.write_text(text)
            self.assertIs(fm.settings(p)["on"], False)
            self.assertIsNone(fm.hold(self.scene(pos("AAA")), self.dir, p))
        self.assertFalse((self.dir / "meeting.json").exists())
        self.assertEqual(fm.settings(), {"on": True, "maxSeconds": 120.0})


class WholePass(unittest.TestCase):
    """The runner's own main(), on a made-up market."""

    def test_vals_journal_is_the_same_bytes_with_the_meeting_and_without(self):
        with tempfile.TemporaryDirectory() as tmp:
            held = dict(tft.HELD, id="TCHA-1", ticker="TCHA", entryPrice=95.0, shares=30.0, notional=2850.0, dollars=2850.0, stopPrice=70.0, targetPrice=150.0, lastPrice=99.0, sector="Technology")
            j = dict(tft.JOURNAL, trades=[held, tft.DONE])
            on, off = fp.tree(Path(tmp) / "on", j), fp.tree(Path(tmp) / "off", j)
            p = off / "config" / "floor" / "mandates.json"
            p.write_text(json.dumps(dict(json.loads(p.read_text()), meeting={"on": False})))
            out = fp.run_pass(on, fp.world())
            fp.run_pass(off, fp.world())
            self.assertEqual([tft.sha(on, n) for n in ("bot_training_data.json", "ledger_audit.json")], [tft.sha(off, n) for n in ("bot_training_data.json", "ledger_audit.json")])
            self.assertFalse((off / "data" / "floor" / "meeting.json").exists())
            d = json.loads((on / "data" / "floor" / "meeting.json").read_text())
            by = {p["ticker"]: {v["who"]: v["stance"] for v in p["views"]} for p in d["positions"]}
            self.assertEqual(by["TCHA"]["VINCE"], "for")                                                 # his numbers, and a new CFO
            self.assertFalse((on / "data" / "floor" / "books").exists())                                 # nobody traded
            said = [r for r in fp.minutes(on) if "meeting: " in r["text"]]
            self.assertEqual((len(said), said[0]["who"], said[0]["kind"]), (1, "floor", "summary"))
            self.assertIn("VERA · scan: The floor leans", out)
            again = fp.run_pass(on, fp.world(now="2026-12-30T17:35:00Z"), now="2026-12-30T17:35:00Z")
            self.assertNotIn("the floor's meeting:", again)                                              # once a session
            early = fp.tree(Path(tmp) / "early", j)
            fp.run_pass(early, fp.world(now="2026-12-30T14:35:00Z"), now="2026-12-30T14:35:00Z")
            self.assertFalse((early / "data" / "floor" / "meeting.json").exists())                       # 9:35 AM: not before new trades may be opened


if __name__ == "__main__":
    unittest.main()
