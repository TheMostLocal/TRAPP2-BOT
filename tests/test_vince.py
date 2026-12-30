# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   tests/test_vince.py
#  z360 - VINCE's rules, one by one (config/floor/mandates.json, approved 12-30): which bank and which tech company has the
#  right numbers and how they are read, what counts as a reason at the top, the 10 sessions he waits, sizes and limits, the
#  written case, and every way out. Companies and people here are made up.
#  Run: python -m unittest discover -s tests
# ============================================================
import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "pipeline"), str(ROOT / "tests")]
import floor_book as fb  # noqa: E402
import floor_pass as fp  # noqa: E402
import floor_traders as ft  # noqa: E402
import trader_vince as tv  # noqa: E402
from test_floor_traders import market  # noqa: E402

R = ft.load_mandates()[0]["VINCE"]
DAY = "2026-12-30"
ago = lambda n, day=DAY: fp.back(day, n)


def bank(price=40.0, **kw):
    """(row, fin, fundamentals): 50M shares, $1.6B of equity, $0.1B of it goodwill -> $1.5B tangible; $40 is 1.33 x."""
    fin, fu = fp.bank_files(**kw)
    return {"price": price, "marketcapUSD": price * 50e6, "closeYest": price, "industry": "Banks - Regional", "sector": "Financial Services"}, fin, fu


def bf(u=None, fin=None, fu=None, second=None, **kw):
    a, b, c = bank(**kw)
    return tv.bank_figures(dict(a, **(u or {})), fin or b, fu or c, second, DAY, R)


class Banks(unittest.TestCase):
    def test_the_three_numbers(self):
        f = bf()
        self.assertEqual((f["ok"], round(f["ret"], 4), round(f["ptb"], 4), f["why"]), (True, 0.15, 1.3333, ""))
        for kw, word in (({"ret": 0.119}, "earns 11.9 %"), ({"price": 52.0}, "costs 1.73x"), ({"growth": -0.01}, "not higher than a year ago")):
            f = bf(**kw)
            self.assertFalse(f["ok"], kw)
            self.assertIn(word, f["why"])

    def test_it_is_the_common_holders_book(self):
        fu = bank()[2]
        f = bf(fu=dict(fu, b={"pref": 3e8}))                                                         # $0.3B of preferred stock on the filing
        self.assertEqual((round(f["book"] / 1e9, 3), f["ok"]), (1.2, True))
        self.assertIn("$0.30B of preferred stock left out, as filed", f["facts"][3]["value"])
        u = {"pbYahoo": 40.0 / 25.0, "closeYest": 40.0}                                              # Yahoo: $25 a share of book on 50M shares = $1.25B; the filing's line reads 0
        f = bf(u=u)
        self.assertEqual(round(f["book"] / 1e9, 3), 1.15)
        self.assertIn("the filed line reads 0", f["facts"][3]["value"])
        self.assertEqual(round(bf(u={"pbYahoo": 40.0 / 31.5, "closeYest": 40.0})["book"] / 1e9, 3), 1.5)     # 1.6 % apart: rounding, not preferred stock

    def test_and_the_common_holders_profit_never_more_than_was_reported(self):
        _, fin, fu = bank()                                                                          # reported: $225M, 15 % of $1.5B
        self.assertEqual(round(bf(fu=dict(fu, t={"eps": 4.0}))["ret"], 4), round(200 / 1500, 4))     # $4 on 50M shares: the rest went to preferred stock
        self.assertEqual(round(bf(fu=dict(fu, dil=[60e6]))["ret"], 4), 0.15)                         # shares issued in a purchase: $270M was never made
        self.assertEqual(round(bf(fu={})["ret"], 4), 0.15)                                           # no figure a share on file: the reported profit

    def test_goodwill_the_filing_leaves_out_comes_from_the_second_source(self):
        fin = bank()[1]
        for q in fin["balanceQuarterly"]:
            q["goodwill"] = None
        self.assertEqual(round(bf(fin=fin)["book"] / 1e9, 3), 1.6)
        self.assertIn("no goodwill line in either source", bf(fin=fin)["facts"][3]["value"])
        f = bf(fin=fin, second={"balanceQuarterly": [{"date": q["date"], "goodwill": 4e8} for q in fin["balanceQuarterly"]]})
        self.assertEqual(round(f["book"] / 1e9, 3), 1.2)
        self.assertIn("goodwill from the second source", f["facts"][3]["value"])

    def test_two_quarters_in_a_row(self):
        self.assertTrue(bf(eq=[1.50e9, 1.55e9, 1.60e9, 1.4e9, 1.4e9, 1.4e9])["falling"])
        self.assertFalse(bf(eq=[1.50e9, 1.55e9, 1.52e9, 1.4e9, 1.4e9, 1.4e9])["falling"])

    def test_what_is_missing_or_old_never_passes(self):
        fin = bank()[1]
        self.assertFalse(tv.bank_figures(bank()[0], None, None, None, DAY, R)["ok"])
        self.assertFalse(tv.bank_figures(bank()[0], fin, bank()[2], None, "2027-06-01", R)["ok"])      # a balance sheet from September
        self.assertFalse(bf(u={"marketcapUSD": None})["ok"])
        self.assertFalse(tv.bank_figures(bank()[0], {"balanceQuarterly": fin["balanceQuarterly"]}, {}, None, DAY, R)["ok"])     # no profit on file
        self.assertFalse(bf(eq=[1.6e9, 1.5e9, 1.4e9])["ok"])                                         # no figure a year ago


