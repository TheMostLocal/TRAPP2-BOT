# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_floor.py
#  z291: the Virtual Trading Floor's first chips (build order #10, §1o). The roster file, a desk on every trade (VAL
#  when none), each desk's book and the floor overall (the desks added up), the signal registry, the floor file -
#  and VERA's risk limits as data: config/risk_limits.json holds exactly the numbers the code used, a repo Variable
#  still wins, an unreadable file changes nothing. Nothing here changes how the bot trades.
#  z360: eleven on the roster (VINCE and VIRGIL, approved 12-30), VAL still the only one switched on. The code that trades
#  the other two: test_floor_traders.py, test_vince.py, test_virgil.py.
#  Run: python -m unittest discover -s tests
# ============================================================
import importlib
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
import risk_book as rb  # noqa: E402


class Roster(unittest.TestCase):
    def test_eleven_val_trades_the_rest_wait(self):
        r = fl.load_roster()
        self.assertEqual([m["id"] for m in r], ["VAL", "VANCE", "VITO", "VAN", "VEX", "VIO", "VON", "VIK", "VERA", "VINCE", "VIRGIL"])
        self.assertEqual([m["id"] for m in r if m.get("trading")], ["VAL"])        # the switch is Collin's (ROSTER.md)
        self.assertIn("risk_limits.json", next(m for m in r if m["id"] == "VERA")["owns"])
        self.assertEqual(fl.load_roster("/no/such/file.json"), [])


def T(tid, status, pl=0.0, desk=None, notional=1000.0):
    t = {"id": tid, "status": status, "pl": pl, "notional": notional}
    if desk:
        t["desk"] = desk
    return t


class Desks(unittest.TestCase):
    def test_desk_of(self):
        self.assertEqual((fl.desk_of({}), fl.desk_of({"desk": "vito"}), fl.desk_of(None)), ("VAL", "VITO", "VAL"))

    def test_books_and_the_floor(self):
        trades = [T("a", "closed", 120.0), T("b", "closed", -40.0), T("c", "open", notional=2500.0), T("d", "closed", 0.0),
                  T("e", "void", 999.0), T("f", "closed", 60.0, desk="VITO"), T("g", "open", desk="VITO", notional=800.0)]
        sc = fl.desk_scores(trades, lambda t: t["pl"], lambda t: t["notional"])
        v = sc["desks"]["VAL"]
        self.assertEqual((v["trades"], v["open"], v["closed"], v["won"], v["lost"], v["winRate"], v["realizedPnl"], v["openAtCost"]),
                         (4, 1, 3, 1, 1, 0.5, 80.0, 2500.0))                        # a flat trade isn't a win or a loss; void left out
        f = sc["floor"]                                                                 # the 10th: every desk added up
        self.assertEqual((f["trades"], f["open"], f["won"], f["realizedPnl"], f["openAtCost"], f["winRate"]), (6, 2, 2, 140.0, 3300.0, 0.667))
        self.assertEqual(fl.desk_scores([], lambda t: 0)["floor"]["winRate"], None)


class Registry(unittest.TestCase):
    def test_every_signal_described(self):
        import bot_runner as br
        roster = fl.load_roster()
        reg = fl.signal_registry(br.BASE_WEIGHTS, {"trend": 1.36}, [{"signal": "trend", "leanN": 31, "winRateWhenLeaning": 0.58}],
                                 br.COMPANY_SIGNALS, br.LONG_TERM_SIGNALS, br.SWING_SIGNALS, roster)
        by = {r["signal"]: r for r in reg}
        self.assertEqual(set(by), set(br.BASE_WEIGHTS) | set(br.COMPANY_SIGNALS))      # catalyst comes from COMPANY_SIGNALS
        self.assertEqual(reg[0]["signal"], "fundamentals")                               # by base weight
        t = by["trend"]
        self.assertEqual((t["base"], t["learned"], t["scope"], t["horizon"], t["lean"], t["traders"]),
                         (0.18, 1.36, "market / price", "swing", {"n": 31, "winRate": 0.58}, ["VITO"]))
        self.assertEqual((by["management"]["scope"], by["management"]["horizon"], by["management"]["traders"]),
                         ("company", "long-term", ["VANCE", "VIO"]))
        self.assertEqual(by["credit"]["traders"], ["VAN", "VON"])
        self.assertTrue(all(r["source"] for r in reg) and all(k in fl.SOURCES for k in by))   # no signal without a source line


