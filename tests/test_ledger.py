"""z234 - the ledger's checks and balances: dead quotes, the stop gate, exits on this session's quotes, the owner's
corrections (append-only, applied once) and the ledger audit. Fixtures are the three trades of STATUS reminder 65
(EOG 12-02, SSNLF, PBRG) and the A 11-09 stop the audit found."""
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))

import corrections  # noqa: E402
import ledger_audit as la  # noqa: E402
import risk_book as rb  # noqa: E402
import trade_book as tb  # noqa: E402
import trade_sync as ts  # noqa: E402

NOW = "2026-12-19T14:30:00+00:00"


def eog():
    return {"id": "EOG-2026-11-09-runner-1794236974-opt", "ticker": "EOG", "instrument": "option", "status": "closed",
            "direction": "long", "optionStructure": "bull_call_debit", "optionCredit": False, "optionWidth": 10.0,
            "optionLegs": [{"type": "call", "strike": 145.0, "side": "long", "iv": 0.3765},
                           {"type": "call", "strike": 155.0, "side": "short", "iv": 0.3491}],
            "optionExpiry": "2027-01-15", "optionContracts": 4, "optionNet": 5.6, "optionPremium": 5.6, "optionIV": 0.3491,
            "maxLoss": 2240.0, "notional": 2240.0, "dollars": 2240.0, "maxGainPerShare": 4.4, "maxLossPerShare": 5.6,
            "entryDate": "2026-11-09", "entryPrice": 146.99, "exitDate": "2026-12-02", "exitPrice": 155.47, "optionExit": -0.15,
            "pnl": -2310.4, "realizedPL": -2310.4, "returnPct": -103.14, "won": False,
            "exitReason": "spread-stop (half the debit lost)",
            "reviews": [{"at": "2026-12-01", "decision": "hold", "price": 154.24, "optionMark": 6.45, "markSource": "chain",
                         "catalyst": {"date": "2027-02-23"}},
                        {"at": "2026-12-02", "decision": "close", "price": 155.47, "optionMark": 0.6,
                         "markSource": "chain 2026-12-02T15:00", "catalyst": {"date": "2027-02-23"}}]}


def a_call(earnings="2026-11-24"):
    return {"id": "A-2026-10-29-runner-1-opt", "ticker": "A", "instrument": "option", "status": "closed", "direction": "long",
            "optionType": "call", "optionStrike": 180.0, "optionExpiry": "2027-01-15", "optionContracts": 2,
            "optionPremium": 14.4, "optionIV": 0.4074, "maxLoss": 2880.0, "notional": 2880.0,
            "entryDate": "2026-10-29", "entryPrice": 180.16, "exitDate": "2026-11-09", "exitPrice": 176.13, "optionExit": 5.6,
            "pnl": -1762.6, "realizedPL": -1762.6, "returnPct": -61.2, "exitReason": "option-stop",
            "reviews": [{"at": "2026-11-09", "decision": "hold", "price": 175.06, "optionMark": 9.8,
                         "markSource": "chain 2026-11-09T01:05", "catalyst": {"date": earnings}},
                        {"at": "2026-11-09", "decision": "close", "price": 176.13, "optionMark": 5.6,
                         "markSource": "chain 2026-11-09T14:50"}]}


def ssnlf_closed():
    return {"id": "SSNLF-2026-10-17-runner-1792203754", "ticker": "SSNLF", "instrument": "shares", "status": "closed",
            "direction": "long", "entryDate": "2026-10-17", "entryPrice": 65.209999, "exitDate": "2026-11-18",
            "exitPrice": 65.209999, "shares": 30.0, "fees": 2.03, "pnl": -2.03, "realizedPL": -2.03, "returnPct": -0.05,
            "dollars": 1956.3, "exitReason": "horizon"}


def ssnlf_open():
    return {"id": "SSNLF-2026-12-01-runner-1796137606", "ticker": "SSNLF", "instrument": "shares", "status": "open",
            "direction": "long", "entryDate": "2026-12-01", "entryPrice": 65.209999, "lastPrice": 65.209999, "shares": 30.0,
            "dollars": 1956.3, "pnl": 0.0}


def pbrg():
    return {"id": "PBRG-2026-10-28-runner-1793212117", "ticker": "PBRG", "instrument": "shares", "status": "open",
            "direction": "long", "entryDate": "2026-10-28", "entryPrice": 66.83, "lastPrice": 66.83, "shares": 48.0823,
            "dollars": 3213.34, "pnl": 0.0, "unpricedSince": "2026-11-27"}


