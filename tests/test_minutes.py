# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_minutes.py
#  z296: the session minutes (build order #10, §1o chip 5 - the debate layer's first form). Lines from the runner's own
#  12-24 10:05 ET pass (the entry scan that opened PLTR and ZSL) and its 10:35 ET pass, sorted by who said them; a line
#  that only repeats the session's earlier words (numbers aside) is left out; takes and reviews carry their trade's id;
#  the day's file is only ever appended to. Nothing here changes how the bot trades.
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
import minutes as mn  # noqa: E402

# the runner's own words, 12-24 10:05 ET (trimmed to the kinds; the "[bot_runner]" prefix is print's, not the line's)
PASS_1005 = [
    "=== run 2026-12-24 · dry_run=False ===",
    "limits: maxNew=6 maxPos=40 sizePct=3 reservePct=15 minScore=0.25",
    "state: bankroll $106,966.14 · 38 open · 155 total trades",
    "market: NYSE open · Thu 2026-12-24 10:05 ET · closes 13:00 ET (early close)",
    "universe: 2484 priced tickers in USD (700 scannable, 1784 price-only; 119 converted from local units)",
    "quotes: 2475/2497 fresh (≤ 30 min old) - only these can trade this pass",
    "learning: 114 closed trades replayed - 83 taught, 2 flat, 29 without signals, 11 forced (x0.5)",
    "regime: risk-on · opt IV 14% (calm) → calm confirms · quad 4 (market nowcast, Deflation (growth↓ inflation↓), as of 2026-12-23)",
    "bond trend (context, not scored): TLT mixed · 79.89 vs MA20 80.87 / MA50 80.85 · 10d -1.46% · stock/bond corr60 -0.33",
    "today's trends: sell-off (3 of 7) · S&P 500 0.328% (provisional 09:33) · run 1 through 2026-12-23 · new equity longs x0.90",
    "  review LLY long · medium (day 37 of ~40) · -5.0% · score +0.29 (entry +0.34) · earnings 2027-02-02 (40d) · stop 1240.6328 / "
    "target 1762.2625 → HOLD: thesis intact (aligned +0.29 in its direction) · credit A+",
    "  review POOL long · long (day 15 of ~180) · -6.8% · score +0.28 (entry +0.37) · earnings 2027-02-17 (55d) · stop 160.56 / "
    "target None → HOLD: thesis intact (aligned +0.28 in its direction) · credit BBB",
    "  review BRK-B long · medium (day 31 of ~40) · +1.4% · score +0.26 (entry +0.42) · stop 509.432 / target 723.625 → HOLD: thesis intact",
    "risk: book $106,820 · high-water $120,945 (2026-10-19) · drawdown 11.7% → new risk x0.50 · today +0.35%",
    "entries: 2344 tickers with a fresh quote whose home market is open now",
    "  mode=explore regime=risk-on quad=None · scanned 554 · 58 long / 19 short pass (min 0.25 long, -0.15 short today)",
    "  2 not traded - the quote isn't trading (z234: no volume, the same close 5 sessions running, or no daily bar for 3+ sessions)",
    "    ZR=F     tech +0.48 · research +0.11 [drivers -0.05, supplyChain +0.09, news +0.00, seasonality +0.85] · news 4",
    "  reserved a slot for pattern-led PLTR (score 0.31, blend)",
    "  SNK: no option (no liquid contract near the target delta) - bearish idea skipped (shorts off)",
    "  PLTR: IV lower (IV percentile 3 of 39 days) → long call",
    "  PLTR: one contract ($2,990 at risk) is more than the $479 available (budget $479)",
    "  risk: skip HACK long - cluster: moves with QLYS (+0.77), BUG (+0.99)",
    "  risk: skipped cluster 2 · new risk today 0.43% of the book (cap 2.5%)",
    "  opened PLTR long shares · long · $893 (score 0.31)",
    "  opened ZSL long shares · short · $1,558 (score 0.36)",
    "stamped updatedAt on 2 changed trade(s)",
    "summary: +2 opened · 0 closed · bankroll $106,966.14 · book $106,820.19",
    "wrote /home/runner/work/TRAPP2-BOT/TRAPP2-BOT/data/bot_training_data.json",
    "::warning::ledger exit-stale-quote: PFE call 30 x66 (2026-10-29 -> 2026-11-02) exited on 2026-11-02",
]
# 10:35 ET: the same words with new numbers (said already), one reason changed, the new positions' first reviews
PASS_1035 = [
    "limits: maxNew=6 maxPos=40 sizePct=3 reservePct=15 minScore=0.25",
    "state: bankroll $106,966.14 · 40 open · 157 total trades",
    "market: NYSE open · Thu 2026-12-24 10:35 ET · closes 13:00 ET (early close)",
    "today's trends: under pressure (2 of 7) · S&P 500 0.598% (provisional 10:03) · run 1 through 2026-12-23 · no size change",
    "  review LLY long · medium (day 37 of ~40) · -4.6% · score +0.30 (entry +0.34) · earnings 2027-02-02 (40d) · stop 1240.6328 / "
    "target 1762.2625 → HOLD: thesis intact (aligned +0.30 in its direction) · credit A+",
    "  review POOL long · long (day 15 of ~180) · -7.1% · score +0.24 (entry +0.37) · earnings 2027-02-17 (55d) · stop 160.56 / "
    "target None → HOLD: signal faded to +0.24 - exits at the stop / target or the 180-session horizon · credit BBB",
    "  review PLTR long · long (day 0 of ~180, min hold 15) · -0.3% · score +0.31 (entry +0.31) · stop 156.4125 / target None → "
    "HOLD: minimum hold (0/15 sessions) - only a −25% move closes it · credit A",
    "risk: book $106,790 · high-water $120,945 (2026-10-19) · drawdown 11.7% → new risk x0.50 · today +0.32%",
    "entries: today's entry scan already ran (10:05 ET) - one scan per session; exits and requests still run every pass",
    "summary: +0 opened · 0 closed · bankroll $106,966.14 · book $106,790.11",
    "  closed MOS (thesis-break) realized $-12.40",
    "  trimmed REGN 0.5 sh @tier1 -> locked $41.20",
]
STATE = {"trades": [
    {"id": "PLTR-2026-12-24-runner-1", "ticker": "PLTR", "status": "open", "entryDate": "2026-12-24", "entryAt": "2026-12-24T15:05:00+00:00"},
    {"id": "ZSL-2026-12-24-runner-2", "ticker": "ZSL", "status": "open", "entryDate": "2026-12-24", "entryAt": "2026-12-24T15:05:00+00:00"},
    {"id": "LLY-old", "ticker": "LLY", "status": "open", "entryDate": "2026-11-12"},
    {"id": "MOS-1", "ticker": "MOS", "status": "closed", "entryDate": "2026-11-25", "exitDate": "2026-12-24"},
    {"id": "MOS-0", "ticker": "MOS", "status": "closed", "entryDate": "2026-09-01", "exitDate": "2026-09-30"},
    {"id": "X-void", "ticker": "SSNLF", "status": "void", "entryDate": "2026-12-24"}]}