class FloorFile(unittest.TestCase):
    def test_doc_and_write_on_change(self):
        state = {"bankroll": 115000.0, "trades": [T("a", "closed", 50.0), T("b", "open", notional=1200.0)]}
        doc = fl.floor_doc(state, lambda t: t["pl"], lambda t: t["notional"], [{"signal": "trend"}], fl.load_roster(),
                           {"owner": "VERA"}, "2026-12-24T15:00:00Z")
        val = doc["members"][0]
        self.assertEqual((val["id"], val["status"], val["score"]["realizedPnl"], val["score"]["openAtCost"]), ("VAL", "trading", 50.0, 1200.0))
        self.assertTrue(all(m["status"].startswith("switched off - ") and m["score"] is None and "money" not in m for m in doc["members"][1:]))
        self.assertEqual((doc["floor"]["trades"], doc["deskOrphans"], doc["limits"], doc["build"]), (2, [], {"owner": "VERA"}, "z360"))
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "floor" / "floor.json"
            self.assertTrue(fl.write(doc, p))
            self.assertFalse(fl.write(dict(doc, asOf="2026-12-24T16:00:00Z"), p))      # only the time moved: not rewritten
            self.assertTrue(fl.write(dict(doc, bankroll=1.0), p))
            self.assertEqual(json.loads(p.read_text())["bankroll"], 1.0)
        odd = fl.floor_doc({"trades": [T("x", "open", desk="ZED")]}, lambda t: 0, None, [], fl.load_roster(), None, "t")
        self.assertEqual(odd["deskOrphans"], ["ZED"])                                    # a desk not on the roster is named

    def test_runner_opens_trades_on_vals_desk_and_writes_the_file(self):
        src = (ROOT / "pipeline" / "bot_runner.py").read_text()
        self.assertIn('"desk": fl.DEFAULT_DESK,', src)
        self.assertEqual(src.count("    write_floor(state)"), 3)                         # both journal writes, and the other traders' closing marks (z360)
        for wf in ("bot-runner.yml", "bot-actions.yml"):
            self.assertIn("git add -A data/floor", (ROOT / ".github" / "workflows" / wf).read_text())

    def test_every_journal_commit_stages_the_floor_file(self):
        """z294 (live check #954): the 30-minute loop (pipeline/bot_loop.sh) committed the journal without
        data/floor/floor.json - z291 staged it in the two workflows only. Every place that runs the runner and stages the
        journal stages the floor file as often (each commit and each merge-conflict path)."""
        import re
        places = sorted(ROOT.glob(".github/workflows/*.yml")) + sorted(ROOT.glob("pipeline/*.sh"))
        runs = [p for p in places if re.search(r"^(?!\s*#).*\bpipeline/bot_runner\.py\b", p.read_text(), re.M)]
        self.assertTrue({"bot-runner.yml", "bot-actions.yml", "bot_loop.sh"} <= {p.name for p in runs}, runs)
        for p in runs:
            live = [ln for ln in p.read_text().splitlines() if not ln.lstrip().startswith("#")]
            journal = sum("git add -A data/bot_training_data.json" in ln for ln in live)
            floor = sum("git add -A data/floor" in ln for ln in live)
            self.assertGreater(journal, 0, p.name)
            self.assertEqual(floor, journal, f"{p.name}: the journal is staged {journal}x, the floor file {floor}x")


class Limits(unittest.TestCase):
    def test_file_equals_the_code_defaults(self):
        """The file holds exactly the numbers in the code - so z291 changes no limit."""
        import re
        src = (ROOT / "pipeline" / "risk_book.py").read_text()
        code = {m.group(1): float(m.group(2)) for m in re.finditer(r'_envf\("(RUNNER_RISK_\w+)",\s*([0-9.e+-]+)\)', src)}
        d = json.loads((ROOT / "config" / "risk_limits.json").read_text())
        fil = {k: float(v["value"]) for k, v in d["limits"].items()}
        self.assertEqual(fil, code)
        self.assertEqual([tuple(x) for x in d["DD_STEPS"]], [(0.04, 1.0), (0.08, 0.7), (0.12, 0.5), (9.99, 0.35)])
        self.assertIn("VERA", d["owner"])

    def test_order_variable_file_default(self):
        with tempfile.TemporaryDirectory() as dd:
            f = Path(dd) / "limits.json"
            f.write_text(json.dumps({"limits": {"RUNNER_RISK_SECTOR_CAP": {"value": 12}, "RUNNER_RISK_CLUSTER_MAX": {"value": 3}},
                                     "DD_STEPS": [[0.05, 1.0], [0.10, 0.6], [9.99, 0.3]]}))
            saved = {k: os.environ.get(k) for k in ("RUNNER_RISK_LIMITS_FILE", "RUNNER_RISK_CLUSTER_MAX")}
            try:
                os.environ["RUNNER_RISK_LIMITS_FILE"] = str(f)
                os.environ["RUNNER_RISK_CLUSTER_MAX"] = "4"                                  # a Variable beats the file
                m = importlib.reload(rb)
                self.assertEqual((m.SECTOR_CAP, m.CLUSTER_MAX, m.DAY_HALT, m.DD_STEPS), (0.12, 4, 0.02, ((0.05, 1.0), (0.10, 0.6), (9.99, 0.3))))
                f.write_text("{not json")                                                     # unreadable: the code's numbers
                os.environ.pop("RUNNER_RISK_CLUSTER_MAX")
                m = importlib.reload(rb)
                self.assertEqual((m.SECTOR_CAP, m.CLUSTER_MAX, m.DD_STEPS[0]), (0.15, 2, (0.04, 1.0)))
                f.write_text(json.dumps({"limits": {}, "DD_STEPS": [[0.10, 1.0], [0.05, 0.5]]}))   # steps out of order: ignored
                self.assertEqual(importlib.reload(rb).DD_STEPS[0], (0.04, 1.0))
            finally:
                for k, v in saved.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v
                importlib.reload(rb)
        self.assertEqual((rb.SECTOR_CAP, rb.CLUSTER_MAX), (0.15, 2))                    # back to the shipped file


if __name__ == "__main__":
    unittest.main()
