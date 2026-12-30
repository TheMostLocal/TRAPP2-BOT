# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/floor_scene.py
#  z366 - NOT a test: a made-up market a trader of the floor can look at without the runner - rows of a book, files by their
#  path, daily closes - for test_vance.py, test_vito.py and the others. Companies and people here are invented.
# ============================================================
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "pipeline"), str(ROOT / "tests")]
import floor_book as fb  # noqa: E402
import floor_pass as fp  # noqa: E402
import floor_traders as ft  # noqa: E402

DAY = "2026-12-30"
RULES, WRONG = ft.load_mandates()


def rules(trader, **change):
    """The trader's own rules from the file, with a test's changes."""
    return dict(RULES[trader], **change)


def realized(pos, px):
    side = -1 if pos.get("direction") == "short" else 1
    return round(side * (px - pos["entryPrice"]) * pos["shares"] - (pos.get("fees") or 0) - px * pos["shares"] * 0.0005, 2)


def line(end, n=300, drift=0.0, day=DAY, wiggle=0.004):
    """n daily closes through the session before `day`, ending at `end`."""
    return fp.closes(day, end, drift, n, wiggle)


def path(*legs, day=DAY, n=300):
    """Daily closes through the session before `day` that pass through prices: legs = (sessions ago, price), oldest first; flat before
    the first one, with a small wiggle so no close repeats."""
    days = [d for d in fp.sessions(day, n + 1) if d < day]
    pts = [(len(days) + 1, legs[0][1])] + sorted(legs, key=lambda x: -x[0])
    out = []
    for i, d in enumerate(days):
        k = len(days) - i                                    # sessions ago: 1 = the last one
        a = [p for p in pts if p[0] >= k][-1]
        b = next((p for p in pts if p[0] < k), a)
        f = (a[0] - k) / (a[0] - b[0]) if a[0] != b[0] else 0
        out.append((d, round((a[1] + (b[1] - a[1]) * f) * (1 + (0.002 if k % 2 == 0 else 0)), 4)))
    return out


def row(t, price, **kw):
    r = {"ticker": t, "name": f"{t} Holdings, Inc.", "price": price, "closeYest": price, "repo": "TRAPP2", "currency": "USD", "volume": 9e5, "volumeAvg": 1e6, "dv20USD": 5e7,
         "country": "United States", "sector": "Industrials", "industry": "Machinery", "marketcapUSD": 5e9, "isetf": "false", "isfund": "false", "assetClass": "Equity"}
    r.update(kw)
    return r


def etf(t, price, **kw):
    return row(t, price, **dict(dict(name=f"{t} fund ETF", isetf="true", sector="Unknown", industry="", country="", marketcapUSD=None, dv20USD=2e9), **kw))


def scene(rows, files=None, hist=None, day=DAY, hh=17, mm=5, **kw):
    """A Market. rows: [row(...)]; files: {"data/...": document} by the path in whatever repo; hist: {ticker: closes}, else flat ones."""
    at = f"{day}T{hh:02d}:{mm:02d}:00Z"
    uni = {r["ticker"]: dict(r, asOf=at) for r in rows}
    files, hist = dict(files or {}), dict(hist or {})
    lines = []
    m = fb.Market(universe=uni, fresh=dict(uni), date=day, now=datetime(int(day[:4]), int(day[5:7]), int(day[8:]), hh, mm, tzinfo=timezone.utc), raw="https://raw", log=lines.append,
                  sess={"open": True, "date": day, "label": "regular", "minute": hh * 60 + mm - 300, "closeMin": 960, "minutesToClose": 1260 - hh * 60 - mm},
                  day_status=fp.mh.day_status, entries_open=True, realized_pnl=realized,
                  fetch_json=lambda url, timeout=30: files.get(url.split("/main/", 1)[1]),
                  no_long_items={"1.03": "bankruptcy", "4.02": "non-reliance on past financials", "3.01": "delisting notice"})
    def history(t, repo):                                    # up to the session before the market's own day, however far a test moves it
        h = [x for x in hist.get(t) or line(uni[t]["closeYest"] if t in uni else 100.0, day=day) if x[0] < m.date]
        for i, d in enumerate(d for d in fp.sessions(m.date, 40) if h and h[-1][0] < d < m.date):
            h.append((d, round(h[-1][1] * (1.001 if i % 2 else 0.999), 4)))
        return h
    m.history = history
    m.lines, m.docs = lines, files
    m.__dict__.update(kw)
    return m


def move(m, day=None, hh=None, mm=None, **prices):
    """The same market later: another hour or day, other prices (BRK_B for BRK-B)."""
    day = day or m.date
    hh, mm = m.now.hour if hh is None else hh, m.now.minute if mm is None else mm
    m.now, m.date, m.files = datetime(int(day[:4]), int(day[5:7]), int(day[8:]), hh, mm, tzinfo=timezone.utc), day, None
    m.sess = dict(m.sess, date=day, minute=hh * 60 + mm - 300, minutesToClose=1260 - hh * 60 - mm)
    for t, u in m.universe.items():
        u["asOf"] = f"{day}T{hh:02d}:{mm:02d}:00Z"
        if t.replace("-", "_") in prices:
            u["price"] = prices[t.replace("-", "_")]
    m.fresh = dict(m.universe)
    return m


def book(m, trader, R=None, doc=None):
    """A book as floor_traders.run() opens it: with its limits and its field."""
    R = R or RULES[trader]
    b = fb.Book(trader, m, doc, start=R["startingMoney"], limits={k: R.get(k) for k in ft.LIMITS if R.get(k) is not None})
    b.field = R["field"]
    return b


def later(b, m, trader, R=None):
    """The same book at a later pass, as if read from its file."""
    return book(m, trader, R, b.doc)


def chain(spot, day=DAY, hh=17, mm=0, iv=0.4, step=None, days=(16, 30, 44, 79), wide=0.02, oi=500):
    """An option chain priced by the model: strikes around the spot, `wide` = the bid-ask spread as a share of the mid."""
    import trade_book as tb
    step = step or max(1.0, round(spot * 0.025))
    exps = []
    for n in days:
        ex = (datetime.fromisoformat(day) + timedelta(days=n)).date().isoformat()
        side = {"calls": [], "puts": []}
        for k in range(-14, 15):
            K = round(round(spot / step) * step + k * step, 2)
            if K <= 0:
                continue
            for kind in ("call", "put"):
                T = n / 365
                p = tb.bs_price(kind, spot, K, T, 0.04, iv)
                d = (tb.bs_price(kind, spot * 1.001, K, T, 0.04, iv) - tb.bs_price(kind, spot * 0.999, K, T, 0.04, iv)) / (0.002 * spot)
                if p < 0.05:
                    continue
                w = max(0.02, p * wide)
                side[kind + "s"].append({"strike": K, "bid": round(p - w / 2, 2), "ask": round(p + w / 2, 2), "mid": round(p, 4), "delta": round(d, 4), "iv": iv, "openInterest": oi, "volume": 100})
        exps.append({"expiry": ex, **side})
    return {"asOf": f"{day}T{hh:02d}:{mm:02d}:00Z", "spot": spot, "expiries": exps}


def look_of(b):
    return {x["t"]: x["state"] for x in (b.doc.get("look") or {}).get("names") or []}