class Classify(unittest.TestCase):
    def test_who_said_it(self):
        got = {ln.strip()[:30]: (r["who"], r["kind"], r.get("ticker")) for ln in PASS_1005 for r in [mn.minute_of(ln)] if r}
        want = {
            "limits: maxNew=6 maxPos=40 siz": ("VERA", "limits", None),
            "state: bankroll $106,966.14 · ": ("floor", "snapshot", None),
            "market: NYSE open · Thu 2026-1": ("floor", "snapshot", None),
            "quotes: 2475/2497 fresh (≤ 30 ": ("floor", "snapshot", None),
            "learning: 114 closed trades re": ("VAL", "learning", None),
            "regime: risk-on · opt IV 14% (": ("floor", "snapshot", None),
            "bond trend (context, not score": ("floor", "snapshot", None),
            "today's trends: sell-off (3 of": ("floor", "snapshot", None),
            "review LLY long · medium (day ": ("VAL", "review", "LLY"),
            "review POOL long · long (day 1": ("VAL", "review", "POOL"),
            "review BRK-B long · medium (da": ("VAL", "review", "BRK-B"),
            "risk: book $106,820 · high-wat": ("VERA", "limit", None),
            "entries: 2344 tickers with a f": ("VAL", "scan", None),
            "mode=explore regime=risk-on qu": ("VAL", "scan", None),
            "2 not traded - the quote isn't": ("floor", "data", None),
            "ZR=F     tech +0.48 · research": ("VAL", "candidate", "ZR=F"),
            "reserved a slot for pattern-le": ("VAL", "note", None),
            "SNK: no option (no liquid cont": ("VAL", "pass", "SNK"),
            "PLTR: IV lower (IV percentile ": ("VAL", "note", "PLTR"),
            "PLTR: one contract ($2,990 at ": ("VERA", "veto", "PLTR"),
            "risk: skip HACK long - cluster": ("VERA", "veto", "HACK"),
            "risk: skipped cluster 2 · new ": ("VERA", "limit", None),
            "opened PLTR long shares · long": ("VAL", "take", "PLTR"),
            "opened ZSL long shares · short": ("VAL", "take", "ZSL"),
            "summary: +2 opened · 0 closed ": ("floor", "summary", None),
        }
        self.assertEqual(got, want)                            # the run banner, plumbing and ::warning:: lines are not minutes
        self.assertIsNone(mn.minute_of("summary: +0 opened · 0 closed · bankroll $1.00 · book $1.00"))
        self.assertEqual(mn.minute_of("  closed MOS (thesis-break) realized $-12.40")["kind"], "close")
        self.assertEqual(mn.minute_of("  trimmed REGN 0.5 sh @tier1 -> locked $41.20")["ticker"], "REGN")
        self.assertEqual(mn.minute_of("  review 000660.KS long · long (day 3 of ~180) · +1.0% → HOLD: thesis intact")["ticker"], "000660.KS")
        self.assertEqual(mn.minute_of("  at max positions (40/40) — no new entries")["who"], "VERA")
        self.assertEqual(mn.minute_of("  liquidity: skip XYZ - a position over 2% of its day")["kind"], "veto")
        self.assertEqual(mn.minute_of("  rotated out VRTX (faded +0.05, realized $1.00) → room for NVDA (score 0.40)")["kind"], "rotate")
        self.assertIsNone(mn.minute_of("[supabase] SUPABASE_SERVICE_ROLE=…"))

    def test_said_already_means_the_same_words_numbers_aside(self):
        a = mn.minute_of(PASS_1005[10])
        b = mn.minute_of(PASS_1035[4])
        self.assertEqual(mn.key_of(a), mn.key_of(b))                                     # LLY: new numbers, same words
        self.assertNotEqual(mn.key_of(mn.minute_of(PASS_1005[11])), mn.key_of(mn.minute_of(PASS_1035[5])))   # POOL's reason changed


