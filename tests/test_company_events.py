# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_company_events.py
#  z371 - open trades when a company is bought, merges, changes its ticker, is delisted or goes bankrupt
#  (pipeline/company_events.py), in VAL's journal and in a floor trader's book, and the gate on new trades. The last class
#  runs the runner's whole pass on a made-up market. Companies and numbers here are invented.
#  Run: python -m unittest discover -s tests
# ============================================================
import copy
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("RUNNER_DRY_RUN", "1")
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "pipeline"), str(ROOT / "tests")]
import company_events as ce  # noqa: E402
import corporate_actions as ca  # noqa: E402
import floor_book as fb  # noqa: E402
import floor_pass as fp  # noqa: E402
import ledger_audit as la  # noqa: E402
import trade_book as tb  # noqa: E402
import trade_sync as ts  # noqa: E402

DAY, NOW = "2026-12-30", "2026-12-30T17:05:00+00:00"
FILING = "https://www.sec.gov/Archives/edgar/data/1/a.htm"


def reg(*events, pending=(), schema=ce.SCHEMA):
    by = {}
    for e in events:
        by.setdefault(e["symbol"], {"events": []})["events"].append({k: v for k, v in e.items() if k != "symbol"})
    return ce.Events({"schema": schema, "asOf": DAY + "T12:00:00+00:00", "symbols": by, "pending": list(pending)}, DAY)


def ev(symbol, kind, day="2026-12-18", deal=None, **k):
    e = dict({"symbol": symbol, "type": kind, "date": day, "name": f"{symbol} Corp.", "source": "https://example.com/n", "checked": "2026-12-19"}, **k)
    if deal:
        e["deal"] = dict({"basis": "filing", "source": FILING}, **deal)
    return e


def shares(ticker="OLDC", entry=40.0, sh=100.0, last=49.5, direction="long", day="2026-11-02", **k):
    return dict({"id": f"{ticker}-1", "ticker": ticker, "name": f"{ticker} Corp.", "status": "open", "instrument": "shares", "direction": direction, "entryDate": day,
                 "entryPrice": entry, "shares": sh, "notional": round(entry * sh, 2), "dollars": round(entry * sh, 2), "fees": 2.0, "leverage": 1, "currency": "USD",
                 "stopPrice": entry * 0.9, "targetPrice": entry * 1.4, "lastPrice": last, "pnl": 0.0, "trims": [], "horizonDays": 200}, **k)


def option(kind="call", strike=45.0, expiry="2027-03-19", prem=3.0, n=2, last=49.5, **k):
    return dict({"id": "OLDC-2", "ticker": "OLDC", "status": "open", "instrument": "option", "direction": "long" if kind == "call" else "short", "entryDate": "2026-11-02",
                 "entryPrice": 44.0, "optionType": kind, "optionStrike": strike, "optionExpiry": expiry, "optionPremium": prem, "optionContracts": n, "optionIV": 0.3,
                 "shares": 0, "notional": prem * 100 * n, "dollars": prem * 100 * n, "maxLoss": prem * 100 * n, "lastPrice": last, "fees": 1.3, "trims": [], "reviews": []}, **k)


def go(trades, events, price=None, today=DAY):
    doc = {"trades": trades if isinstance(trades, list) else [trades], "transactions": []}
    prices = price if callable(price) else (lambda t, d=None: (price or {}).get(t))
    return doc, ce.apply(doc, events, today, prices, log=lambda *a: None, now_iso=NOW)


def bank(doc):
    return ts.ledger_bankroll(doc, 100000.0)