def book(*trades):
    st = {"startingBankroll": 100000.0, "trades": [copy.deepcopy(t) for t in trades], "transactions": []}
    st["bankroll"] = ts.ledger_bankroll(st, 100000.0)
    return st


def cfg(cid, trade, kind, why="x"):
    return {"id": cid, "trade": trade, "kind": kind, "why": why, "approvedBy": "Collin", "approvedAt": "2026-12-19T13:44:00Z"}


# ------------------------------------------------------------------ dead quotes (the entry gate, the freeze)
def test_dead_quote():
    hist = [(f"2026-12-{d:02d}", 65.209999) for d in (11, 14, 15, 16, 17, 18)]
    assert "no volume" in rb.dead_quote({"ticker": "SSNLF", "volume": 0, "volumeAvg": 0}, None, "2026-12-19")
    assert "same close" in rb.dead_quote({"ticker": "SSNLF", "volume": 10, "volumeAvg": 50}, hist, "2026-12-19")
    old = [("2026-10-%02d" % d, 60 + d) for d in (13, 14, 15, 16, 19)]
    assert "no daily bar since 2026-10-19" in rb.dead_quote({"ticker": "PBRG", "volume": 5}, old, "2026-10-28")
    live = [("2026-12-%02d" % d, 100 + d) for d in (14, 15, 16, 17, 18)]
    assert rb.dead_quote({"ticker": "EOG", "volume": 9e6, "volumeAvg": 3e6}, live, "2026-12-21") is None   # a weekend isn't stale
    assert rb.dead_quote({"ticker": "EURUSD=X", "volume": 0, "volumeAvg": 0}, None, "2026-12-19") is None   # not a stock
    assert rb.dead_quote({"ticker": "ZR=F", "volume": 0}, None, "2026-12-19") is None
    assert rb.weekdays_between("2026-12-24", "2026-12-28") == 1                                         # Christmas Friday


# ------------------------------------------------------------------ exits on this session's quotes; the stop gate
def test_chain_for_exit_and_stop_gate():
    assert tb.chain_day({"asOf": "2026-10-31T00:03:00Z"}) == "2026-10-30"              # Friday night in New York
    assert tb.chain_for_exit({"asOf": "2026-10-31T00:03:00Z"}, "2026-11-02") is None
    assert tb.chain_for_exit({"asOf": "2026-11-02T14:50:00Z"}, "2026-11-02") is not None
    assert tb.chain_for_exit({"spot": 1}, "2026-11-02") is not None                     # undated: can't tell
    pos = {}
    fire, note = tb.stop_gate(pos, "spread-stop (half the debit lost)", "chain 2026-12-02T15:00", "2026-12-02T15:05")
    assert not fire and "armed" in note and pos["stopPending"]["quote"] == "chain 2026-12-02T15:00"
    fire, note = tb.stop_gate(pos, "spread-stop (half the debit lost)", "chain 2026-12-02T15:00", "2026-12-02T15:35", False)
    assert not fire and "waits for a newer quote" in note                               # the same quote, the model disagrees
    fire, note = tb.stop_gate(pos, None, None, "2026-12-02T16:05")                      # the next chain: no stop - dropped
    assert fire and "not confirmed" in note and "stopPending" not in pos
    tb.stop_gate(pos, "option-stop", "chain 2026-11-12T14:50", "2026-11-12T14:55")
    fire, note = tb.stop_gate(pos, "option-stop", "chain 2026-11-12T15:20", "2026-11-12T15:25")
    assert fire and "confirmed" in note and "stopPending" not in pos                    # a newer quote agrees
    tb.stop_gate(pos, "option-stop", "chain 2026-11-12T14:50", "2026-11-12T14:55")
    fire, note = tb.stop_gate(pos, "option-stop", "chain 2026-11-12T14:50", "2026-11-12T15:25", True)
    assert fire and "the model" in note                                                 # the model at the live price agrees
    assert tb.stop_gate({}, "option-target", "chain x", "t")[0] and tb.stop_gate({}, "expiry", "chain x", "t")[0]
    assert tb.quote_id("model (Black-Scholes, entry IV)", None, "2026-12-02T15:35:10") == "model 2026-12-02T15:35"