def tf(second=None, mc=6e9, **kw):
    fu = fp.tech_row(**{k: v for k, v in kw.items() if k in ("rev", "growth", "margin", "cash", "end")})
    fu.update({k: v for k, v in kw.items() if k in ("use", "q", "te")})
    return tv.tech_figures({"price": 100.0, "marketcapUSD": mc}, fu, second, DAY, R)


def statements(fcf, end="2026-09-30"):
    return {"cashflowQuarterly": [{"date": d, "operatingCashFlow": fcf / 4 + 1e7, "capitalExpenditure": -1e7} for d in (end, "2026-06-30", "2026-03-31", "2025-12-31")]}


class Tech(unittest.TestCase):
    def test_the_three_numbers(self):
        f = tf()
        self.assertEqual((f["ok"], f["growth"], f["margin"], f["yld"]), (True, 0.2, 0.2, 0.05))
        for kw, word in (({"growth": 0.09}, "sales grew 9.0 %"), ({"margin": 0.09}, "operating margin is 9.0 %"), ({"cash": 1.7e8}, "free cash flow is 2.8 %")):
            f = tf(**kw)
            self.assertFalse(f["ok"], kw)
            self.assertIn(word, f["why"])

    def test_the_lower_cash_flow_counts_when_the_sources_disagree(self):
        self.assertIn("both sources agree", tf(statements(3.1e8))["facts"][2]["value"])
        f = tf(statements(1.5e8))
        self.assertEqual((f["ok"], f["yld"]), (False, 0.025))
        self.assertIn("the lower one counts", f["facts"][2]["value"])
        self.assertEqual(tf(statements(9e8))["yld"], 0.05)
        self.assertIn("one source", tf(statements(3e8, end="2026-03-31"))["facts"][2]["value"])

    def test_figures_the_sources_dispute_are_not_used(self):
        self.assertIn("disagree on its sales", tf(use={})["why"])
        self.assertFalse(tf(q=["fx"])["ok"])
        self.assertFalse(tf(te={"capex": "2026-03-31"})["ok"])
        self.assertFalse(tf(end="2026-05-31")["ok"])                                                 # over 200 days old
        self.assertFalse(tv.tech_figures({"price": 1.0}, None, None, DAY, R)["ok"])


def boss(n, action="appointed", titles=("CFO",), name="Pat Doe", key="doe pat", **kw):
    return dict({"name": name, "action": action, "titles": list(titles), "filed": ago(n), "key": key}, **kw)


def buy(n, owner="A. Smith", dollars=50000.0, role="Director", **kw):
    return dict({"date": ago(n), "owner": owner, "role": role, "code": "P", "shares": dollars / 10, "price": 10.0}, **kw)


def top(k502=(), tx=(), events=(), seen=None):
    return tv.reason_at_top({"k502": list(k502), "insiderTx": list(tx), "events": list(events), "k502Seen": seen or {}}, market(day=DAY), R)


