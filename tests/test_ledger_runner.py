"""z234 - the runner's side: a spread stop needs two independent quotes, an exit trades on this session's quotes, a share
position on a dead quote is frozen. manage_open_positions with the chain / history loaders patched."""
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))

import bot_runner as br  # noqa: E402

LEGS = [{"type": "call", "strike": 145.0, "side": "long", "iv": 0.3765}, {"type": "call", "strike": 155.0, "side": "short", "iv": 0.3491}]


def spread():
    return {"id": "EOG-x-opt", "ticker": "EOG", "status": "open", "instrument": "option", "direction": "long",
            "optionStructure": "bull_call_debit", "optionCredit": False, "optionWidth": 10.0, "optionLegs": copy.deepcopy(LEGS),
            "optionExpiry": "2027-01-15", "optionContracts": 4, "optionNet": 5.6, "optionPremium": 5.6, "optionIV": 0.3491,
            "maxGainPerShare": 4.4, "maxLossPerShare": 5.6, "maxLoss": 2240.0, "notional": 2240.0, "dollars": 2240.0,
            "entryDate": "2026-11-09", "entryPrice": 146.99, "minHoldDays": 5, "horizonClass": "medium", "lastPrice": 154.0}


def chain(as_of, long_mid, short_mid, spot=150.0):
    q = lambda k, m: {"strike": k, "mid": m, "bid": round(m * 0.97, 4), "ask": round(m * 1.03, 4)}
    return {"asOf": as_of, "spot": spot, "expiries": [{"expiry": "2027-01-15", "calls": [q(145.0, long_mid), q(155.0, short_mid)], "puts": []}]}


def run(mp, state, ch, day="2026-12-02", px=150.0, hist=None, u_extra=None):
    br._OPT_CACHE.clear()
    mp.setattr(br, "_load_option_chain", lambda t: ch)                # pytest's monkeypatch: restored after the test
    mp.setattr(br, "load_history_dated", lambda t, repo: hist)
    u = {"EOG": dict({"ticker": "EOG", "price": px, "repo": "TRAPP2", "assetClass": "Equity", "volume": 9e6, "volumeAvg": 3e6},
                     **(u_extra or {}))}
    for t in state["trades"]:
        u.setdefault(t["ticker"], dict(u["EOG"], ticker=t["ticker"]))
    br.manage_open_positions(state, u, day, None, review_only=False)
    return state["trades"][0]


def test_a_bad_quote_stop_is_armed_then_dropped(monkeypatch):
    st = {"bankroll": 100000.0, "trades": [spread()]}
    # a quote z229's checks let through (the chain's spot is the stock's, no leg below its intrinsic value) that still
    # prices the spread at 0.60 with the stock at 150 - the model says ~4.6
    bad = chain("2026-12-02T15:00:00Z", 5.20, 4.60)
    pos = run(monkeypatch, st, bad)
    assert pos["status"] == "open" and pos["stopPending"]["quote"] == "chain 2026-12-02T15:00"
    assert "armed" in pos["lastReview"]["reason"]
    pos = run(monkeypatch, st, bad)                                                  # the same quote again; the model (~6.5) disagrees
    assert pos["status"] == "open" and "waits for a newer quote" in pos["lastReview"]["reason"]
    good = chain("2026-12-02T15:30:00Z", 11.2, 6.6)                    # the next chain: worth ~4.6 - no stop
    pos = run(monkeypatch, st, good)
    assert pos["status"] == "open" and "stopPending" not in pos and st["bankroll"] == 100000.0


def test_a_real_stop_fires_on_the_second_quote(monkeypatch):
    st = {"bankroll": 100000.0, "trades": [spread()]}
    run(monkeypatch, st, chain("2026-12-02T15:00:00Z", 4.0, 2.5, spot=146.0), px=146.0)
    pos = run(monkeypatch, st, chain("2026-12-02T15:30:00Z", 3.9, 2.45, spot=145.8), px=145.8)
    assert pos["status"] == "closed" and pos["exitReason"].startswith("spread-stop") and "confirmed" in pos["lastReview"]["reason"]
    assert pos["optionExit"] >= 0 and st["bankroll"] < 100000.0