# ------------------------------------------------------------------ the owner's corrections
def test_corrections_reprice_and_bust_once():
    st = book(eog(), ssnlf_closed(), ssnlf_open(), pbrg())
    before = ts.ledger_bankroll(st, 100000.0)
    cs = [cfg("C-EOG", eog()["id"], "reprice-exit"), cfg("C-S1", ssnlf_closed()["id"], "bust", "dead quote."),
          cfg("C-S2", ssnlf_open()["id"], "bust"), cfg("C-P", pbrg()["id"], "bust"), cfg("C-X", "NOPE", "bust"),
          cfg("C-K", eog()["id"], "rewrite")]
    done = corrections.apply(st, "2026-12-19", cs, log=lambda *_: None, now_iso=NOW)
    assert done == ["C-EOG", "C-S1", "C-S2", "C-P"]
    e = st["trades"][0]
    mv, ev, _ = tb.spread_value(eog(), None, 155.47, "2026-12-02")
    assert e["optionExit"] == round(ev, 4) and abs(mv - 6.5217) < 1e-3                  # the model, booked at the executable side
    assert e["pnl"] == tb.spread_pnl(eog(), ev, fee_sides=2) == e["realizedPL"] and e["won"] is True
    assert e["pnlRecorded"] == -2310.4 and e["ledgerFix"]["pnlWas"] == -2310.4 and e["ledgerFix"]["correction"] == "C-EOG"
    assert e["corrections"][0]["before"]["optionExit"] == -0.15 and e["updatedAt"] == NOW
    assert e["exitReason"].startswith("corrected: spread-stop")
    s1, s2, p = st["trades"][1], st["trades"][2], st["trades"][3]
    assert s1["status"] == s2["status"] == p["status"] == "void" and s1["pnl"] == 0 and s1["corrections"][0]["before"]["pnl"] == -2.03
    assert ".." not in s1["ledgerFix"]["rule"]
    after = ts.ledger_bankroll(st, 100000.0)
    assert round(after - before, 2) == round(e["pnl"] + 2310.4 + 2.03, 2)                 # EOG's re-price + SSNLF's fees back
    log = {x["id"]: x["ledgerChange"] for x in st["corrections"]}
    assert log["C-S2"] == 0.0 and log["C-P"] == 0.0 and round(log["C-EOG"], 2) == round(e["pnl"] + 2310.4, 2)
    assert corrections.apply(st, "2026-12-19", cs, log=lambda *_: None, now_iso=NOW) == []   # once only
    assert ts.winner(s2, dict(ssnlf_open(), updatedAt="2026-12-30T00:00:00Z")) == "local"     # void is final in the merge
    assert ts.winner(e, dict(eog(), updatedAt="2026-12-02T15:05:29+00:00")) == "local"        # the corrected one is newer


def test_corrections_refuse_what_doesnt_fit():
    st = book(ssnlf_closed())
    msgs = []
    assert corrections.apply(st, "2026-12-19", [cfg("C1", ssnlf_closed()["id"], "reprice-exit")], log=msgs.append, now_iso=NOW) == []
    assert "not applied" in msgs[0] and st["trades"][0]["status"] == "closed"
    assert corrections.load(Path("/nonexistent/x.json")) == []
    real = corrections.load()                                                          # the repo's own file parses
    assert {c["id"] for c in real} >= {"C-2026-12-19-EOG", "C-2026-12-19-PBRG"} and all(c["approvedBy"] == "Collin" for c in real)


# ------------------------------------------------------------------ the ledger audit
def test_audit_catches_the_three_and_the_a_stop():
    st = book(eog(), a_call(), ssnlf_closed(), ssnlf_open(), pbrg())
    doc = la.audit(st, 100000.0, now_iso="2026-12-19T15:00:00Z")
    got = {(x["check"], x["ticker"]) for x in doc["findings"] if x["sev"] == "error"}
    assert {("exit-impossible", "EOG"), ("loss-beyond-max", "EOG"), ("stop-on-bad-quote", "EOG"), ("exit-no-bid", "A"),
            ("dead-round-trip", "SSNLF"), ("open-dead-quote", "SSNLF"), ("open-unpriced", "PBRG")} <= got
    assert not any(x["check"] == "bankroll-mismatch" for x in doc["findings"]) and doc["ledger"] == doc["bankroll"]
    assert all(x["id"].startswith("ledger:") and x["title"] and x["fix"] for x in doc["findings"])
    # z250: A sold into no bid - one finding, the cause (exit-no-bid), not stop-on-bad-quote as well
    assert [x["check"] for x in doc["findings"] if x["ticker"] == "A"] == ["exit-no-bid"]
    # the stop check itself, on an A that did sell at a bid (5.40): earnings between the two quotes -> a watch; none -> error
    def a_bid(earnings):
        t = a_call(earnings=earnings)
        t.update(optionExit=5.4, pnl=-1802.6, realizedPL=-1802.6)
        return t
    doc = la.audit(book(a_bid("2026-11-09")), 100000.0, now_iso="2026-12-19T15:00:00Z")
    assert [(x["check"], x["sev"]) for x in doc["findings"] if x["check"].startswith("stop")] == [("stop-after-earnings", "watch")]
    doc = la.audit(book(a_bid("2026-11-24")), 100000.0, now_iso="2026-12-19T15:00:00Z")
    assert [(x["check"], x["sev"]) for x in doc["findings"] if x["check"].startswith("stop")] == [("stop-on-bad-quote", "error")]