class ReasonAtTheTop(unittest.TestCase):
    def test_a_new_boss_counts_after_ten_sessions_and_for_a_year(self):
        self.assertEqual((top([boss(10)])["kind"], top([boss(9)])["kind"]), ("boss", None))
        self.assertIsNone(top([boss(10)])["wait"])                                                   # the tenth session is the first he may buy on
        self.assertIn("9 sessions ago", top([boss(9)])["wait"])
        self.assertEqual((top([boss(245)])["kind"], top([boss(260)])["kind"]), ("boss", None))
        for t in ("CEO", "Chief Executive Officer", "President", "co-CEO", "Chief Financial Officer"):
            self.assertEqual(top([boss(30, titles=[t])])["kind"], "boss", t)
        for t in ("Director", "Chief Accounting Officer", "Vice President", "President of Retail"):
            self.assertIsNone(top([boss(30, titles=[t])])["kind"], t)

    def test_an_interim_one_or_one_who_left_again_does_not(self):
        self.assertIsNone(top([boss(30, interim=True)])["kind"])
        self.assertIsNone(top([boss(90), boss(20, "resigned")])["kind"])
        self.assertIsNone(top([boss(30, "resigned")])["kind"])                                       # a boss leaving is not a new boss

    def test_news_of_any_kind_at_the_top_makes_him_wait(self):
        self.assertIsNotNone(top([boss(60), boss(3, "resigned", ["CEO"], "Lee Roe", "roe lee")])["wait"])
        ev = {"date": ago(4), "items": ["5.02", "9.01"], "acc": "0001"}
        r = top([boss(60)], events=[ev])
        self.assertIn("hasn't been read yet", r["wait"])
        self.assertIsNone(top([boss(60)], events=[ev], seen={"0001": 1})["wait"])
        r = top([], events=[dict(ev, date=ago(40))])
        self.assertEqual((r["wait"], len(r["unread"])), (None, 1))                                   # old and unread: he can go on, and the trade says so

    def test_insiders(self):
        self.assertEqual(top(tx=[buy(20), buy(25, "B. Jones")])["kind"], "insiders")
        self.assertIsNone(top(tx=[buy(20)])["kind"])                                                 # one director is not two people
        self.assertEqual(top(tx=[buy(20, role="Chief Executive Officer")])["kind"], "insiders")      # but one CEO is enough
        self.assertIsNone(top(tx=[buy(20), buy(25, "B. Jones", 900.0)])["kind"])                     # $900 is not a buy
        self.assertIsNone(top(tx=[buy(20), buy(25, "Big Fund LP", 5e6, "10% owner")])["kind"])       # nor is a fund that owns 10 %
        self.assertIsNone(top(tx=[buy(20), buy(25, "B. Jones", code="A")])["kind"])                  # nor is a grant
        self.assertIsNone(top(tx=[buy(70), buy(75, "B. Jones")])["kind"])                            # over 90 days ago
        r = top(tx=[buy(3), buy(5, "B. Jones")])
        self.assertEqual(r["kind"], None)
        self.assertIn("insiders bought", r["wait"])

    def test_the_case_says_who_sold(self):
        tx = [buy(20, role="CEO"), buy(30, "C. Lane", 4e6, code="S"), buy(31, "D. Moore", 5e6, code="S"), buy(32, "E. Ray", 400.0, code="S")]
        self.assertEqual(top(tx=tx)["sold"], "2 insiders sold $9.0M on the open market in the last 90 days")
        self.assertEqual(top(tx=tx)["kind"], "insiders")                                             # the rule asks who bought; he writes down the rest
        b = go(scene(sec={"TCHA": {"k502": [], "events": [], "insiderTx": tx}}))
        t = next(t for t in b.open() if t["ticker"] == "TCHA")
        self.assertIn("Against it: 2 insiders sold $9.0M", " ".join(t["case"]["see"]))
        self.assertIsNone(top(tx=[buy(20)])["sold"])

    def test_no_file_means_no_reason_and_no_fault(self):
        r = tv.reason_at_top(None, market(day=DAY), R)
        self.assertEqual((r["kind"], r["wait"], r["unread"]), (None, None, []))


