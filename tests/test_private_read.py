# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_private_read.py
#  z239 - SR-TOP: XTRAPP and TRAPP2-PORT are key-only. The runner's fetch_json reads them through the GitHub API with
#  PRIVATE_READ_TOKEN when it is set (the research read: XTRAPP's articles + lexicon), and the token goes nowhere else:
#  not to raw.githubusercontent.com, not for TRAPP2-BOT (Bets is public), not to another host, never on a command line.
# ============================================================
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import bot_runner as br  # noqa: E402

RAW = "https://raw.githubusercontent.com/TheMostLocal"
TOK = "github_pat_TEST_ONLY_not_a_real_token"


def _auth(req):
    return {k.lower(): v for k, v in req.header_items()}.get("authorization")


def test_xtrapp_through_the_api_only_with_the_token(monkeypatch):
    monkeypatch.setenv("PRIVATE_READ_TOKEN", TOK)
    r = br._request(f"{RAW}/XTRAPP/main/data/xtrapp_data.json", {"User-Agent": "t"})
    assert r.full_url == "https://api.github.com/repos/TheMostLocal/XTRAPP/contents/data/xtrapp_data.json?ref=main"
    assert _auth(r) == f"Bearer {TOK}"
    assert {k.lower(): v for k, v in r.header_items()}["accept"] == "application/vnd.github.raw"
    r = br._request(f"{RAW}/TRAPP2-PORT/main/data/portfolio_data.json", {"User-Agent": "t"})
    assert r.full_url.endswith("/TRAPP2-PORT/contents/data/portfolio_data.json?ref=main") and _auth(r)
    for url in (f"{RAW}/TRAPP2-BOT/main/data/bot_training_data.json", f"{RAW}/TRAPP2-ANALYTICS/main/data/news/latest.json",
                "https://raw.githubusercontent.com.evil.example/TheMostLocal/XTRAPP/main/x.json",
                "https://example.com/TheMostLocal/XTRAPP/main/data/xtrapp_data.json"):
        r = br._request(url, {"User-Agent": "t"})
        assert r.full_url == url and _auth(r) is None, url
    monkeypatch.delenv("PRIVATE_READ_TOKEN")
    r = br._request(f"{RAW}/XTRAPP/main/data/xtrapp_data.json", {"User-Agent": "t"})
    assert r.full_url.startswith(RAW) and _auth(r) is None


def test_fetch_json_uses_it_and_the_research_read_is_xtrapp():
    src = (ROOT / "pipeline" / "bot_runner.py").read_text()
    body = src[src.index("def fetch_json(url, timeout=45):"):]
    body = body[:body.index("\ndef ", 10)]
    assert "_request(url, " in body and "urllib.request.Request(url" not in body
    alt = (ROOT / "pipeline" / "alt_research.py").read_text()
    assert "/XTRAPP/main/data/xtrapp_data.json" in alt               # if this read moves, move the token with it


def test_the_secret_rides_only_on_the_runner_steps():
    want = {("bot-runner.yml", "Run the bot"), ("bot_loop.yml", "Runner passes every 30 min (:05 / :35 ET)")}
    got = set()
    for f in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        doc = yaml.safe_load(f.read_text())
        for job in (doc.get("jobs") or {}).values():
            assert "PRIVATE_READ_TOKEN" not in str(job.get("env") or {}), f.name
            for st in job.get("steps") or []:
                if "PRIVATE_READ_TOKEN" in str(st.get("env") or {}):
                    assert st["env"]["PRIVATE_READ_TOKEN"] == "${{ secrets.PRIVATE_READ_TOKEN }}"
                    got.add((f.name, st.get("name")))
                assert "PRIVATE_READ_TOKEN" not in str(st.get("run") or "")
    assert got == want, got ^ want