def gme_call():
    """GME 12-09 (the 12-22 1020 ET report): stopped at 0951 ET the morning after its 12-08 4:36 PM ET results; the trade's
    calendar said 12-07, the review that stopped it had no date, and the last hold re-used 12-08's chain."""
    return {"id": "GME-2026-11-11-runner-1794409756-opt", "ticker": "GME", "instrument": "option", "status": "closed",
            "direction": "long", "optionType": "call", "optionStrike": 26.0, "optionExpiry": "2027-01-15", "optionContracts": 11,
            "optionPremium": 1.96, "optionIV": 0.4951, "maxLoss": 2156.0, "notional": 2156.0,
            "entryDate": "2026-11-11", "entryPrice": 25.46, "exitDate": "2026-12-09", "exitPrice": 26.27, "optionExit": 0.86,
            "pnl": -1224.3, "realizedPL": -1224.3, "returnPct": -56.79, "exitReason": "option-stop",
            "catalyst": {"type": "earnings", "date": "2026-12-07", "time": ""},
            "reviews": [{"at": "2026-12-08", "decision": "hold", "price": 25.455, "optionMark": 1.38,
                         "markSource": "chain 2026-12-08T20:20", "catalyst": {"date": "2026-12-07"}},
                        {"at": "2026-12-09", "decision": "hold", "price": 24.77, "optionMark": 1.385,
                         "markSource": "chain 2026-12-08T20:50", "catalyst": {"date": None}},
                        {"at": "2026-12-09", "decision": "close", "price": 26.27, "optionMark": 0.98,
                         "markSource": "chain 2026-12-09T14:51", "catalyst": {"date": None}}]}


GME_8K = {"GME": [{"date": "2026-12-08", "time": "", "src": "8-K Item 2.02 (0001326380-26-000074)"}]}


def test_z250_gme_stop_after_earnings_from_the_8k():
    # without the runner's dates the audit only has the trade's own estimate (12-07) - outside the two quotes -> error
    doc = la.audit(book(gme_call()), 100000.0, now_iso="2026-12-22T15:00:00Z")
    f = [x for x in doc["findings"] if x["ticker"] == "GME"]
    assert [(x["check"], x["sev"]) for x in f] == [("stop-on-bad-quote", "error")]
    assert "quote 2026-12-08T20:20" in f[0]["detail"] and f[0]["values"]["earningsKnown"] == ["2026-12-07"]
    # the mark it is measured from is 12-08's own (stock 25.455), not 12-09's pass on 12-08's chain (24.77)
    assert abs(f[0]["values"]["stockMove"] - (26.27 / 25.455 - 1)) < 1e-4
    # with the 8-K Item 2.02 of 12-08: the release fell between 12-08 3:20 PM ET and 12-09 9:51 AM ET -> a watch
    doc = la.audit(book(gme_call()), 100000.0, now_iso="2026-12-22T15:00:00Z", earnings=GME_8K)
    f = [x for x in doc["findings"] if x["ticker"] == "GME"]
    assert [(x["check"], x["sev"]) for x in f] == [("stop-after-earnings", "watch")]
    assert f[0]["values"]["earnings"] == "2026-12-08" and f[0]["values"]["earningsSrc"].startswith("8-K Item 2.02")
    assert doc["counts"]["errors"] == 0
    # the audit file keeps the date (the 8-K list rolls on) and the next audit reads it back
    assert doc["earningsSeen"] == {"GME": [{"date": "2026-12-08", "time": "", "src": "8-K Item 2.02 (0001326380-26-000074)"}]}


