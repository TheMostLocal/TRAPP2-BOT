# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_web_context.py
#  z290: the Business Web on every trade, as context (TRAPP2-ANALYTICS data/web/context.json). A trade records
#  webAtEntry (the company's row + the file's as-of; {} = nothing on file; None = the file wasn't read / the record is
#  off); nothing in the bot's decisions reads it; learning_rollups grades it on closed trades (state["webScores"]).
#  Run: python -m unittest discover -s tests
# ============================================================
import inspect
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ.setdefault("RUNNER_DRY_RUN", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
import bot_runner as br  # noqa: E402

TODAY = datetime.now(timezone.utc).strftime("%Y-%m-%d")
CTX = {"NVDA": {"links": 10, "loops": 6, "n5": 2, "sum5": 14.1, "cust": ["Customer A", None, 12.0], "china": 9.1, "taiwan": 19.6,
                "etfPct": 2.4, "chains": 12},
       "WMT": {"d13": 1, "d13new": ["New Activist LP", "2026-12-10", 6.1], "namedBy": 2},
       "KLAC": {"china": 34.5, "taiwan": 24.7, "etfPct": 6.2}}


class Base(unittest.TestCase):
    def setUp(self):
        self.saved = (dict(br._WEBCTX), br.WEB_CONTEXT_ON, br.fetch_json)

    def tearDown(self):
        br._WEBCTX.clear()
        br._WEBCTX.update(self.saved[0])
        br.WEB_CONTEXT_ON = self.saved[1]
        br.fetch_json = self.saved[2]

    def load(self, doc=None, on=True):
        br.WEB_CONTEXT_ON = on
        br._WEBCTX.clear()
        br._WEBCTX.update({"loaded": False, "ok": False, "ctx": {}, "asOf": None, "stale": True})
        d = {"asOf": TODAY + "T14:00:00Z", "build": "z290", "ctx": CTX} if doc is None else doc
        br.fetch_json = lambda url, timeout=45: d
        return br.load_web_context()


class Card(Base):
    def test_row_as_of_and_nothing_on_file(self):
        w = self.load()
        self.assertTrue(w["ok"] and not w["stale"])
        c = br.web_card("nvda")
        self.assertEqual((c["loops"], c["china"], c["cust"], c["asOf"]), (6, 9.1, ["Customer A", None, 12.0], TODAY + "T14:00:00Z"))
        self.assertNotIn("stale", c)
        self.assertEqual(br.web_card("ZZZZ"), {"asOf": TODAY + "T14:00:00Z"})        # read, nothing on the name: still graded
        c["loops"] = 99
        self.assertEqual(br.web_card("NVDA")["loops"], 6)                            # a copy - the trade can't change the file

    def test_missing_off_and_stale(self):
        self.load(doc={})
        self.assertIsNone(br.web_card("NVDA"))                                       # not read: nothing recorded
        self.load(doc={"ctx": CTX})                                                   # no as-of: not trusted
        self.assertIsNone(br.web_card("NVDA"))
        self.load(on=False)
        self.assertIsNone(br.web_card("NVDA"))
        old = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%dT00:00:00Z")
        self.load(doc={"asOf": old, "ctx": CTX})
        self.assertTrue(br.web_card("NVDA")["stale"])


class ContextOnly(unittest.TestCase):
    def test_no_decision_reads_it(self):
        """Only the loader, the card, the trade record, the grades and their log touch the web context - no scoring,
        sizing, gate or exit function reads webAtEntry, web_card or _WEBCTX (§1d unchanged)."""
        import ast
        tree = ast.parse(inspect.getsource(br))
        users = set()
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            body = fn.body[1:] if (fn.body and isinstance(fn.body[0], ast.Expr) and isinstance(getattr(fn.body[0], "value", None), ast.Constant)) else fn.body
            for node in ast.walk(ast.Module(body=body, type_ignores=[])):
                hit = (isinstance(node, ast.Constant) and node.value == "webAtEntry") or \
                      (isinstance(node, ast.Name) and node.id in ("_WEBCTX", "web_card", "load_web_context", "WEB_CONDITIONS")) or \
                      (isinstance(node, ast.Attribute) and node.attr in ("web_card", "load_web_context"))
                if hit:
                    users.add(fn.name)
                    break
        allowed = {"web_card", "load_web_context", "web_scores", "log_learning"}
        extra = users - allowed
        # the two places outside those: where a trade is opened (the record) and the pass's loader block
        src = inspect.getsource(br)
        opener = [f.name for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and '"webAtEntry": web_card(' in ast.get_source_segment(src, f)]
        loader = [f.name for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and "load_web_context()                              # z290" in ast.get_source_segment(src, f)]
        self.assertEqual(len(opener), 1, opener)
        self.assertEqual(len(loader), 1, loader)
        self.assertEqual(sorted(extra), sorted(set(opener) | set(loader)), extra)
        seg = ast.get_source_segment(src, next(f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and f.name == opener[0]))
        self.assertEqual(seg.count("web_card("), 1)                                   # in the trade record, nowhere else there
        self.assertNotIn("webAtEntry\"]", seg.replace('"webAtEntry": web_card(', ""))


def _trade(tid, pl, ctx, direction="long"):
    return {"id": tid, "status": "closed", "direction": direction, "entryPrice": 100.0, "exitPrice": 100.0 + pl, "shares": 1,
            "pnl": pl, "returnPct": pl, "realizedPnl": pl, "webAtEntry": ctx}


class Grades(unittest.TestCase):
    def test_split_by_condition(self):
        tr = [_trade("a", 10, {"loops": 2, "china": 25.0}), _trade("b", -5, {"loops": 1}), _trade("c", 4, {"china": 30.0}),
              _trade("d", -2, {}), _trade("e", 3, None), {"id": "f", "status": "open", "webAtEntry": {"loops": 3}}]
        state = {"trades": tr}
        orig = br._trade_pl
        br._trade_pl = lambda t: float(t.get("pnl") or 0)
        try:
            ws = br.web_scores(state)
        finally:
            br._trade_pl = orig
        self.assertEqual(ws["closedWithContext"], 4)                                 # 'e' has none recorded, 'f' is open
        by = {r["condition"]: r for r in ws["conditions"]}
        self.assertEqual(sorted(by), ["china20", "loop"])                            # conditions nobody met are left out
        self.assertEqual((by["loop"]["with"]["trades"], by["loop"]["with"]["winRate"], by["loop"]["with"]["totalPnl"]), (2, 0.5, 5.0))
        self.assertEqual((by["loop"]["without"]["trades"], by["loop"]["without"]["winRate"]), (2, 0.5))
        self.assertEqual((by["china20"]["with"]["trades"], by["china20"]["with"]["winRate"]), (2, 1.0))
        self.assertFalse(by["loop"]["enough"])                                       # 2 a side: too few to say

    def test_rollups_keep_it_in_the_journal(self):
        state = {"trades": [], "learnedWeights": {}}
        br.learning_rollups(state)
        self.assertEqual(state["webScores"], {"closedWithContext": 0, "conditions": []})


if __name__ == "__main__":
    unittest.main()
