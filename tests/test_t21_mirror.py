# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_t21_mirror.py
#  z210 - TRAPP2-1 from its mirror: the URL rule (shared vectors with the runner's mirror.py and the app's mirror.js),
#  mirror-first with GitHub as the fallback, no credentials sent, gzip, the per-job cache, and the three readers
#  (bot_runner.fetch_json, market_tape._get, bot_equity_snapshot.fetch_json) routing TRAPP2-1 - and only TRAPP2-1.
#  z211: + the market read when TRAPP2-1's history is behind TRAPP2's (market_tape.load_histories).
# ============================================================
import gzip
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

os.environ.setdefault("RUNNER_DRY_RUN", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
import t21_mirror as t21  # noqa: E402

M = "https://gixshznhazbnsnwzmyrr.supabase.co/storage/v1/object/public/mirror/TRAPP2-1/main/"
G = "https://raw.githubusercontent.com/TheMostLocal/TRAPP2-1/main/"
VECTORS = {"data/history/^GSPC.json": "data/history/(5E)GSPC.json", "data/fx/rates.json": "data/fx/rates.json",
           "data/history/DX=F.json": "data/history/DX=F.json", "data/a (b).json": "data/a(20)(28)b).json",
           "data/é.json": "data/(C3A9).json", "data/x%y?z#w.json": "data/x(25)y(3F)z(23)w.json"}


class _Resp:
    def __init__(self, body, gz=False):
        self._b = gzip.compress(body) if gz else body
        self.headers = {"Content-Encoding": "gzip"} if gz else {}
        self.status = 200

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Net:
    """A fake urlopen: url -> bytes | int (HTTP error) | Exception; records every request."""

    def __init__(self, table, gz=()):
        self.table, self.gz, self.seen = table, set(gz), []

    def __call__(self, req, timeout=None):
        url = req.full_url
        self.seen.append((url, dict(req.header_items())))
        v = self.table.get(url, 404)
        if isinstance(v, Exception):
            raise v
        if isinstance(v, int):
            raise urllib.error.HTTPError(url, v, "x", {}, io.BytesIO(b"{}"))
        return _Resp(v, url in self.gz)


class Base(unittest.TestCase):
    def setUp(self):
        self._open = urllib.request.urlopen
        self.tmp = tempfile.mkdtemp()
        self._env = {k: os.environ.get(k) for k in ("RUNNER_TEMP", "T21_MIRROR")}
        os.environ["RUNNER_TEMP"] = self.tmp
        os.environ.pop("T21_MIRROR", None)
        for k in t21.STATS:
            t21.STATS[k] = 0

    def tearDown(self):
        urllib.request.urlopen = self._open
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def net(self, table, gz=()):
        n = Net(table, gz)
        urllib.request.urlopen = n
        return n


class Rule(Base):
    def test_vectors(self):
        for a, b in VECTORS.items():
            self.assertEqual(t21.mirror_key(a), b)

    def test_candidates(self):
        self.assertEqual(t21.candidates(G + "data/fx/rates.json"), [M + "data/fx/rates.json", G + "data/fx/rates.json"])
        self.assertEqual(t21.candidates(G + "data/history/^GSPC.json")[0], M + "data/history/(5E)GSPC.json")
        self.assertEqual(t21.candidates(G + "data/history/%5EGSPC.json")[0], M + "data/history/(5E)GSPC.json")
        self.assertEqual(t21.candidates("https://raw.githubusercontent.com/X/TRAPP2-1/refs/heads/main/data/a.json?t=5")[0],
                         M + "data/a.json")
        for u in ("https://raw.githubusercontent.com/TheMostLocal/TRAPP2/main/data/master.json",
                  "https://raw.githubusercontent.com/TheMostLocal/TRAPP2-10/main/data/x.json",
                  "https://api.github.com/repos/TheMostLocal/TRAPP2-1/contents/data"):
            self.assertFalse(t21.handles(u), u)
            self.assertEqual(t21.candidates(u), [u])
        os.environ["T21_MIRROR"] = "off"
        self.assertEqual(t21.candidates(G + "data/fx/rates.json"), [G + "data/fx/rates.json"])
        os.environ["T21_MIRROR"] = "https://pub-1.r2.dev/"
        self.assertEqual(t21.candidates(G + "data/fx/rates.json")[0], "https://pub-1.r2.dev/TRAPP2-1/main/data/fx/rates.json")


class Fetch(Base):
    def test_mirror_first(self):
        n = self.net({M + "data/fx/rates.json": b'{"EUR":1.1}', G + "data/fx/rates.json": b'{"EUR":9}'})
        self.assertEqual(t21.fetch_json(G + "data/fx/rates.json"), {"EUR": 1.1})
        self.assertEqual([u for u, _ in n.seen], [M + "data/fx/rates.json"])
        self.assertNotIn("Authorization", dict(n.seen[0][1]))

    def test_github_fallback_and_missing(self):
        logs = []
        self.net({M + "data/macro/quad.json": 400, G + "data/macro/quad.json": b'{"current":"Q2"}'})
        self.assertEqual(t21.fetch_json(G + "data/macro/quad.json", log=logs.append), {"current": "Q2"})
        self.net({M + "data/a.json": urllib.error.URLError("down"), G + "data/a.json": 404})
        self.assertIsNone(t21.fetch_json(G + "data/a.json", log=logs.append))
        self.assertEqual(logs, [])                                     # mirror miss + GitHub 404: quiet, as before
        self.net({G + "data/b.json": 500})
        self.assertIsNone(t21.fetch_json(G + "data/b.json", log=logs.append))
        self.assertEqual(len(logs), 1)                                 # a GitHub 500 is logged
        self.assertEqual((t21.STATS["github"], t21.STATS["missing"]), (1, 2))

    def test_gzip_and_cache(self):
        h, fx = G + "data/history/SPY.json", G + "data/fx/rates.json"
        n = self.net({M + "data/history/SPY.json": b'[[1,2]]', M + "data/fx/rates.json": b'{"x":1}'}, gz=[M + "data/history/SPY.json"])
        self.assertEqual(t21.fetch_json(h), [[1, 2]])
        self.assertEqual(t21.fetch_json(h), [[1, 2]])                  # second read: this job's cache
        t21.fetch_json(fx)
        t21.fetch_json(fx)                                             # FX: never cached
        self.assertEqual([u for u, _ in n.seen], [M + "data/history/SPY.json", M + "data/fx/rates.json", M + "data/fx/rates.json"])
        self.assertEqual(t21.STATS["cached"], 1)
        self.assertEqual(t21.ttl(G + "data/macro/quad.json"), 0)
        self.assertEqual(t21.ttl(G + "data/macro/DGS10.json"), 3600)


class Readers(Base):
    @staticmethod
    def fresh(name):
        """A private copy of a pipeline module - other test files replace br.fetch_json / mt._get for their own cases."""
        import importlib.util
        spec = importlib.util.spec_from_file_location(f"{name}_z210", Path(__file__).resolve().parent.parent / "pipeline" / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_three_readers_route_trapp2_1_only(self):
        br, mt, bes = self.fresh("bot_runner"), self.fresh("market_tape"), self.fresh("bot_equity_snapshot")
        n = self.net({M + "data/fx/rates.json": b'{"EUR":1.1}', M + "data/history/^VIX.json": 400,
                      M + "data/history/(5E)VIX.json": b'[[3]]',
                      "https://raw.githubusercontent.com/TheMostLocal/TRAPP2/main/data/master.json": b'{"rows":[]}'})
        self.assertEqual(br.fetch_json(br.FX_URL), {"EUR": 1.1})
        self.assertEqual(mt._get(mt.HIST.format("^VIX")), [[3]])
        self.assertEqual(bes.fetch_json(bes.FX_URL), {"EUR": 1.1})
        self.assertEqual(br.fetch_json("https://raw.githubusercontent.com/TheMostLocal/TRAPP2/main/data/master.json"), {"rows": []})
        urls = [u for u, _ in n.seen]
        self.assertNotIn(G + "data/fx/rates.json", urls)               # the mirror answered - GitHub never asked
        self.assertIn("https://raw.githubusercontent.com/TheMostLocal/TRAPP2/main/data/master.json", urls)
        self.assertFalse(any("supabase.co" in u and "TRAPP2/main" in u for u in urls))   # other books: GitHub only


class TapeBehind(unittest.TestCase):
    """z211: TRAPP2-1's history comes from the owner's computer - when it is behind TRAPP2's (the runner was off), the
    market read takes TRAPP2's SPY / HYG and leaves VIX out (kept in step with TRAPP2-QUANT quant/tape.py)."""

    def test_behind_level_ahead(self):
        import market_tape as mt
        ds = [f"2026-{m:02d}-{d:02d}" for m in range(1, 12) for d in range(1, 29)][:280]

        def fetch_for(t21_last, t2_last):
            def fetch(url):
                if "/TRAPP2-1/" in url:
                    return [{"date": d, "close": 500.0, "volume": 8e7} for d in ds if d <= t21_last]
                if "/TRAPP2/" in url:
                    return [{"date": d, "close": 600.0, "volume": 8e7} for d in ds if d <= t2_last]
                return None
            return fetch
        H = mt.load_histories(fetch_for(ds[-6], ds[-1]))
        self.assertEqual(H["src"], {"spy": "TRAPP2 SPY", "hyg": "TRAPP2 HYG", "spx": "SPY (TRAPP2)", "vix": "none (TRAPP2-1 behind)"})
        self.assertEqual((H["spx"][0][-1], H["spx"][1][-1], H["vix"]), (ds[-1], 600.0, ([], [], [])))
        self.assertNotIn("src", mt.load_histories(fetch_for(ds[-1], ds[-1])))
        self.assertNotIn("src", mt.load_histories(fetch_for(ds[-1], ds[-6])))


if __name__ == "__main__":
    unittest.main()