def test_z250_earnings_kept_and_merged(tmp_path):
    out = tmp_path / "ledger_audit.json"
    doc = la.audit(book(gme_call()), 100000.0, now_iso="2026-12-22T15:00:00Z", earnings=GME_8K)
    la.write(doc, out)
    kept = la.seen_earnings(out)
    assert kept == GME_8K
    later = la.merge_earnings(kept, {"GME": [{"date": "2026-12-08", "time": "", "src": "calendar (last)"},
                                             {"date": "2027-03-23", "time": "AMC", "src": "calendar (next)"}]})
    assert [(e["date"], e["src"][:5]) for e in later["GME"]] == [("2026-12-08", "8-K I"), ("2027-03-23", "calen")]
    doc2 = la.audit(book(gme_call()), 100000.0, now_iso="2026-12-23T15:00:00Z", earnings=later)
    assert [x["check"] for x in doc2["findings"] if x["ticker"] == "GME"] == ["stop-after-earnings"]
    assert la.seen_earnings(tmp_path / "missing.json") == {}
    # only tickers with a closed option stop are kept
    assert set(la.audit(book(ssnlf_closed()), 100000.0, earnings=later)["earningsSeen"]) == set()


def test_z250_release_windows():
    from datetime import datetime, timezone
    a, b = la._release_window("2026-12-08", "AMC")
    assert (a.hour, b.date().isoformat()) == (21, "2026-12-09")              # 4 PM ET = 21:00 UTC in December
    a, b = la._release_window("2026-12-08", "BMO")
    assert (a.hour, b.hour, b.minute) == (5, 14, 30)
    a, b = la._release_window("2026-07-08", "")
    assert a.hour == 4                                                        # daylight time: ET is UTC-4
    assert la._chain_at("chain 2026-12-08T20:20") == datetime(2026, 12, 8, 20, 20, tzinfo=timezone.utc)
    assert la._chain_at("model (Black-Scholes, entry IV)") is None
    assert la._stale_chain({"at": "2026-12-09", "markSource": "chain 2026-12-08T20:50"})
    assert not la._stale_chain({"at": "2026-12-08", "markSource": "chain 2026-12-08T20:50"})
    assert not la._stale_chain({"at": "2026-12-09", "markSource": "model (Black-Scholes, entry IV)"})


def test_z250_exit_no_bid_only_when_exit_is_its_chain_mark():
    t = a_call()
    doc = la.audit(book(t), 100000.0, now_iso="2026-12-19T15:00:00Z")
    f = [x for x in doc["findings"] if x["check"] == "exit-no-bid"][0]
    assert f["sev"] == "error" and f["values"]["quote"] == "2026-11-09T14:50" and f["values"]["model"] > 10
    assert "half the ask (~11.20)" in f["detail"]
    m = a_call(); m["reviews"][-1]["markSource"] = "model (Black-Scholes, entry IV)"
    assert not any(x["check"] == "exit-no-bid" for x in la.audit(book(m), 100000.0, now_iso=NOW)["findings"])
    x = a_call(); x["exitReason"] = "expiry"
    assert not any(x2["check"] == "exit-no-bid" for x2 in la.audit(book(x), 100000.0, now_iso=NOW)["findings"])