class FlaggedOnly(unittest.TestCase):
    BANK = ev("OLDC", "bankruptcy", day="2026-12-10", chapter="11")

    def test_a_bankruptcy_is_flagged_and_goes_on_at_its_quote(self):
        doc, out = go(shares(), reg(self.BANK))
        t = doc["trades"][0]
        self.assertEqual(t["status"], "open")
        self.assertFalse(ce.frozen(t))
        self.assertIn("filed for Chapter 11 bankruptcy on 2026-12-10", t["companyEvent"]["why"])
        self.assertEqual(len(out), 1)
        self.assertEqual(go(doc["trades"], reg(self.BANK))[1], [])                # said once
        self.assertIsNone(reg(self.BANK).stopped("OLDC", DAY))                    # still trading: the traders' own rules decide

    def test_a_delisting_after_the_bankruptcy_freezes_it(self):
        e = reg(self.BANK, ev("OLDC", "delisted", day="2026-12-20", exchange="Nasdaq"))
        doc, _ = go(shares(), e)
        self.assertTrue(ce.frozen(doc["trades"][0]))
        self.assertEqual(doc["trades"][0]["companyEvent"]["type"], "delisted")
        self.assertIn("stopped trading on Nasdaq", e.stopped("OLDC", DAY))

    def test_the_secs_list_catching_up_later_changes_nothing(self):
        """OGN: bought 12-11, gone from the SEC's list 12-28."""
        e = reg(ev("OLDC", "acquired", day="2026-12-11", by="Buyer Inc.", deal={"cash": 50.0}), ev("OLDC", "dropped", day="2026-12-28"))
        doc, _ = go(shares(), e)
        self.assertEqual((doc["trades"][0]["status"], doc["trades"][0]["exitPrice"]), ("closed", 50.0))

    def test_a_ticker_that_came_back_is_open_again(self):
        gone, back = ev("OLDC", "dropped", day="2026-12-20"), ev("OLDC", "returned", day="2026-12-23")
        self.assertTrue(reg(gone).stopped("OLDC", DAY))
        self.assertIsNone(reg(gone, back).stopped("OLDC", DAY))
        doc, _ = go(shares(), reg(gone))
        self.assertIn("companyEvent", doc["trades"][0])
        doc, out = go(doc["trades"], reg(gone, back))
        self.assertNotIn("companyEvent", doc["trades"][0])
        self.assertEqual(len(out), 1)

    def test_terms_that_need_a_person_freeze_it_with_the_reason(self):
        why = "the buyer has two classes of shares and the filing's class is not settled"
        doc, _ = go(shares(), reg(ev("OLDC", "acquired", by="Buyer Inc.", byTicker="NEWC", deal={"cash": 10.0, "ratio": 0.8, "unclear": why})), {"NEWC": 50.0})
        self.assertTrue(ce.frozen(doc["trades"][0]))
        self.assertIn(why, doc["trades"][0]["companyEvent"]["why"])