def scene(day=DAY, banks=("BNKA",), techs=("TCHA",), sec=None, fin=None, fund=None, prices=None, scores=None, hh=17, mm=5, **kw):
    """A market with these banks and tech companies in it, all with the right numbers unless fin / fund say otherwise."""
    px = {**{b: 40.0 for b in banks}, **{t: 100.0 for t in techs}, **(prices or {})}
    m = market(px, day=day, hh=hh, mm=mm)
    files = {f"{fp.RAW}/TRAPP2-ANALYTICS/main/data/derived/fundamentals.json": {"tickers": {}}}
    for t, u in m.universe.items():
        is_bank = t in banks
        u.update(ticker=t, repo="TRAPP2-4" if is_bank else "TRAPP2-2", country="United States", assetClass="Equity", isetf="false", closeYest=u["price"],
                 marketcapUSD=2e9 if is_bank else 6e9, industry="Banks - Regional" if is_bank else "Software", sector="Financial Services" if is_bank else "Technology")
        f, fu = fp.bank_files()
        files[f"{fp.RAW}/TRAPP2-ANALYTICS/main/data/fin/{t}.json"] = (fin or {}).get(t, f if is_bank else None)
        files[f"{fp.RAW}/TRAPP2-ANALYTICS/main/data/derived/fundamentals.json"]["tickers"][t] = (fund or {}).get(t, fu if is_bank else fp.tech_row())
        files[f"{fp.RAW}/TRAPP2-ANALYTICS/main/data/sec/{t}.json"] = (sec or {}).get(t, {"k502": [], "events": [], "insiderTx": []})
    m.raw = fp.RAW
    m.asked = []
    m.fetch_json = lambda url, timeout=30: (m.asked.append(url), copy.deepcopy(files.get(url)))[1]
    m.history = lambda t, repo: fp.closes(day, px[t], n=60)
    m.management = lambda t: (scores or {}).get(t)
    m.no_long_items = {"1.03": "bankruptcy"}
    m.__dict__.update(kw)
    return m


def go(m, doc=None, on=True, kind="session"):
    b = fb.Book("VINCE", m, doc, 100000.0, {k: R.get(k) for k in ft.LIMITS if R.get(k) is not None})
    tv.run(b, m, R, on=on, kind=kind)
    return b


NEW_CFO = {"k502": [boss(30)], "events": [], "insiderTx": []}