def test_an_exit_on_an_earlier_days_chain_is_repriced_by_the_model(monkeypatch):
    st = {"bankroll": 100000.0, "trades": [spread()]}
    friday = chain("2026-12-05T00:03:00Z", 5.20, 4.60)                 # Friday night's (bad) chain, read Monday 12-07
    pos = run(monkeypatch, st, friday, day="2026-12-07")
    assert pos["status"] == "open" and "stopPending" not in pos        # the model at Monday's price: no stop at all


def test_a_dead_quote_position_is_frozen(monkeypatch):
    t = {"id": "SSNLF-x", "ticker": "SSNLF", "status": "open", "instrument": "shares", "direction": "long", "entryDate": "2026-12-01",
         "entryPrice": 65.209999, "lastPrice": 65.209999, "shares": 30.0, "dollars": 1956.3, "stopPrice": 60.0, "targetPrice": 70.0,
         "horizonDays": 10, "plannedExitBy": "2026-12-15"}
    st = {"bankroll": 100000.0, "trades": [t]}
    hist = [("2026-12-%02d" % d, 65.209999) for d in (11, 14, 15, 16, 17, 18)]
    pos = run(monkeypatch, st, None, day="2026-12-21", px=65.209999, hist=hist, u_extra={"volume": 0, "volumeAvg": 0})
    assert pos["status"] == "open" and pos["quoteDead"]["since"] == "2026-12-21" and "no volume" in pos["quoteDead"]["why"]


def test_z250_audit_earnings_from_the_calendar_and_the_8k(monkeypatch, tmp_path):
    """The runner hands the audit every earnings date it can find for the tickers with a closed option stop."""
    import ledger_audit as la
    st = {"trades": [{"id": "GME-x-opt", "ticker": "GME", "instrument": "option", "status": "closed", "exitReason": "option-stop"},
                     {"id": "AAPL-x", "ticker": "AAPL", "instrument": "shares", "status": "closed", "exitReason": "stop"},
                     {"id": "NVDA-x-opt", "ticker": "NVDA", "instrument": "option", "status": "open"}]}
    monkeypatch.setattr(br, "_CAL", {"GME": {"next": {"date": "2027-03-23", "time": "AMC"}, "last": "2026-12-08"}})
    monkeypatch.setattr(br, "_SEC_EARN", {})
    calls = []

    def fake(url, timeout=30):
        calls.append(url)
        return {"events": [{"date": "2026-12-15", "form": "8-K", "items": ["8.01", "9.01"], "acc": "a1"},
                           {"date": "2026-12-08", "form": "8-K", "items": ["2.02", "7.01", "9.01"], "acc": "0001326380-26-000074"},
                           {"date": "2026-09-09", "form": "8-K", "items": ["2.02"], "acc": "a3"}]}
    got = br.audit_earnings(st, tmp_path / "ledger_audit.json", fetch=fake)
    assert list(got) == ["GME"] and len(calls) == 1 and calls[0].endswith("/TRAPP2-ANALYTICS/main/data/sec/GME.json")
    # z259: the 12-08 row names the 8-K (it read 'calendar' here until live check #871 - SEC is the source of truth)
    assert [(e["date"], e["time"], e["src"]) for e in got["GME"]] == [
        ("2026-12-08", "", "8-K Item 2.02 (0001326380-26-000074)"), ("2027-03-23", "AMC", "calendar (next)"),
        ("2026-09-09", "", "8-K Item 2.02 (a3)")]
    br.audit_earnings(st, tmp_path / "ledger_audit.json", fetch=fake)
    assert len(calls) == 1                                                    # one fetch per ticker per pass
    # what the last audit kept comes first; a 404 / no file adds nothing
    (tmp_path / "ledger_audit.json").write_text('{"earningsSeen": {"GME": [{"date": "2026-06-09", "time": "", "src": "8-K Item 2.02 (old)"}]}}')
    monkeypatch.setattr(br, "_SEC_EARN", {})
    got = br.audit_earnings(st, tmp_path / "ledger_audit.json", fetch=lambda *a, **k: None)
    assert [e["date"] for e in got["GME"]] == ["2026-06-09", "2026-12-08", "2027-03-23"]
    assert la.merge_earnings({}, {}) == {}
