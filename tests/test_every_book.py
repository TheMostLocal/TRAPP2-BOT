# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_every_book.py
#  z367 - every book is open to VAL's search too (owner 12-30 1414 ET), her rules are what they were, and the histories of 2,200
#  names are read eight at a time without changing what she sees.
#  Run: python -m unittest discover -s tests
# ============================================================
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

os.environ.setdefault("RUNNER_DRY_RUN", "1")
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "pipeline"), str(ROOT / "tests")]
import bot_runner as br  # noqa: E402
import floor_pass as fp  # noqa: E402


class EveryBook(unittest.TestCase):
    def test_all_seven_are_searched_and_every_book_has_its_histories(self):
        books = [u.split("TheMostLocal/")[1].split("/")[0] for u in br.UNIVERSE_SOURCES]
        self.assertEqual(books, ["TRAPP2", "TRAPP2-2", "TRAPP2-1", "TRAPP2-3", "TRAPP2-4", "TRAPP2-5", "TRAPP2-6"])          # in the order they were read before: a name in two books keeps the row it had
        self.assertEqual(br.PRICE_ONLY_SOURCES, [])
        self.assertEqual(set(br.HISTORY_BASE), set(books))

    def test_a_foreign_listing_is_still_never_opened(self):
        for t in ("000660.KS", "GLEN.L", "7203.T", "^GSPC"):
            self.assertFalse(br.session_tradable(t), t)
        self.assertTrue(br.session_tradable("BNKA"))

    def test_the_histories_are_the_same_read_together_or_one_by_one(self):
        rows = {f"T{i:03d}": {"repo": "TRAPP2-4" if i % 2 else "TRAPP2"} for i in range(120)}
        rows["XX"] = {"repo": "TRAPP2-1"}
        docs = {f"{br.HISTORY_BASE[u['repo']]}/{t}.json": [{"date": d, "close": c * (1 + i / 100)} for d, c in fp.closes("2026-12-30", 50.0, n=60)] for i, (t, u) in enumerate(rows.items()) if i % 7}
        seen, lock = [], threading.Lock()

        def answer(req, timeout=None, **k):
            url = req.full_url if hasattr(req, "full_url") else req
            with lock:
                seen.append(url)
            if url not in docs:
                raise urllib.error.HTTPError(url, 404, "no", {}, None)
            return io.BytesIO(json.dumps(docs[url]).encode())
        old = dict(br._HIST)
        try:
            with mock.patch("urllib.request.urlopen", answer):
                br._HIST.clear()
                one = {t: br.load_history_dated(t, u["repo"]) for t, u in rows.items() if u["repo"] != "TRAPP2-1"}
                br._HIST.clear()
                seen.clear()
                br.warm_histories(list(rows.items()))
                self.assertEqual(len(seen), 120)                                                      # each once, TRAPP2-1's left to its mirror
                self.assertEqual({t: br.load_history_dated(t, u["repo"]) for t, u in rows.items() if u["repo"] != "TRAPP2-1"}, one)
                self.assertEqual(len(seen), 120)
        finally:
            br._HIST.clear()
            br._HIST.update(old)

    def test_a_whole_pass_searches_the_fourth_book(self):
        with tempfile.TemporaryDirectory() as d:
            out = fp.run_pass(fp.tree(Path(d) / "x"), fp.world())
        self.assertIn("(9 scannable, 0 price-only", out)


if __name__ == "__main__":
    unittest.main()