def test_audit_after_the_corrections_and_what_it_leaves_alone():
    st = book(eog(), ssnlf_closed(), ssnlf_open(), pbrg())
    corrections.apply(st, "2026-12-19", [cfg("C-EOG", eog()["id"], "reprice-exit"), cfg("C-S1", ssnlf_closed()["id"], "bust"),
                                         cfg("C-S2", ssnlf_open()["id"], "bust"), cfg("C-P", pbrg()["id"], "bust")],
                      log=lambda *_: None, now_iso=NOW)
    doc = la.audit(st, 100000.0, now_iso="2026-12-19T15:00:00Z")
    assert doc["counts"]["void"] == 3 and doc["counts"]["corrected"] == 4
    assert [x["check"] for x in doc["findings"]] == ["bankroll-mismatch"]                   # stored bankroll not re-derived yet
    st["bankroll"] = ts.ledger_bankroll(st, 100000.0)
    assert la.audit(st, 100000.0, now_iso="2026-12-19T15:00:00Z")["findings"] == []
    legacy = {"id": "PLCE-x", "ticker": "PLCE", "status": "closed", "exitDate": "2026-06-22", "exitPrice": None, "pnl": 0,
              "partialSells": [{"date": "2026-06-22", "fraction": 1, "realized": 12.5}]}
    crypto = {"id": "XRP-USD-2026-11-23-runner-1", "ticker": "XRP-USD", "status": "closed", "instrument": "shares", "direction": "short",
              "entryDate": "2026-11-23", "exitDate": "2026-11-23", "entryPrice": 0.9932, "exitPrice": 0.9932, "shares": 100,
              "fees": 0.3, "pnl": -0.3, "realizedPL": -0.3, "exitReason": "not-shortable"}
    st2 = book(legacy, crypto)
    assert la.audit(st2, 100000.0, now_iso="2026-12-19T15:00:00Z")["findings"] == []       # an app close by partial sells; a same-day unwind
    dup = book(ssnlf_closed(), ssnlf_closed())
    assert any(x["check"] == "journal-integrity" for x in la.audit(dup, 100000.0, now_iso=NOW)["findings"])


def test_audit_write_is_quiet_when_nothing_changed(tmp_path):
    st = book(pbrg())
    out = tmp_path / "ledger_audit.json"
    assert la.write(la.audit(st, 100000.0, now_iso="2026-12-19T15:00:00Z"), out) is True
    assert la.write(la.audit(st, 100000.0, now_iso="2026-12-19T15:30:00Z"), out) is False     # only asOf moved: no commit churn
    assert la.summary(la.audit(st, 100000.0, now_iso=NOW))[1].startswith("::error::ledger open-unpriced")


def test_z238_unchanged_audit_restamped_daily_and_every_journal_write_audits(tmp_path):
    st = book(pbrg())
    out = tmp_path / "ledger_audit.json"
    assert la.write(la.audit(st, 100000.0, now_iso="2026-12-19T14:22:53+00:00"), out) is True
    assert la.write(la.audit(st, 100000.0, now_iso="2026-12-20T09:00:00+00:00"), out) is False      # 19 h: nothing new, no commit
    assert la.write(la.audit(st, 100000.0, now_iso="2026-12-20T11:00:00+00:00"), out) is True       # 20.6 h: a new stamp
    import json as _j
    assert _j.loads(out.read_text())["asOf"] == "2026-12-20T11:00:00+00:00"
    # every place the runner writes the journal also writes the audit (z234 missed the session pass's own write)
    src = (Path(__file__).resolve().parent.parent / "pipeline" / "bot_runner.py").read_text(encoding="utf-8").splitlines()
    writes = [i for i, line in enumerate(src) if "STATE_FILE.write_text(" in line]
    assert len(writes) >= 2 and all(any("write_ledger_audit(" in x for x in src[i:i + 4]) for i in writes)


def test_z256_fill_cost_shadow_leaves_the_ledger_alone():
    import trade_book as tb
    # QUANT's half spread (z174): ~2 bps at $200M a day, ~4 at $50M, ~9 at $10M, 15 at most, 1 at least, 2 with no figure
    assert [round(tb.half_spread_bps(x), 2) for x in (2e8, 5e7, 1e7, 1e5, 5e9, None, 0)] == [2.0, 4.0, 8.94, 15.0, 1.0, 2.0, 2.0]
    def share(tid, tk, sh, ep, xp, fees, dv=None):
        t = {"id": tid, "ticker": tk, "instrument": "shares", "status": "closed", "direction": "long", "shares": sh,
             "sharesAtExit": sh, "entryPrice": ep, "exitPrice": xp, "fees": fees, "entryDate": "2026-12-01", "exitDate": "2026-12-10",
             "pnl": round((xp - ep) * sh - fees, 2), "realizedPL": round((xp - ep) * sh - fees, 2), "notional": sh * ep}
        if dv:
            t["liquidity"] = {"dv20": dv, "pctOfDay": 0.01}
        return t
    trades = [share("T1", "THIN", 1000, 10.0, 11.0, 5.0, dv=1e7),       # $10K in, $11K out at ~8.94 bps a side
              share("T2", "BIG", 100, 200.0, 190.0, 10.0),            # no card: today's dv20 from the runner ($200M -> 2 bps)
              share("T3", "OLD", 50, 20.0, 21.0, 0)]                  # the app era: no fees booked, no dollar volume known
    f = la.fill_shadow(trades, {"BIG": 2e8})
    assert f["trades"] == 3 and f["bookedUSD"] == 15.0 and f["zeroFees"] == 1
    assert f["flatUSD"] == round((21000 + 39000 + 2050) * 5 / 1e4, 2)
    assert abs(f["modelUSD"] - round(21000 * tb.half_spread_bps(1e7) / 1e4 + 39000 * 2.0 / 1e4 + 2050 * 2.0 / 1e4, 2)) < 0.011
    assert f["dvFrom"] == {"entry": 1, "today": 1, "none": 1} and f["thinnest"][0]["ticker"] == "THIN"
    assert set(f["buckets"]) == {"$50M+ a day", "$5M-50M", "no dollar volume (2 bps)"}
    assert la.fill_shadow([]) is None
    doc = la.audit({"trades": trades, "bankroll": 100000.0}, 100000.0, now_iso=NOW, dv_now={"BIG": 2e8})
    assert doc["fillCost"]["trades"] == 3 and int(doc["build"][1:]) >= 256          # z259: any build from z256 on
    assert [t["pnl"] for t in trades] == [995.0, -1010.0, 50.0]                 # shadow only: nothing booked changed