class APass(unittest.TestCase):
    def test_five_percent_with_a_reason_half_without_and_the_case_is_on_the_trade(self):
        b = go(scene(sec={"TCHA": NEW_CFO}, scores={"TCHA": [61, "steady", 9]}))
        t = {x["ticker"]: x for x in b.open()}
        self.assertEqual((t["TCHA"]["allocationPct"], t["BNKA"]["allocationPct"]), (5.0, 2.5))
        self.assertEqual((t["TCHA"]["stopPrice"], t["TCHA"]["boss"]["who"], t["TCHA"]["setup"], t["BNKA"]["setup"]), (88.0, "Pat Doe", "tech, new boss", "bank, numbers only"))
        c = t["TCHA"]["case"]
        self.assertIn("a new CFO, Pat Doe", " ".join(c["see"]))
        self.assertIn("Management score 61", " ".join(c["see"]))
        self.assertEqual(c["wrongIf"], ["the price at $88.00, 12 % lower", "Pat Doe leaves", "the management score under 45", "sales growth under 5 %", "12 months without being right"])
        self.assertIn("its tangible book falls 2 quarters in a row", t["BNKA"]["case"]["wrongIf"])
        self.assertLessEqual(max(x["notional"] * 0.12 for x in t.values()), 600.0)                   # 0.6 % of the book at most on a trade
        self.assertEqual({n["t"]: n["state"] for n in b.doc["look"]["names"]}, {"TCHA": "bought", "BNKA": "bought"})
        self.assertEqual([[what for what, _ in n["facts"]] for n in b.doc["look"]["names"] if n["t"] == "TCHA"], [["sales, twelve months", "operating margin", "free cash flow over market value"]])      # each figure with its name

    def test_once_a_session_three_at_most_and_the_lighter_half_first(self):
        banks, techs = [f"BK{i}" for i in range(4)], [f"TC{i}" for i in range(4)]
        m = scene(banks=banks, techs=techs)
        b = go(m)
        self.assertEqual(sorted({t["group"] for t in b.open()}), ["bank", "tech"])
        self.assertEqual(len(b.open()), 3)
        n = len(m.asked)
        b = go(scene(banks=banks, techs=techs, mm=35), b.doc)                                        # half an hour later: no second look
        self.assertEqual(len(b.open()), 3)
        self.assertGreater(n, 0)
        b = go(scene(day="2026-12-31", banks=banks, techs=techs), b.doc)
        self.assertEqual(len(b.open()), 6)

    def test_half_the_book_in_banks_and_eighteen_names_at_most(self):
        banks = [f"BK{i:02d}" for i in range(30)]
        sec = {t: NEW_CFO for t in banks}
        doc, days = None, fp.sessions("2027-01-29", 20)
        for d in [x for x in days if x >= DAY]:
            b = go(scene(day=d, banks=banks, techs=("TCHA",), sec=sec), doc)
            doc = b.doc
        self.assertLessEqual(sum(b.worth(t) for t in b.open() if t["group"] == "bank") / b.value, 0.5 + 1e-9)
        self.assertEqual(len([t for t in b.open() if t["group"] == "bank"]), 10)
        techs = [f"TC{i:02d}" for i in range(30)]
        for d in [x for x in fp.sessions("2027-02-26", 20) if x > days[-1]]:
            b = go(scene(day=d, banks=banks, techs=["TCHA"] + techs, sec=sec), doc)
            doc = b.doc
        self.assertEqual(len(b.open()), 18)
        self.assertGreaterEqual(b.cash, 0)

    def test_what_keeps_a_name_out(self):
        for kw, word in (({"scores": {"TCHA": [44, "weak", 5]}}, "management score 44"),
                         ({"filings": lambda t: {"red30": ["1.03"]}}, "bankruptcy"),
                         ({"renamed": lambda u: True}, "the company behind the symbol changed"),
                         ({"sec": {"TCHA": {"k502": [boss(3)], "events": [], "insiderTx": []}}}, "waits:"),
                         ({"history": lambda t, r: fp.closes(DAY, 100.0, n=12)}, "sessions of price history")):
            b = go(scene(banks=("ZZZ",), fund={"ZZZ": {}}, fin={"ZZZ": {}}, **kw))
            self.assertEqual(b.trades, [], kw)
            self.assertIn(word, b.doc["look"]["names"][0]["state"])

    def test_only_american_regional_banks_and_tech_big_enough_to_trade(self):
        m = scene(banks=("BNKA", "BIGB", "EURO", "TINY"), techs=("TCHA", "THIN", "FUND"))
        m.universe["BIGB"]["industry"] = "Banks - Diversified"
        m.universe["EURO"]["country"] = "Germany"
        m.universe["TINY"]["marketcapUSD"] = 9e8
        m.universe["THIN"]["dv20USD"] = 4e6
        m.universe["FUND"]["isetf"] = "true"
        self.assertEqual({t["ticker"] for t in go(m).open()}, {"BNKA", "TCHA"})

    def test_a_quote_over_thirty_minutes_old_is_not_bought(self):
        m = scene()
        m.fresh = {"BNKA": m.universe["BNKA"]}
        b = go(m)
        self.assertEqual({t["ticker"] for t in b.open()}, {"BNKA"})
        self.assertIn("no quote under 30 minutes old", [n["state"] for n in b.doc["look"]["names"]])

    def test_a_book_that_is_missing_is_not_taken_for_a_market_without_banks(self):
        b = go(scene(banks=()))
        self.assertEqual((b.trades, b.state.get("looked")), ([], None))
        b = go(scene())
        b = go(scene(day="2026-12-31"), b.doc)                                                       # holding the only bank there is is something else
        self.assertEqual(b.state["looked"], "2026-12-31")

    def test_when_the_figures_cannot_be_read_he_looks_again_at_the_next_pass(self):
        m = scene()
        m.fetch_json = lambda url, timeout=30: None
        b = go(m)
        self.assertEqual((b.trades, b.state.get("looked")), ([], None))
        self.assertEqual(len(go(scene(mm=35), b.doc).open()), 2)


