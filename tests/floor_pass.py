# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/floor_pass.py
#  z360 - NOT a test: a small made-up market and a way to run the runner's WHOLE pass on it (bot_runner.py as __main__, in a
#  copy of the repo, with a frozen clock and every URL answered from a dict). "Run a job's main() in a test, not only its
#  functions" - z354's crash sat between two functions that each passed. test_floor_traders.py uses it to show that VAL's
#  journal is the same bytes whatever the floor's other traders do.
#  Names, numbers and people here are invented.
# ============================================================
import json
import os
import shutil
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import market_hours as mh  # noqa: E402

RAW = "https://raw.githubusercontent.com/TheMostLocal"
NOW = "2026-12-30T17:05:00Z"          # a Wednesday, 12:05 in New York


def sessions(last, n):
    """The n NYSE sessions up to and including `last` (or the one before it), oldest first."""
    d, out = date.fromisoformat(last), []
    while len(out) < n:
        if mh.day_status(d)[0]:
            out.append(d.isoformat())
        d -= timedelta(days=1)
    return out[::-1]


def back(today, n):
    """The session n sessions before `today`."""
    return sessions(today, n + 1)[0]


def closes(today, end, drift=0.0006, n=320, wiggle=0.004):
    """n daily closes through the session before `today`, drifting to `end`: up and down a little, never flat."""
    days = [d for d in sessions(today, n + 1) if d < today]
    return [(d, round(end * (1 + drift) ** (i - len(days) + 1) * (1 + (wiggle if (len(days) - 1 - i) % 2 else 0)), 4)) for i, d in enumerate(days)]


def row(t, price, at, prev=None, etf=False, **kw):
    """A row of a book's master.json."""
    r = {"ticker": t, "name": f"{t} Holdings, Inc." if not etf else f"{t} fund", "price": str(price), "close": str(price), "closeyest": str(prev or price),
         "changepct": "0.1", "volume": "900000", "volumeavg": "1000000", "currency": "USD", "financialCurrency": "USD", "isetf": str(etf).lower(), "isfund": "false",
         "sector": "", "industry": "", "country": "" if etf else "United States", "asset_class": "Equity", "fetched_at": at}
    r.update(kw)
    return r


def bank_files(shares=50e6, price=40.0, equity=1.6e9, goodwill=1e8, ret=0.15, today="2026-12-30", growth=0.02, eq=None):
    """(fin file, fundamentals row) of a bank that earns `ret` on its tangible book, the book growing `growth` a quarter."""
    eq = eq or [equity / (1 + growth) ** i for i in range(6)]
    ends = ["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30", "2025-06-30"]
    fin = {"balanceQuarterly": [{"date": d, "totalStockholdersEquity": e, "goodwill": goodwill, "intangibleAssets": 0} for d, e in zip(ends, eq)],
           "ttm": {"netIncome": ret * (eq[0] - goodwill), "through": ends[0]}}
    fu = {"end": ends[0], "t": {"eps": ret * (eq[0] - goodwill) / shares}, "use": {"eps": "filed"}, "dil": [shares], "b": {"pref": 0}, "q": []}
    return fin, fu


def tech_row(rev=2e9, growth=0.2, margin=0.2, cash=3e8, end="2026-09-30"):
    return {"end": end, "t": {"rev": rev, "oi": rev * margin, "fcf": cash}, "use": {"rev": "filed"}, "g": {"rev": [growth]}, "q": [], "te": {}}