def test_z259_the_8k_wins_over_the_calendar():
    """Live check #871 (12-22): GME 12-08 read 'calendar (last)' - the runner lists the calendar's rows before the 8-Ks and the
    kept file had the calendar's row; the merge kept the first source. The SEC filing names the day now."""
    cal = {"GME": [{"date": "2026-12-08", "time": "", "src": "calendar (last)"},
                   {"date": "2027-03-23", "time": "AMC", "src": "calendar (next)"}]}
    k8 = {"GME": [{"date": "2026-12-08", "time": "", "src": "8-K Item 2.02 (0001326380-26-000074)"},
                  {"date": "2026-09-08", "time": "", "src": "8-K Item 2.02 (0001326380-26-000050)"}]}
    want = [("2026-12-08", "", "8-K Item 2.02 (0001326380-26-000074)"), ("2027-03-23", "AMC", "calendar (next)"),
            ("2026-09-08", "", "8-K Item 2.02 (0001326380-26-000050)")]
    rows = lambda m: [(e["date"], e["time"], e["src"]) for e in m["GME"]]   # noqa: E731
    # the live order: the kept file (calendar), then the runner's fresh list (calendar first, then the 8-Ks)
    kept = la.merge_earnings({}, cal)
    assert rows(la.merge_earnings(kept, {"GME": cal["GME"] + k8["GME"]})) == want
    # either order gives the 8-K; nothing doubles
    assert rows(la.merge_earnings(k8, cal)) == [want[0], want[2], want[1]]
    # the calendar's release time stays when the 8-K (a date only) takes the row over
    amc = la.merge_earnings({"GME": [{"date": "2026-12-08", "time": "AMC", "src": "calendar (last)"}]}, k8)
    assert rows(amc)[0] == ("2026-12-08", "AMC", "8-K Item 2.02 (0001326380-26-000074)") and len(amc["GME"]) == 2
    # … and a calendar time arriving after the 8-K adds the time, not a second row
    late = la.merge_earnings(k8, {"GME": [{"date": "2026-12-08", "time": "AMC", "src": "calendar (last)"}]})
    assert rows(late)[0] == ("2026-12-08", "AMC", "8-K Item 2.02 (0001326380-26-000074)") and len(late["GME"]) == 2
    # a calendar-only date is kept as it was; an estimate never displaces a filing
    assert rows(la.merge_earnings(cal))[0] == ("2026-12-08", "", "calendar (last)")
    # the GME finding names the filing with the live order of rows
    merged = la.merge_earnings(kept, {"GME": cal["GME"] + k8["GME"]})
    doc = la.audit(book(gme_call()), 100000.0, now_iso="2026-12-22T15:00:00Z", earnings=merged)
    f = [x for x in doc["findings"] if x["ticker"] == "GME"]
    assert [(x["check"], x["sev"]) for x in f] == [("stop-after-earnings", "watch")]
    assert f[0]["values"]["earningsSrc"] == "8-K Item 2.02 (0001326380-26-000074)", f[0]["values"]
    assert "2026-12-08 (8-K Item 2.02 (0001326380-26-000074))" in f[0]["detail"]
    assert doc["earningsSeen"]["GME"][0]["src"].startswith("8-K Item 2.02") and doc["build"] == "z259"