class WaysOut(unittest.TestCase):
    def setUp(self):
        self.doc = go(scene(sec={"TCHA": NEW_CFO}, scores={"TCHA": [61, "steady", 9], "BNKA": [58, "watch", 9]})).doc

    def out(self, day="2027-01-05", **kw):
        kw.setdefault("sec", {"TCHA": NEW_CFO})
        b = go(scene(day=day, **kw), copy.deepcopy(self.doc))
        return {t["ticker"]: (t["status"], t["exitReason"]) for t in b.trades}, b

    def test_nothing_is_wrong(self):
        self.assertEqual(self.out()[0], {"TCHA": ("open", "open"), "BNKA": ("open", "open")})

    def test_twelve_percent_down_at_any_pass(self):
        x, b = self.out(prices={"TCHA": 88.1})
        self.assertEqual(x["TCHA"][0], "open")
        x, b = self.out(prices={"TCHA": 87.9}, entries_open=False, hh=14, mm=35)                     # 09:35: stops don't wait for 10:00
        self.assertEqual(x["TCHA"], ("closed", "stop"))
        self.assertAlmostEqual(b.trades[0]["pnl"], -12.1 * 50 - 2.5, places=2)

    def test_the_boss_leaves(self):
        gone = {"k502": NEW_CFO["k502"] + [dict(boss(30), action="resigned", filed="2027-01-04")], "events": [], "insiderTx": []}
        self.assertEqual(self.out(sec={"TCHA": gone})[0]["TCHA"], ("closed", "boss-left"))
        other = {"k502": NEW_CFO["k502"] + [dict(boss(30), action="resigned", filed="2027-01-04", key="roe lee", name="Lee Roe")], "events": [], "insiderTx": []}
        self.assertEqual(self.out(sec={"TCHA": other})[0]["TCHA"][0], "open")                       # someone else, not the one he bought for

    def test_the_management_score(self):
        self.assertEqual(self.out(scores={"BNKA": [44.9, "weak", 9]})[0]["BNKA"], ("closed", "management"))
        self.assertEqual(self.out(scores={"BNKA": [45, "watch", 9]})[0]["BNKA"][0], "open")
        self.assertEqual(self.out(scores={})[0]["BNKA"][0], "open")                                 # no score today: nothing is sold on a gap

    def test_the_numbers_break(self):
        fin, fu = fp.bank_files(eq=[1.50e9, 1.55e9, 1.60e9, 1.4e9, 1.4e9, 1.4e9])
        self.assertEqual(self.out(fin={"BNKA": fin})[0]["BNKA"], ("closed", "numbers-broke"))
        self.assertEqual(self.out(fund={"TCHA": fp.tech_row(growth=0.049)})[0]["TCHA"], ("closed", "numbers-broke"))
        self.assertEqual(self.out(fund={"TCHA": fp.tech_row(growth=0.06)})[0]["TCHA"][0], "open")   # under 10 % he wouldn't buy it, he still holds it
        self.assertEqual(self.out(fin={"BNKA": None}, fund={"TCHA": None, "BNKA": None})[0], {"TCHA": ("open", "open"), "BNKA": ("open", "open")})

    def test_a_year(self):
        self.assertEqual(self.out(day="2027-12-28")[0]["BNKA"][0], "open")
        self.assertEqual(self.out(day="2027-12-30", fin={"BNKA": None}, fund={"TCHA": None, "BNKA": None})[0]["BNKA"], ("closed", "time"))

    def test_what_he_sold_he_leaves_alone_for_63_sessions(self):
        _, b = self.out(prices={"TCHA": 87.0})
        sold = b.trades[0]["exitDate"]
        far = fp.sessions("2027-06-30", 200)
        near, later = [d for d in far if d > sold][60], [d for d in far if d > sold][63]
        for day, n in ((near, 0), (later, 1)):
            fresh = {"TCHA": {"k502": [], "events": [], "insiderTx": []}}
            row = fp.tech_row(end=[d for d in ("2026-12-31", "2027-03-31") if d < day][-1])
            c = go(scene(day=day, sec=fresh, fund={"TCHA": row}), copy.deepcopy(b.doc))
            self.assertEqual(sum(1 for t in c.open() if t["ticker"] == "TCHA"), n, day)

    def test_no_price_no_sale_and_he_says_so(self):
        m = scene(day="2027-01-05", scores={"BNKA": [30, "weak", 9]}, sec={"TCHA": NEW_CFO})
        m.fresh = {"TCHA": m.universe["TCHA"]}
        b = go(m, copy.deepcopy(self.doc))
        self.assertEqual(next(t for t in b.trades if t["ticker"] == "BNKA")["status"], "open")
        self.assertIn("out as soon as there is a price", " ".join(s for _, _, s in b.said))

    def test_switched_off_his_exits_run_and_he_looks_at_nothing_new(self):
        m = scene(day="2027-01-05", techs=("TCHA", "TCHB"), prices={"BNKA": 34.0}, sec={"TCHA": NEW_CFO})
        b = go(m, copy.deepcopy(self.doc), on=False)
        self.assertEqual([t["ticker"] for t in b.open()], ["TCHA"])


if __name__ == "__main__":
    unittest.main()