def world(now=NOW, spy=700.0, spy_now=None, both=False, prices=None, drop=()):
    """{url: document}: SPY and four more funds, a bank (BNKA) and a tech company (TCHA) VINCE would buy, one of each he
    wouldn't (BNKB too dear, TCHB not growing). prices: today's quotes to change; drop: URLs' endings to leave out."""
    today, px = now[:10], {"SPY": spy_now or spy, "QQQ": 500.0, "XLV": 150.0, "XLE": 90.0, "XLU": 60.0, "BNKA": 40.0, "BNKB": 90.0, "TCHA": 100.0, "TCHB": 50.0}
    px.update(prices or {})
    drifts = {"SPY": 0.0004, "QQQ": 0.0008, "XLV": 0.0009, "XLE": 0.0002, "XLU": -0.0004, "BNKA": 0.0002, "BNKB": 0.0002, "TCHA": 0.0003, "TCHB": 0.0001}
    ends = {"SPY": spy, "QQQ": 499.0, "XLV": 149.5, "XLE": 90.1, "XLU": 60.2, "BNKA": 39.8, "BNKB": 89.0, "TCHA": 99.0, "TCHB": 50.3}
    hist = {t: closes(today, ends[t], drifts[t]) for t in ends}
    bank = {"sector": "Financial Services", "industry": "Banks - Regional"}
    tech = {"sector": "Technology", "industry": "Software - Application"}
    R = lambda t, etf=False, **k: row(t, px[t], now, hist[t][-1][1], etf, **k)
    a, fa = bank_files()
    b, fb = bank_files()
    out = {
        f"{RAW}/TRAPP2/main/data/master.json": [R(t, True) for t in ("SPY", "QQQ", "XLV", "XLE", "XLU")],
        f"{RAW}/TRAPP2-2/main/data/master.json": [R("TCHA", marketcap="6000000000", **tech), R("TCHB", marketcap="6000000000", **tech)],
        f"{RAW}/TRAPP2-4/main/data/master.json": [R("BNKA", marketcap="2000000000", **bank), R("BNKB", marketcap="4500000000", **bank)],
        f"{RAW}/TRAPP2-ANALYTICS/main/data/derived/market.json": {"at": now, "date": hist["SPY"][-1][0], "tickers": {
            t: {"px": h[-1][1], "dv20": 5e9 if t in ("SPY", "QQQ") else 5e7, "a63": 1e6} for t, h in hist.items()}},
        f"{RAW}/TRAPP2-ANALYTICS/main/data/derived/fundamentals.json": {"tickers": {"BNKA": fa, "BNKB": fb, "TCHA": tech_row(), "TCHB": tech_row(growth=0.02)}},
        f"{RAW}/TRAPP2-ANALYTICS/main/data/fin/BNKA.json": a, f"{RAW}/TRAPP2-ANALYTICS/main/data/fin/BNKB.json": b,
        f"{RAW}/TRAPP2-ANALYTICS/main/data/sec/TCHA.json": {"k502": [{"name": "Pat Doe", "action": "appointed", "titles": ["CFO"], "filed": back(today, 30), "key": "doe pat"}],
                                                          "k502Seen": {}, "events": [], "insiderTx": []},
        f"{RAW}/TRAPP2-ANALYTICS/main/data/sec/BNKA.json": {"k502": [], "events": [], "insiderTx": []},
        f"{RAW}/TRAPP2-ANALYTICS/main/data/sec/management/index.json": {"asOf": now, "scores": {"TCHA": [61, "steady", 20], "BNKA": [58, "watch", 12]}},
        f"{RAW}/TRAPP2-ANALYTICS/main/data/derived/credit_context.json": {"generatedAt": now, "together": {"banksWeak": both, "fedWeak": both, "both": both}},
    }
    for t, h in hist.items():
        book = "TRAPP2-4" if t.startswith("BNK") else "TRAPP2-2" if t.startswith("TCH") else "TRAPP2"
        out[f"{RAW}/{book}/main/data/history/{t}.json"] = [{"date": d, "close": c, "volume": 1} for d, c in h]
        if t == "SPY":
            out[f"{RAW}/TRAPP2-1/main/data/history/SPY.json"] = [{"date": d, "close": c, "volume": 1} for d, c in h]
    return {u: v for u, v in out.items() if not any(u.endswith(x) for x in drop)}


def yahoo(t, price, now=NOW, volume=4e6):
    """{url: Yahoo's chart answer} for one symbol: five daily bars and the live quote."""
    from datetime import datetime, timezone
    at = datetime.fromisoformat(now.replace("Z", "+00:00"))
    bars = [datetime.fromisoformat(d + "T14:30:00+00:00") for d in sessions(now[:10], 5)]
    return {f"https://query1.finance.yahoo.com/v8/finance/chart/{t}": {"chart": {"result": [{
        "meta": {"regularMarketPrice": price, "regularMarketTime": int(at.timestamp()) - 60, "currency": "USD", "instrumentType": "ETF", "longName": f"{t} fund"},
        "timestamp": [int(b.astimezone(timezone.utc).timestamp()) for b in bars], "indicators": {"quote": [{"close": [price] * 5, "volume": [volume] * 5}]}}]}}}