class Bought(unittest.TestCase):
    CASH = ev("OLDC", "acquired", by="Buyer Inc.", deal={"cash": 50.0})

    def test_for_cash_closes_at_the_deals_price_on_its_day(self):
        doc, out = go(shares(), reg(self.CASH))
        t = doc["trades"][0]
        self.assertEqual((t["status"], t["exitPrice"], t["exitDate"], t["exitReason"]), ("closed", 50.0, "2026-12-18", "bought out"))
        self.assertEqual(t["pnl"], 998.0)                                        # 100 x (50 - 40) - 2 in fees
        self.assertEqual(bank(doc), 100998.0)
        self.assertEqual(ts.arith_exit_pl(t), t["pnl"])                          # the ledger's own arithmetic agrees
        self.assertEqual(len(out), 1)
        self.assertIn("Buyer Inc.", t["exitNote"])

    def test_a_short_is_covered_there(self):
        doc, _ = go(shares(direction="short"), reg(self.CASH))
        self.assertEqual(doc["trades"][0]["pnl"], -1002.0)
        self.assertEqual(ts.arith_exit_pl(doc["trades"][0]), -1002.0)

    def test_what_was_trimmed_before_stays_counted_once(self):
        t = shares(trims=[{"date": "2026-11-20", "shares": 20, "price": 45, "realized": 100.0}], realizedTrim=100.0)
        doc, _ = go(t, reg(self.CASH))
        self.assertEqual(doc["trades"][0]["pnl"], 1098.0)
        self.assertEqual(bank(doc), 101098.0)

    def test_an_option_is_worth_what_it_is_worth_at_the_price(self):
        for kind, strike, worth in (("call", 45.0, 5.0), ("call", 55.0, 0.0), ("put", 55.0, 5.0)):
            doc, _ = go(option(kind, strike), reg(self.CASH))
            t = doc["trades"][0]
            self.assertEqual((t["status"], t["optionExit"], t["exitPrice"]), ("closed", worth, 50.0))
            self.assertEqual(t["pnl"], tb.option_pnl(t, worth, fee_sides=2))

    def test_a_spread_too(self):
        legs = [{"side": "long", "type": "call", "strike": 45.0}, {"side": "short", "type": "call", "strike": 55.0}]
        doc, _ = go(option(optionLegs=legs, optionNet=3.0, optionWidth=10.0, optionStructure="bull_call_debit"), reg(self.CASH))
        self.assertEqual(doc["trades"][0]["optionExit"], 5.0)
        credit = [{"side": "short", "type": "put", "strike": 55.0}, {"side": "long", "type": "put", "strike": 45.0}]
        doc, _ = go(option("put", optionLegs=credit, optionNet=-4.0, optionWidth=10.0, optionCredit=True, optionStructure="bull_put_credit"), reg(self.CASH))
        self.assertEqual(doc["trades"][0]["optionExit"], -5.0)

    def test_for_shares_keeps_the_cost(self):
        e = ev("OLDC", "acquired", by="Buyer Inc.", byTicker="BUYR", deal={"ratio": 0.5})
        doc, out = go(shares(), reg(e), {"BUYR": 100.0})
        t = doc["trades"][0]
        self.assertEqual((t["status"], t["ticker"], t["shares"], t["entryPrice"], t["notional"]), ("open", "BUYR", 50.0, 80.0, 4000.0))
        self.assertEqual((t["stopPrice"], t["targetPrice"], t["tickerSince"]), (72.0, 112.0, "2026-12-18"))
        self.assertEqual(t["formerTickers"], [{"ticker": "OLDC", "until": "2026-12-18"}])
        self.assertEqual(bank(doc), 100000.0)
        self.assertIn("50 at 0.5", out[0])

    def test_cash_and_shares_add_up_to_the_deal(self):
        """What is booked and what is still open together are what the deal paid, a long and a short."""
        e = ev("OLDC", "merged", to="BUYR", toName="Buyer Inc.", deal={"cash": 20.0, "ratio": 0.3})
        for direction, sign in (("long", 1), ("short", -1)):
            doc, _ = go(shares(direction=direction), reg(e), {"BUYR": 100.0})
            t = doc["trades"][0]
            booked, still = ts.trim_total(t), sign * (100.0 - t["entryPrice"]) * t["shares"]
            self.assertAlmostEqual(booked + still, sign * 100 * (20 + 0.3 * 100 - 40), delta=0.02)
            self.assertAlmostEqual(t["shares"], 30.0)
            self.assertAlmostEqual(t["notional"], 4000.0 * 30 / 50, delta=0.02)      # the cost of the part that is still held
            t.update(status="closed", exitPrice=100.0, sharesAtExit=t["shares"])
            t["pnl"] = ts.arith_exit_pl(t)
            self.assertAlmostEqual(bank(doc) - 100000.0, sign * 1000.0 - 2.0, delta=0.03)

    def test_the_buyers_older_dividends_are_not_the_trades(self):
        e = ev("OLDC", "acquired", by="Buyer Inc.", byTicker="BUYR", deal={"ratio": 0.5})
        doc, _ = go(shares(), reg(e), {"BUYR": 100.0})

        class Store:
            def get(self, t, force=False):
                return {"splits": [{"exDate": "2026-11-20", "ratio": 2.0, "label": "2-for-1"}], "currency": "USD",
                        "dividends": [{"exDate": "2026-12-01", "amount": 1.0}, {"exDate": "2026-12-22", "amount": 1.0}]}
        ca.process(doc, Store(), DAY, log=lambda *a: None)
        t = doc["trades"][0]
        self.assertEqual((t["shares"], t["dividendIncome"], [d["exDate"] for d in t["dividends"]]), (50.0, 50.0, ["2026-12-22"]))

    def test_an_option_on_a_share_deal_delivers_the_package_until_expiry(self):
        e = ev("OLDC", "acquired", by="Buyer Inc.", byTicker="BUYR", deal={"cash": 20.0, "ratio": 0.3})
        doc, out = go(option(), reg(e), {"BUYR": 110.0})
        t = doc["trades"][0]
        self.assertTrue(ce.frozen(t))
        self.assertEqual((t["status"], t["lastPrice"], t["optionMarkSource"]), ("open", 53.0, "model on the merger's package"))
        self.assertGreater(t["optionMark"], 8.0)
        self.assertEqual(go([t], reg(e), {"BUYR": 110.0})[1], [])                  # said once
        doc, _ = go([t], reg(e), {"BUYR": 120.0}, today="2027-03-19")
        t = doc["trades"][0]
        self.assertEqual((t["status"], t["optionExit"], t["exitReason"]), ("closed", 11.0, "expiry"))