class Day(unittest.TestCase):
    def test_two_passes_appended_said_once(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "floor" / "minutes" / "2026-12-24.jsonl"
            refs = mn.refs_of(STATE, "2026-12-24")
            self.assertEqual(refs, {"PLTR": "PLTR-2026-12-24-runner-1", "ZSL": "ZSL-2026-12-24-runner-2", "LLY": "LLY-old", "MOS": "MOS-1"})
            n1 = mn.append_minutes(p, PASS_1005, "2026-12-24T15:07:29Z", refs)
            self.assertEqual(n1, {"added": 25, "skipped": 0, "VAL": 12, "VERA": 5, "floor": 8})
            first = p.read_text(encoding="utf-8")
            n2 = mn.append_minutes(p, PASS_1035, "2026-12-24T15:35:13Z", refs)
            self.assertTrue(p.read_text(encoding="utf-8").startswith(first))                 # appended, never rewritten
            rows = mn.read_day(p)
            new = [r for r in rows if r["t"] == "2026-12-24T15:35:13Z"]
            self.assertEqual([(r["kind"], r.get("ticker")) for r in new],
                             [("snapshot", None), ("review", "POOL"), ("review", "PLTR"), ("scan", None), ("close", "MOS"),
                              ("trim", "REGN")])
            self.assertEqual(n2["skipped"], 5)                   # limits, the market line, LLY's review, VERA's book, state
            self.assertEqual(new[0]["text"][:28], "today's trends: under pressu")
            takes = [r for r in rows if r["kind"] == "take"]
            self.assertEqual([r["ref"] for r in takes], ["PLTR-2026-12-24-runner-1", "ZSL-2026-12-24-runner-2"])
            self.assertEqual(new[4]["ref"], "MOS-1")                                         # the trade closed that day
            self.assertNotIn("ref", new[5])                                                    # REGN: no trade on file here
            self.assertTrue(all(set(r) <= {"t", "who", "kind", "ticker", "text", "ref"} for r in rows))
            # a third pass that only repeats: nothing added, the file untouched
            before = p.read_text(encoding="utf-8")
            n3 = mn.append_minutes(p, PASS_1035[:5], "2026-12-24T16:05:00Z", refs)
            self.assertEqual((n3["added"], p.read_text(encoding="utf-8")), (0, before))

    def test_a_bad_line_in_the_file_is_kept_and_skipped(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "d.jsonl"
            p.write_text('{"t":"x","who":"VAL","kind":"review","ticker":"LLY","text":"' + PASS_1005[10].strip() + '"}\nnot json\n', encoding="utf-8")
            n = mn.append_minutes(p, [PASS_1035[4]], "t2")
            self.assertEqual((n["added"], n["skipped"]), (0, 1))                               # LLY said already
            self.assertIn("not json", p.read_text(encoding="utf-8"))


class Runner(unittest.TestCase):
    def test_wired_with_the_journal(self):
        src = (ROOT / "pipeline" / "bot_runner.py").read_text()
        self.assertIn('    _MINUTES.append(" ".join(str(x) for x in a))', src)               # every log line, this pass
        self.assertEqual(src.count("    write_minutes(state)               # z296"), 2)       # both journal writes
        self.assertIn('day = mh.et_now().strftime("%Y-%m-%d")', src)
        self.assertIn('STATE_FILE.parent / "floor" / "minutes" / f"{day}.jsonl"', src)
        for wf in ("bot-runner.yml", "bot-actions.yml"):                                      # data/floor - the folder
            self.assertIn("git add -A data/floor", (ROOT / ".github" / "workflows" / wf).read_text())

    def test_the_runners_log_feeds_the_minutes(self):
        import importlib
        br = importlib.import_module("bot_runner")
        with tempfile.TemporaryDirectory() as td:
            old_state, old = br.STATE_FILE, (list(br._MINUTES), br._MIN_DONE[0])
            try:
                br.STATE_FILE = Path(td) / "data" / "bot_training_data.json"
                br._MINUTES.clear()
                br._MIN_DONE[0] = 0
                br.log("  opened PLTR long shares · long · $893 (score 0.31)")
                br.write_minutes(STATE)
                br.write_minutes(STATE)                                                      # a second write: nothing new
                files = list((Path(td) / "data" / "floor" / "minutes").glob("*.jsonl"))
                self.assertEqual(len(files), 1)
                rows = [json.loads(x) for x in files[0].read_text(encoding="utf-8").splitlines()]
                self.assertEqual([(r["who"], r["kind"], r.get("ref")) for r in rows], [("VAL", "take", "PLTR-2026-12-24-runner-1")])
            finally:
                br.STATE_FILE = old_state
                br._MINUTES[:] = old[0]
                br._MIN_DONE[0] = old[1]


if __name__ == "__main__":
    unittest.main()