CHILD = r'''
import datetime as _dt, io, json, os, runpy, sys, time, urllib.error, urllib.request
work, now = sys.argv[1], sys.argv[2]
FILES = json.load(open(work + "/world.json"))
base = _dt.datetime.fromisoformat(now.replace("Z", "+00:00"))
class Frozen(_dt.datetime):
    @classmethod
    def now(cls, tz=None):
        x = base.astimezone(tz) if tz else base.replace(tzinfo=None)
        return cls(x.year, x.month, x.day, x.hour, x.minute, x.second, x.microsecond, tzinfo=x.tzinfo)
    @classmethod
    def utcnow(cls):
        return cls.now(_dt.timezone.utc).replace(tzinfo=None)
_dt.datetime = Frozen
time.time = lambda: base.timestamp()
time.sleep = lambda s: None
class Resp(io.BytesIO):
    status, headers = 200, {}
def answer(req, timeout=None, **k):
    url = req.full_url if hasattr(req, "full_url") else req
    if url.split("?")[0] not in FILES:
        raise urllib.error.HTTPError(url, 404, "not in this market", {}, None)
    return Resp(json.dumps(FILES[url.split("?")[0]]).encode())
urllib.request.urlopen = answer
os.chdir(work)
sys.path.insert(0, work + "/pipeline")
sys.argv = ["bot_runner.py"]
runpy.run_path(work + "/pipeline/bot_runner.py", run_name="__main__")
'''


def tree(folder, journal=None, on=()):
    """A copy of the repo's code and config in `folder`, a journal, and the traders in `on` switched on - in the copy."""
    folder = Path(folder)
    for d in ("pipeline", "config"):
        shutil.copytree(ROOT / d, folder / d, ignore=shutil.ignore_patterns("__pycache__"))
    (folder / "data").mkdir()
    (folder / "data" / "bot_training_data.json").write_text(json.dumps(journal or {
        "schema": "valuatio-bot-training/v1", "bankroll": 100000.0, "startingBankroll": 100000.0, "trades": [], "openPositions": [], "equityCurve": [], "learnedWeights": {}},
        separators=(",", ":")))                              # as the runner writes it: a pass that changes nothing leaves the same bytes
    switch(folder, on)
    return folder


def switch(folder, on):
    p = Path(folder) / "config" / "floor" / "roster.json"
    d = json.loads(p.read_text())
    for m in d["members"]:
        m["trading"] = m["id"] == "VAL" or m["id"] in on
    p.write_text(json.dumps(d))


def run_pass(folder, files, now=NOW, **env):
    """One whole pass in a process of its own -> what it printed. A crash fails the test that called it."""
    folder = Path(folder)
    (folder / "world.json").write_text(json.dumps(files))
    e = {k: v for k, v in os.environ.items() if not k.startswith(("RUNNER_", "SUPABASE_", "GITHUB_", "PRIVATE_"))}
    e.update(RUNNER_NOW_UTC=now, RUNNER_TEMP=str(folder / "tmp"), VALUATIO_OWNER="TheMostLocal", PYTHONDONTWRITEBYTECODE="1", **env)
    r = subprocess.run([sys.executable, "-c", CHILD, str(folder), now], env=e, capture_output=True, text=True, timeout=240)
    if r.returncode:
        raise AssertionError(f"the pass ended with {r.returncode}\n{r.stdout[-3000:]}\n{r.stderr[-3000:]}")
    return r.stdout


def books(folder):
    return {p.stem: json.loads(p.read_text()) for p in sorted((Path(folder) / "data" / "floor" / "books").glob("*.json"))}


def minutes(folder, who=None):
    out = [json.loads(ln) for p in sorted((Path(folder) / "data" / "floor" / "minutes").glob("*.jsonl")) for ln in p.read_text().splitlines()]
    return [r for r in out if who is None or r["who"] == who]