class NothingOnAGuess(unittest.TestCase):
    def frozen(self, trade, events, price=None):
        doc, out = go(trade, events, price)
        t = doc["trades"][0]
        self.assertTrue(ce.frozen(t), t)
        self.assertEqual((t["status"], t["lastPrice"]), ("open", trade["lastPrice"]))
        self.assertEqual(len(out), 1)
        self.assertEqual(go([t], events, price)[1], [])                            # nothing new to say or write the next pass
        return t["companyEvent"]["why"]

    def test_no_terms_terms_from_the_news_other_money_or_a_choice(self):
        self.assertIn("not on record", self.frozen(shares(), reg(ev("OLDC", "acquired"))))
        self.assertIn("only in the news", self.frozen(shares(), reg(ev("OLDC", "acquired", deal={"cash": 50.0, "basis": "news"}))))
        self.assertIn("only in the news", self.frozen(shares(), reg(ev("OLDC", "acquired", deal={"cash": 50.0, "source": None}))))
        self.assertIn("in CAD", self.frozen(shares(), reg(ev("OLDC", "acquired", deal={"cash": 50.0, "currency": "CAD"}))))
        self.assertIn("choose", self.frozen(shares(), reg(ev("OLDC", "acquired", deal={"cash": 50.0, "choice": True}))))
        self.assertIn("buyer's ticker", self.frozen(shares(), reg(ev("OLDC", "acquired", deal={"ratio": 0.5}))))

    def test_a_price_that_does_not_fit_the_last_one_needs_his_word(self):
        far = {"cash": 80.0}
        self.assertIn("too far apart", self.frozen(shares(), reg(ev("OLDC", "acquired", deal=far))))
        doc, _ = go(shares(), reg(ev("OLDC", "acquired", deal=dict(far, approved=True))))
        self.assertEqual(doc["trades"][0]["exitPrice"], 80.0)

    def test_the_buyer_without_a_price_waits(self):
        e = ev("OLDC", "acquired", byTicker="BUYR", deal={"ratio": 0.5})
        self.assertIn("not known yet", self.frozen(shares(), reg(e)))

    def test_it_settles_when_the_terms_arrive_and_thaws_when_the_record_is_corrected(self):
        doc, _ = go(shares(), reg(ev("OLDC", "acquired")))
        again, out = go(copy.deepcopy(doc["trades"]), reg(Bought.CASH))
        self.assertEqual((again["trades"][0]["status"], len(out)), ("closed", 1))
        self.assertNotIn("companyEvent", again["trades"][0])
        back, out = go(copy.deepcopy(doc["trades"]), reg())
        self.assertNotIn("companyEvent", back["trades"][0])
        self.assertIn("managed as usual", out[0])

    def test_an_unreadable_record_changes_nothing(self):
        for doc in (None, [], {"schema": "another"}):
            t = shares()
            self.assertEqual(ce.apply({"trades": [t]}, ce.Events(doc, DAY), DAY, None, log=lambda *a: None), [])
            self.assertEqual(t, shares())


