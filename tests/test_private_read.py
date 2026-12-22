# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_private_read.py
#  z239 - SR-TOP: XTRAPP and TRAPP2-PORT are key-only. The runner's fetch_json reads them through the GitHub API with
#  PRIVATE_READ_TOKEN when it is set (the research read: XTRAPP's articles + lexicon), and the token goes nowhere else:
#  not to raw.githubusercontent.com, not for TRAPP2-BOT (Bets is public), not to another host, never on a command line.
#  unittest (the Tests workflow runs `python -m unittest discover -s tests`; no PyYAML there - the workflows are read
#  as text).
# ============================================================
import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import bot_runner as br  # noqa: E402

RAW = "https://raw.githubusercontent.com/TheMostLocal"
TOK = "github_pat_TEST_ONLY_not_a_real_token"


def _auth(req):
    return {k.lower(): v for k, v in req.header_items()}.get("authorization")


class PrivateRead(unittest.TestCase):
    def test_xtrapp_through_the_api_only_with_the_token(self):
        with mock.patch.dict(os.environ, {"PRIVATE_READ_TOKEN": TOK}):
            r = br._request(f"{RAW}/XTRAPP/main/data/xtrapp_data.json", {"User-Agent": "t"})
            self.assertEqual(r.full_url, "https://api.github.com/repos/TheMostLocal/XTRAPP/contents/data/xtrapp_data.json?ref=main")
            self.assertEqual(_auth(r), f"Bearer {TOK}")
            self.assertEqual({k.lower(): v for k, v in r.header_items()}["accept"], "application/vnd.github.raw")
            r = br._request(f"{RAW}/TRAPP2-PORT/main/data/portfolio_data.json", {"User-Agent": "t"})
            self.assertTrue(r.full_url.endswith("/TRAPP2-PORT/contents/data/portfolio_data.json?ref=main") and _auth(r))
            for url in (f"{RAW}/TRAPP2-BOT/main/data/bot_training_data.json", f"{RAW}/TRAPP2-ANALYTICS/main/data/news/latest.json",
                        "https://raw.githubusercontent.com.evil.example/TheMostLocal/XTRAPP/main/x.json",
                        "https://example.com/TheMostLocal/XTRAPP/main/data/xtrapp_data.json"):
                r = br._request(url, {"User-Agent": "t"})
                self.assertEqual(r.full_url, url)
                self.assertIsNone(_auth(r), url)
        with mock.patch.dict(os.environ, {"PRIVATE_READ_TOKEN": ""}):
            r = br._request(f"{RAW}/XTRAPP/main/data/xtrapp_data.json", {"User-Agent": "t"})
            self.assertTrue(r.full_url.startswith(RAW))
            self.assertIsNone(_auth(r))

    def test_fetch_json_uses_it_and_the_research_read_is_xtrapp(self):
        src = (ROOT / "pipeline" / "bot_runner.py").read_text()
        body = src[src.index("def fetch_json(url, timeout=45):"):]
        body = body[:body.index("\ndef ", 10)]
        self.assertIn("_request(url, ", body)
        self.assertNotIn("urllib.request.Request(url", body)
        self.assertIn("/XTRAPP/main/data/xtrapp_data.json", (ROOT / "pipeline" / "alt_research.py").read_text())

    def test_the_secret_rides_only_on_the_runner_steps(self):
        want = {("bot-runner.yml", "Run the bot"), ("bot_loop.yml", "Runner passes every 30 min (:05 / :35 ET)")}
        got = set()
        for f in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
            name = None
            for line in f.read_text().splitlines():
                m = re.match(r"^\s+- name:\s*(.+?)\s*$", line)
                if m:
                    name = m.group(1)
                if "PRIVATE_READ_TOKEN" in line and not line.lstrip().startswith("#"):
                    self.assertRegex(line, r"^\s{10}PRIVATE_READ_TOKEN:\s+\$\{\{ secrets\.PRIVATE_READ_TOKEN \}\}\s*$", f"{f.name}: {line}")
                    got.add((f.name, name))
        self.assertEqual(got, want)


if __name__ == "__main__":
    unittest.main()