class NewTicker(unittest.TestCase):
    def test_the_trade_carries_over_and_so_does_an_option(self):
        e = reg(ev("OLDC", "renamed", to="NEWC", toName="New Co."))
        for t0 in (shares(), option()):
            doc, out = go(copy.deepcopy(t0), e)
            t = doc["trades"][0]
            self.assertEqual((t["ticker"], t["name"], t["id"], t.get("shares"), t["entryPrice"]), ("NEWC", "New Co.", t0["id"], t0["shares"], t0["entryPrice"]))
            self.assertEqual(go([t], e)[1], [])

    def test_twice_in_a_row(self):
        e = reg(ev("AAA", "merged", "2026-11-10", to="BBB", deal={"ratio": 1.0}), ev("BBB", "renamed", "2026-12-06", to="CCC"),
                ev("AAA", "reassigned", "2026-12-20", name="Someone Else Ltd.", was="AAA Corp."))
        doc, out = go(shares("AAA"), e, {"BBB": 49.0})
        t = doc["trades"][0]
        self.assertEqual((t["ticker"], t["status"], len(out)), ("CCC", "open", 2))
        self.assertEqual([x["ticker"] for x in t["formerTickers"]], ["AAA", "BBB"])
        self.assertFalse(ce.frozen(t))

    def test_one_only_the_secs_list_saw_must_fit_the_price(self):
        """The list's 'other ticker of the same company' can be its preferred share."""
        e = reg(ev("OLDC", "renamed", to="OLDC-PA", checked=None, detected=DAY))
        for price, held in (({"OLDC-PA": 21.0}, True), ({}, True), ({"OLDC-PA": 50.0}, False)):
            doc, _ = go(shares(), e, price)
            self.assertEqual(ce.frozen(doc["trades"][0]), held, price)

    def test_a_ticker_passed_to_another_company_is_not_this_trades_price(self):
        doc, _ = go(shares(), reg(ev("OLDC", "reassigned", name="Photon Fund ETF", was="Oldco Lighting, Inc.")))
        self.assertIn("another company's", doc["trades"][0]["companyEvent"]["why"])

    def test_the_same_company_registered_again_is_nothing(self):
        e = reg(ev("BEP", "reassigned", name="Brookfield Renewable Partners Inc.", was="Brookfield Renewable Partners L.P."))
        doc, out = go(shares("BEP"), e)
        self.assertEqual((out, doc["trades"][0]), ([], shares("BEP")))
        self.assertFalse(ce.same_company("Luminar Technologies, Inc.", "Tema Photonics & Optical ETF"))
        self.assertFalse(ce.same_company("", "Anything Inc."))

    def test_bought_after_the_change_is_the_new_company(self):
        e = reg(ev("GOLDX", "renamed", "2025-05-09", to="B"), ev("GOLDX", "reassigned", "2025-12-02", name="Goldx Retail, Inc.", was="AMRKX"))
        doc, out = go(shares("GOLDX"), e)
        self.assertEqual(out, [])
        self.assertIsNone(e.stopped("GOLDX", DAY))
        self.assertIsNotNone(e.stopped("GOLDX", "2025-06-01"))


class Stopped(unittest.TestCase):
    def test_delisted_is_frozen_and_moves_to_a_real_quote_when_there_is_one(self):
        e = reg(ev("OLDC", "delisted", exchange="Nasdaq", otc="OLDCQ"))
        doc, _ = go(shares(), e)
        self.assertIn("no market price", doc["trades"][0]["companyEvent"]["why"])
        doc, _ = go(doc["trades"], e, {"OLDCQ": 0.4})
        self.assertEqual((doc["trades"][0]["ticker"], ce.frozen(doc["trades"][0])), ("OLDCQ", False))

    def test_a_fund_that_paid_its_holders_out(self):
        doc, _ = go(shares("FUND", last=20.0, entry=22.0), reg(ev("FUND", "delisted", deal={"cash": 19.6, "basis": "company"})))
        self.assertEqual((doc["trades"][0]["status"], doc["trades"][0]["exitPrice"]), ("closed", 19.6))

    def test_a_trade_opened_after_the_end_is_said_so(self):
        """PBRG: its fund stopped trading 10-19, the bot bought it 10-28."""
        doc, _ = go(shares("FUND", day="2026-10-28"), reg(ev("FUND", "delisted", "2026-10-19", deal={"cash": 49.0, "basis": "company"})))
        t = doc["trades"][0]
        self.assertEqual((t["status"], t["companyEvent"]["dead"]), ("open", True))
        self.assertEqual([f["check"] for f in la.audit(doc, now_iso=NOW)["findings"]], ["opened-after-stop"])

    def test_the_gate(self):
        e = reg(ev("A1", "acquired"), ev("B1", "renamed", to="B2"), ev("C1", "delisted"), ev("D1", "dropped"), ev("E1", "form", to="E1-USD"),
                ev("F1", "company-renamed"), ev("G1", "acquired", "2027-01-05"))
        self.assertEqual([t for t in ("A1", "B1", "B2", "C1", "D1", "E1", "F1", "G1", "ZZ") if e.stopped(t, DAY)], ["A1", "B1", "C1", "D1"])

    def test_left_the_list_without_a_reason_is_only_flagged(self):
        doc, _ = go(shares(), reg(ev("OLDC", "dropped", checked=None)))
        t = doc["trades"][0]
        self.assertEqual((ce.frozen(t), t["companyEvent"]["frozen"]), (False, False))
        self.assertEqual([f["check"] for f in la.audit(doc, now_iso=NOW)["findings"]], ["company-watch"])


class Audit(unittest.TestCase):
    def test_frozen_is_an_error_once_an_announced_deal_a_note_a_settled_trade_neither(self):
        p = {"symbol": "HELDC", "by": "Buyer Inc.", "cash": 60.0, "announced": "2026-12-01", "source": FILING, "text": "Buyer Inc. agreed to buy Heldc"}
        doc, _ = go([shares(), dict(shares("HELDC"), id="H"), dict(shares("GONE"), id="G"), dict(option(), id="O", ticker="GONE", optionStrike=30.0)],
                    reg(ev("OLDC", "acquired"), ev("GONE", "acquired", deal={"cash": 50.0}), pending=[p]))
        doc["trades"][0]["unpricedSince"] = "2026-12-18"
        a = la.audit(doc, now_iso=NOW)
        self.assertEqual([(f["check"], f["sev"], f["ticker"]) for f in a["findings"]],
                         [("company-event", "error", "OLDC"), ("deal-announced", "watch", "HELDC")])
        self.assertIn("$60 in cash a share", a["findings"][1]["detail"])
        self.assertEqual(go(doc["trades"], reg(ev("OLDC", "acquired"), pending=[p]))[1], [])


class AFloorTradersBook(unittest.TestCase):
    def market(self, events, prices=None):
        u = {t: {"price": p, "repo": None, "currency": "USD", "asOf": DAY + "T17:00:00Z", "name": t} for t, p in (prices or {}).items()}
        m = fb.Market(universe=u, fresh=u, date=DAY, now=datetime(2026, 12, 30, 17, 5, tzinfo=timezone.utc), sess={"open": True, "date": DAY, "label": "regular"},
                      realized_pnl=lambda p, x: round((x - p["entryPrice"]) * p["shares"] - p.get("fees", 0), 2), company=events,
                      company_price=lambda t, d=None: (prices or {}).get(t), lines=[])
        m.log = m.lines.append
        return m

    def test_settled_carried_frozen_and_not_bought(self):
        e = reg(Bought.CASH, ev("REN", "renamed", to="REN2"), ev("DEAD", "delisted"))
        m = self.market(e, {"REN2": 50.0, "DEAD": 49.5, "OLDC": 49.5, "FINE": 10.0})
        b = fb.Book("VINCE", m)
        b.doc["trades"] = [shares(), shares("REN"), shares("DEAD")]
        b.settle()
        keep = b.mark()
        self.assertEqual([(t["ticker"], t["status"]) for t in b.trades], [("OLDC", "closed"), ("REN2", "open"), ("DEAD", "open")])
        self.assertEqual([t["ticker"] for t in b.closed], ["OLDC"])
        self.assertEqual(keep, {"DEAD-1"})
        self.assertIsNone(b.sell(b.trades[2], "stop"))
        self.assertIsNone(b.trim(b.trades[2], 10, "limit"))
        self.assertIsNone(b.buy("OLDC", m.quote("OLDC"), 1000, "numbers"))
        self.assertIsNotNone(b.buy("FINE", m.quote("FINE"), 1000, "numbers"))
        self.assertEqual(b.bankroll, 100998.0)
        self.assertTrue(any("closed at $50.00" in x[2] for x in b.said))


REG = f"{fp.RAW}/TRAPP2-ANALYTICS/main/data/symbols/registry.json"


class TheWholePass(unittest.TestCase):
    """bot_runner.py from start to end, on a made-up market."""

    def journal(self, *trades):
        return {"schema": "valuatio-bot-training/v1", "bankroll": 100000.0, "startingBankroll": 100000.0, "trades": list(trades), "openPositions": [],
                "equityCurve": [{"date": "2026-12-29", "value": 100000.0}], "learnedWeights": {}}

    def doc(self, *events, pending=()):
        by = {}
        for e in events:
            by.setdefault(e["symbol"], {"events": []})["events"].append(e)
        return {"schema": ce.SCHEMA, "asOf": fp.NOW, "symbols": by, "pending": list(pending)}

    def run_it(self, files, journal, now=fp.NOW, on=()):
        with tempfile.TemporaryDirectory() as d:
            fp.tree(d, journal, on)
            log = fp.run_pass(d, files, now)
            data = Path(d) / "data"
            audit = data / "ledger_audit.json"
            return log, (data / "bot_training_data.json").read_bytes(), json.loads(audit.read_text()) if audit.exists() else {}, fp.books(d)

    def test_a_record_with_nothing_on_her_names_leaves_the_journal_as_it_was(self):
        held = shares("XLU", 59.0, 50.0, 59.5, stopPrice=50.0, targetPrice=80.0)
        a = self.run_it(fp.world(), self.journal(held))[1]
        b = self.run_it(dict(fp.world(), **{REG: self.doc(ev("ZZZZ", "acquired"), ev("QQQ", "form", to="^NDX"))}), self.journal(held))[1]
        self.assertEqual(a, b)

    def test_open_trades_are_settled_carried_or_frozen_and_stopped_names_not_bought(self):
        files = dict(fp.world(), **{REG: self.doc(
            ev("OLDC", "acquired", by="Buyer Inc.", deal={"cash": 50.0}), ev("OLDS", "acquired", "2026-12-28", byTicker="TCHB", deal={"ratio": 1.0}),
            ev("OLDX", "renamed", to="XLV"), ev("NOPE", "acquired"), ev("TCHA", "acquired", "2026-12-29"))})
        log, raw, audit, books = self.run_it(files, self.journal(
            shares(), dict(shares("OLDS", 48.0, 10.0, 50.0), id="S"), dict(shares("OLDX", 145.0, 10.0, 149.0), id="X"), dict(shares("NOPE"), id="N")), on=("VINCE",))
        by = {t["id"]: t for t in json.loads(raw)["trades"]}
        self.assertEqual((by["OLDC-1"]["status"], by["OLDC-1"]["pnl"]), ("closed", 998.0))
        self.assertEqual((by["S"]["ticker"], by["S"]["status"], by["S"]["lastPrice"]), ("TCHB", "open", 50.0))
        self.assertEqual((by["X"]["ticker"], by["X"]["lastPrice"]), ("XLV", 150.0))
        self.assertTrue(ce.frozen(by["N"]))
        self.assertIn("NOPE long → FROZEN at its last price ($49.50)", log)
        self.assertIn("company events: 5 tickers with a history", log)
        self.assertEqual([f["check"] for f in audit["findings"] if f["sev"] == "error"], ["company-event"])
        self.assertEqual(json.loads(raw)["bankroll"], audit["ledger"])
        self.assertIn("TCHA (TCHA Corp. was bought by another company on 2026-12-29)", log)      # VAL's scan leaves it out
        self.assertNotIn("TCHA", [t["ticker"] for b in books.values() for t in b["trades"]])        # and so does VINCE, who would buy it

    def test_with_the_market_closed_it_is_still_written(self):
        files = dict(fp.world(), **{REG: self.doc(ev("OLDC", "acquired", deal={"cash": 50.0}))})
        log, raw, _, _ = self.run_it(files, self.journal(shares()), now="2026-12-30T11:00:00Z")
        self.assertIn("1 company event(s), no trades", log)
        self.assertEqual(json.loads(raw)["trades"][0]["status"], "closed")


if __name__ == "__main__":
    unittest.main()
