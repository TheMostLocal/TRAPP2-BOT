# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/ledger_audit.py
#  z234 - THE LEDGER AUDIT: every time the runner writes the journal it checks the whole book against what can be true,
#  and writes data/ledger_audit.json. TRAPP2-ANALYTICS' Market Wrap turns each finding into a Review card ("Bot ledger
#  audit") and a line in the report, so a bad record is caught the day it is written, not found weeks later.
#  On its own: python pipeline/ledger_audit.py [path to bot_training_data.json]  (writes data/ledger_audit.json).
#
#  ERRORS - the ledger holds something that can't be true:
#    loss-beyond-max    a defined-risk trade lost more than it could: an option bought (a debit spread, a call / put)
#                       more than its premium + fees; a long share position more than its cost (EOG 12-02: -103 %)
#    exit-impossible    an option exit at a value it can't have: a debit spread below 0 or above its width, a credit
#                       spread above 0 or below minus its width, a bought option below 0 (EOG: -0.15/sh)
#    stop-on-bad-quote  an option stop while the stock was flat or moving the position's way since the last mark, the
#                       quote falling far more than the bot's model at that stock move allows (25 % of a spread's width /
#                       of a single option's premium), no earnings in between (A 11-09, EOG 12-02)
#    pnl-mismatch       a closed trade's P/L doesn't follow from its own entry, exit and size (options: the spread / premium
#                       arithmetic with entry + exit commissions; shares: trade_sync.arith_exit_pl, z117)
#    dead-round-trip    a share trade held 3+ sessions that closed at exactly its entry price - a quote nobody traded
#                       (SSNLF 10-17 -> 11-18 at 65.209999)
#    open-dead-quote    an open share position frozen on a dead quote by the runner, or still at exactly its entry price
#                       after DEAD_SESSIONS+ sessions (SSNLF 12-01)
#    open-unpriced      an open position with no price for 2+ sessions (PBRG since 11-27)
#    bankroll-mismatch  the stored bankroll isn't the ledger: start + capital + trims + closed exits + dividends
#    journal-integrity  a trade id twice; a closed trade with no exit date / price / P/L; a status not open / closed / void
#  WATCH - worth a look, often explained:
#    exit-off-model     an option exit far from the bot's model at that day's stock price (the model keeps the entry
#                       volatility, so a volatility move can explain it): a spread > 25 % of its width; a single option
#                       > 50 % of its premium and > $1 a share
#    exit-stale-quote   an option exit priced from a chain fetched on an earlier day than the exit (XOM 11-02 from
#                       Friday night's chain) - z234's runner no longer does this
#    stop-after-earnings  as stop-on-bad-quote with an earnings date between the two marks (a volatility crush can do it)
#  z250 (the 12-22 1020 ET report's two errors, read to the bottom):
#    exit-no-bid (error)  a single option closed at its own mark from a chain - the runner sells at the bid and falls back
#                       to the mid only when the chain has no bid, so exit == mark means there was nothing to sell into.
#                       Until z250 TRAPP2-OPTIONS averaged a missing bid as 0: A 11-09's "5.60" was half an ask near 11.20.
#                       It replaces stop-on-bad-quote for that trade (one finding, the cause).
#    the stop check pairs each mark with its own quote: a pass that re-used an earlier day's chain (A 11-09 on Friday
#    night's chain, GME 12-09 on 12-08's) is skipped for the last same-day mark, whose stock price belongs to its quote;
#    and earnings are looked for in the WHOLE window between the two quotes' fetch times, from every date known - the
#    trade's own catalysts (estimates), the runner's calendar (last / next) and each 8-K Item 2.02 (results of operations)
#    in TRAPP2-ANALYTICS data/sec/<T>.json, kept in the audit file (earningsSeen) so a date isn't lost when the 8-K list
#    rolls on. GME 12-09 was a stop the morning after its 12-08 4:36 PM ET results (8-K 0001326380-26-000074): the
#    trade's calendar said 12-07, the review that stopped it had no date, so the audit called a volatility crush a bad
#    quote. It is a stop-after-earnings (watch) now.
#  z256 - fillCost (shadow, the ledger unchanged): closed share trades' costs as booked (5 bps of the entry notional only -
#    a full close books no exit side, a trim does) against 5 bps a side and against QUANT's half spread from the name's
#    20-day dollar volume on both sides (trade_book.half_spread_bps, the same formula). Switching is the owner's call.
#  z259 - the SEC filing names the earnings day (owner 12-22: SEC is the source of truth): an 8-K Item 2.02 for a date the
#    calendar also gives takes over that row's label (the calendar's release time stays when it has one - an 8-K carries
#    a date only). Live check #871: GME 12-08 read 'calendar (last)' - the calendar's row came first in the runner's list
#    and in the kept file, and the merge kept the first source. Now '8-K Item 2.02 (0001326380-26-000074)'.
#  z371 - a company that was bought, merged, renamed or delisted while a trade was open (company_events.py):
#    company-event (error)     the trade is frozen: the deal's terms aren't confirmed, or there is no market price for it
#    opened-after-stop (error) the trade was opened after its company had stopped trading (PBRG 10-28) - no such fill
#    company-watch (watch)     its ticker left the SEC's list or its exchange, and nothing says why yet
#    deal-announced (watch)    a deal for a held company is announced and not closed: what it pays, when, the filing
#    a trade those terms settled isn't held against the option model: it was closed at the deal's value, not at a quote.
#  A trade the owner corrected (config/trade_corrections.json - corrections.py) isn't raised for what was corrected; a
#  busted (void) trade is counted, not checked.
# ============================================================
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import risk_book as rb       # noqa: E402
import trade_book as tb      # noqa: E402
import trade_sync as ts      # noqa: E402

BUILD = "z371"
ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "data" / "bot_training_data.json"
OUT = ROOT / "data" / "ledger_audit.json"
START = 100000.0
TOL = 1.0                        # dollars - rounding, fees
FORCED = ("not-shortable",)
BULL = {"bull_call_debit": 1, "bull_put_credit": 1, "bear_put_debit": -1, "bear_call_credit": -1}
STOP_GAP = 0.25                  # stop-on-bad-quote: the quote's fall beyond the model's, as a share of width / premium
MODEL_SPREAD, MODEL_SINGLE, MODEL_SINGLE_ABS = 0.25, 0.50, 1.0


def _f(v):
    try:
        x = float(v)
        return x if x == x else None
    except (TypeError, ValueError):
        return None


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _today(now_iso):
    try:
        from zoneinfo import ZoneInfo
        return datetime.fromisoformat(str(now_iso).replace("Z", "+00:00")).astimezone(ZoneInfo("America/New_York")).date().isoformat()
    except Exception:                                    # noqa: BLE001
        return str(now_iso)[:10]


def realized(t):
    return round(ts.exit_realized(t) + ts.trim_total(t), 2)


def _legs(t):
    return len(t.get("optionLegs") or []) or 1


def _fees(t):
    return tb.OPT_FEE * (t.get("optionContracts") or 0) * _legs(t) * 2


def _bias(t):
    if t.get("optionLegs"):
        return BULL.get(t.get("optionStructure"), 1)
    return 1 if t.get("optionType") == "call" else -1


def _model(t, spot, day):
    """(mid, executable) per share by the bot's model (entry volatility, no chain), or (None, None)."""
    if not spot or not day:
        return None, None
    if t.get("optionLegs"):
        mv, ev, _ = tb.spread_value(t, None, float(spot), day)
        return mv, ev
    m, b, _ = tb.option_mark(t, None, float(spot), day)
    return m, b


def _corrected(t, kind=None):
    return any(kind is None or c.get("kind") == kind for c in (t.get("corrections") or []))


def _find(check, sev, t, title, detail, fix, **values):
    tid = t.get("id") if isinstance(t, dict) else str(t)
    return {"id": f"ledger:{check}:{tid}", "check": check, "sev": sev, "trade": tid,
            "ticker": (t.get("ticker") if isinstance(t, dict) else None),
            "date": (t.get("exitDate") or t.get("entryDate")) if isinstance(t, dict) else None,
            "title": title, "detail": detail, "fix": fix, "values": {k: v for k, v in values.items() if v is not None}}


def _money(x):
    return f"{'-' if x < 0 else ''}${abs(x):,.2f}"


def _what(t):
    if t.get("instrument") == "option" and t.get("optionLegs"):
        ks = "/".join(f"{lg['strike']:g}" for lg in t["optionLegs"])
        return f"{str(t.get('optionStructure') or 'spread').replace('_', ' ')} {ks} x{t.get('optionContracts')}"
    if t.get("instrument") == "option":
        return f"{t.get('optionType')} {t.get('optionStrike'):g} x{t.get('optionContracts')}"
    return f"{t.get('direction') or 'long'} shares"


def _chain_at(src):
    """z250: the UTC fetch time of a review's chain mark ('chain 2026-12-08T20:20') as an aware datetime, else None."""
    src = str(src or "")
    if not src.startswith("chain "):
        return None
    try:
        dt = datetime.fromisoformat(src[6:].strip().rstrip(")").replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _stale_chain(r):
    """z250: the review re-used an earlier day's chain (A 11-09 on Friday night's, GME 12-09 on 12-08's) - its stock price
    is this pass's, its quote is not."""
    src = str(r.get("markSource") or "")
    if not src.startswith("chain "):
        return False
    d = tb.chain_day({"asOf": src[6:].strip().rstrip(")")})
    return bool(d and d < str(r.get("at") or "")[:10])


def _prev_mark(t):
    """The last review before the close that marked the position (a hold), else None. z250: the last one whose quote is
    its own day's (its stock price belongs to its quote); a mark on an earlier day's chain only when there is no other."""
    rv = [r for r in (t.get("reviews") or []) if isinstance(r, dict)]
    if rv and rv[-1].get("decision") == "close":
        rv = rv[:-1]
    fallback = None
    for r in reversed(rv):
        if r.get("optionMark") is not None and r.get("price"):
            if not _stale_chain(r):
                return r
            fallback = fallback or r
    return fallback


ET_OFFSET_FALLBACK = -5


def _et(day, hh, mm=0):
    """An ET wall-clock time on `day` as an aware UTC datetime."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.fromisoformat(f"{str(day)[:10]}T{hh:02d}:{mm:02d}:00").replace(tzinfo=ZoneInfo("America/New_York")).astimezone(timezone.utc)
    except Exception:                                    # noqa: BLE001
        from datetime import timedelta
        return datetime.fromisoformat(f"{str(day)[:10]}T{hh:02d}:{mm:02d}:00+00:00") - timedelta(hours=ET_OFFSET_FALLBACK)


def _release_window(day, time):
    """z250: when an earnings release on `day` can have come out: BMO 00:00-09:30 ET, AMC 16:00-23:59 ET, unknown the
    whole day (a filing date or an estimate)."""
    tm = str(time or "").upper()
    if tm == "BMO":
        return _et(day, 0), _et(day, 9, 30)
    if tm == "AMC":
        return _et(day, 16), _et(day, 23, 59)
    return _et(day, 0), _et(day, 23, 59)


def earnings_known(t, earnings=None):
    """z250: every earnings date known for the trade's ticker - [{date, time, src}]: the runner's (calendar last / next,
    8-K Item 2.02) and the trade's own catalysts (estimates at the time)."""
    out, seen = [], set()

    def add(d, tm, src):
        d = str(d or "")[:10]
        if len(d) == 10 and (d, str(tm or "").upper()) not in seen:
            seen.add((d, str(tm or "").upper()))
            out.append({"date": d, "time": str(tm or "").upper(), "src": src})
    for e in (earnings or {}).get(t.get("ticker")) or []:
        if isinstance(e, dict):
            add(e.get("date"), e.get("time"), e.get("src") or "runner")
    cats = [t.get("catalyst") or {}] + [(r or {}).get("catalyst") or {} for r in (t.get("reviews") or []) if isinstance(r, dict)]
    for c in cats:
        if isinstance(c, dict) and c.get("date"):
            add(c.get("date"), c.get("time"), "the trade's calendar (an estimate then)")
    return out


def earnings_between(t, prev, earnings=None):
    """z250: the earnings known for this trade whose release window overlaps the time between the previous mark's quote and
    the stop's quote - [{date, time, src}]."""
    start = _chain_at(prev.get("markSource")) or _et(prev.get("at"), 9, 30)
    last = (t.get("reviews") or [{}])[-1] if t.get("reviews") else {}
    end = _chain_at((last or {}).get("markSource")) or _et(t.get("exitDate"), 16)
    hits = []
    for e in earnings_known(t, earnings):
        a, b = _release_window(e["date"], e["time"])
        if a <= end and b > start:
            hits.append(e)
    return hits


def check_option(t, out, earnings=None):
    """Every closed option trade. z250: `earnings` - {TICKER: [{date, time, src}]} from the runner (calendar + 8-K 2.02)."""
    exit_v, pl, c = _f(t.get("optionExit")), realized(t), t.get("optionContracts") or 0
    width, credit = _f(t.get("optionWidth")), bool(t.get("optionCredit"))
    repriced = _corrected(t, "reprice-exit")
    what = f"{t.get('ticker')} {_what(t)} ({t.get('entryDate')} -> {t.get('exitDate')})"
    max_loss = _f(t.get("maxLoss"))
    if max_loss and -pl > max_loss + _fees(t) + TOL:
        out.append(_find("loss-beyond-max", "error", t, f"{what} lost {_money(-pl)} - more than it could ({_money(max_loss)} + fees)",
                         f"Booked {_money(pl)} ({t.get('returnPct')} %) on a position whose most it can lose is {_money(max_loss)}. "
                         f"Exit {exit_v}/sh, reason '{t.get('exitReason')}'.",
                         "Correct it (config/trade_corrections.json, kind reprice-exit) once the exit is understood.",
                         pnl=pl, maxLoss=max_loss))
    if exit_v is not None:
        lo, hi = ((-(width or 0), 0.0) if credit else (0.0, width)) if t.get("optionLegs") else (0.0, None)
        if exit_v < lo - 0.05 or (hi is not None and exit_v > hi + 0.05):
            rng = f"{lo:g} .. {hi:g}" if hi is not None else f">= {lo:g}"
            out.append(_find("exit-impossible", "error", t, f"{what} exited at {exit_v:+.2f}/sh - outside what it can be worth ({rng})",
                             f"A {'credit' if credit else 'debit'} {'spread' if t.get('optionLegs') else 'option'} can't be worth "
                             f"{exit_v:+.2f}/sh. The quote it closed on couldn't be real.",
                             "Correct it (kind reprice-exit): the model re-prices the exit at that day's stock price.",
                             exit=exit_v, low=lo, high=hi))
    # P/L from the record's own numbers (entry + exit commissions)
    if exit_v is not None and not t.get("trims"):
        exp = tb.spread_pnl(t, exit_v, fee_sides=2) if t.get("optionLegs") else tb.option_pnl(t, exit_v, fee_sides=2)
        if abs(exp - pl) > TOL and "expiry" not in str(t.get("exitReason")):
            out.append(_find("pnl-mismatch", "error", t, f"{what}: P/L {_money(pl)} doesn't follow from its exit ({_money(exp)})",
                             f"Exit {exit_v}/sh x {c} contract(s) x 100 against the entry {t.get('optionNet') or t.get('optionPremium')}/sh "
                             f"with entry + exit commissions gives {_money(exp)}.",
                             "Find which number is wrong; correct it through config/trade_corrections.json.", pnl=pl, expected=exp))
    if repriced or settled_by_deal(t):
        return
    reason = str(t.get("exitReason") or "")
    mid_x, ex_x = _model(t, t.get("exitPrice"), t.get("exitDate"))
    # the exit vs the model at that day's stock price
    if exit_v is not None and ex_x is not None:
        gap = exit_v - ex_x
        if t.get("optionLegs"):
            off = width and abs(gap) > MODEL_SPREAD * width
        else:
            prem = _f(t.get("optionPremium")) or 0
            off = prem and abs(gap) > MODEL_SINGLE * prem and abs(gap) > MODEL_SINGLE_ABS
        if off:
            out.append(_find("exit-off-model", "watch", t, f"{what} exited at {exit_v:+.2f}/sh - the model says {ex_x:+.2f} "
                                                           f"({'+' if gap > 0 else '-'}{_money(abs(gap) * 100 * c)} vs the model)",
                             f"The bot's model at the exit's stock price ({t.get('exitPrice')}) and the entry volatility puts an "
                             f"executable exit at {ex_x:+.2f}/sh (mid {mid_x:+.2f}). A volatility move can explain a gap; a "
                             f"stale or wide quote can too - check the fill against that day's chain.",
                             "Mark reviewed if the fill was real; correct it (reprice-exit) if it wasn't.",
                             exit=exit_v, model=round(ex_x, 4), gap=round(gap, 4)))
    # priced from an earlier day's chain
    last = (t.get("reviews") or [{}])[-1] if t.get("reviews") else {}
    src = str((last or {}).get("markSource") or t.get("optionMarkSource") or "")
    if src.startswith("chain ") and t.get("exitDate"):
        d = tb.chain_day({"asOf": src.split(" ", 1)[1].strip().rstrip(")")})
        if d and d < str(t.get("exitDate"))[:10]:
            out.append(_find("exit-stale-quote", "watch", t, f"{what} exited on {t.get('exitDate')} at a quote from {d}'s chain",
                             f"'{(last or {}).get('reason') or reason}'. The chain was fetched {src[6:]} UTC - an earlier session "
                             f"than the exit; the stock was at {t.get('exitPrice')} by then. From z234 an exit trades on this "
                             f"session's quotes (else the model at the live price).",
                             "Check the fill against that day's chain; mark reviewed or correct it (reprice-exit).",
                             chain=src[6:], exitDate=t.get("exitDate")))
    # z250: closed at its own mark from a chain - no bid to sell into (the runner falls back to the mid without one)
    no_bid = False
    if not t.get("optionLegs") and exit_v is not None:
        lr = (t.get("reviews") or [{}])[-1] if t.get("reviews") else {}
        lr = lr if (lr or {}).get("decision") == "close" else (t.get("lastReview") or {})
        mk, msrc = _f((lr or {}).get("optionMark")), str((lr or {}).get("markSource") or "")
        if msrc.startswith("chain ") and mk is not None and abs(exit_v - mk) < 1e-9 and not reason.startswith("expiry"):
            no_bid = True
            ex_txt = f" The model at that day's stock price ({t.get('exitPrice')}) puts the exit at {ex_x:.2f}/sh." if ex_x is not None else ""
            out.append(_find("exit-no-bid", "error", t, f"{what}: '{reason.split(' (')[0]}' sold at {exit_v:.2f}/sh - its own mark, "
                                                       f"from a quote with no bid",
                             f"The runner sells a long option at the bid and uses the mid only when the chain has no bid, so an "
                             f"exit equal to its mark ({msrc}) means there was no bid to sell into. Until z250 TRAPP2-OPTIONS "
                             f"averaged a missing bid as 0, so that 'mid' was half the ask (~{2 * exit_v:.2f}): not a price anyone "
                             f"paid.{ex_txt} From z250 a mark, a stop and an exit need a two-sided quote.",
                             "Correct it (kind reprice-exit): the model re-prices the exit at that day's stock price.",
                             exit=exit_v, mark=mk, quote=msrc[6:], model=(round(ex_x, 4) if ex_x is not None else None)))
    # a stop on a quote the stock doesn't explain
    if reason.startswith(tb.STOP_EXITS) and not no_bid:
        prev = _prev_mark(t)
        x_mark = _f(((t.get("reviews") or [{}])[-1] or {}).get("optionMark")) if t.get("reviews") else None
        x_mark = x_mark if x_mark is not None else _f(t.get("optionMark"))
        if prev and x_mark is not None:
            p_spot, x_spot = _f(prev.get("price")), _f(t.get("exitPrice"))
            fav = _bias(t) * (x_spot / p_spot - 1) if (p_spot and x_spot) else None
            m0, _ = _model(t, p_spot, prev.get("at"))
            m1, _ = _model(t, x_spot, t.get("exitDate"))
            scale = width if t.get("optionLegs") else (_f(t.get("optionPremium")) or 0)
            if fav is not None and fav >= 0 and None not in (m0, m1) and scale:
                excess = (x_mark - _f(prev.get("optionMark"))) - (m1 - m0)
                if excess < -STOP_GAP * scale:
                    hits = earnings_between(t, prev, earnings)
                    earn = bool(hits)
                    known = earnings_known(t, earnings)
                    q0 = str(prev.get("markSource") or "")[6:] or prev.get("at")
                    last = (t.get("reviews") or [{}])[-1] if t.get("reviews") else {}
                    q1 = str((last or {}).get("markSource") or "")[6:] or t.get("exitDate")
                    e_txt = "; ".join(f"{h['date']}{' ' + h['time'] if h['time'] else ''} ({h['src']})" for h in hits)
                    out.append(_find("stop-after-earnings" if earn else "stop-on-bad-quote", "watch" if earn else "error", t,
                                     f"{what}: '{reason.split(' (')[0]}' while the stock moved {fav * 100:+.1f} % its way - the quote "
                                     f"fell {prev.get('optionMark')} -> {x_mark} /sh, the model only {m0:+.2f} -> {m1:+.2f}",
                                     f"Last mark {prev.get('at')} (stock {p_spot}, quote {q0}); the stop {t.get('exitDate')} (stock "
                                     f"{x_spot}, quote {q1}). "
                                     + (f"Earnings came out between the two quotes - {e_txt}: a volatility crush can do this; the "
                                        f"model keeps the entry volatility, so it can't. Check the chain; mark reviewed if it held."
                                        if earn else
                                        f"No earnings between the two quotes ({len(known)} date(s) known: "
                                        f"{', '.join(k['date'] for k in known[:4]) or 'none'}): a quote that falls this far while the "
                                        f"stock moves the position's way is a bad quote, not a loss. From z234 a stop needs two "
                                        f"independent quotes."),
                                     ("Mark reviewed if the chain that morning was real (it usually is after earnings)." if earn else
                                      "Correct it (kind reprice-exit) unless the chain that day really was there."),
                                     stockMove=round(fav, 4), quoteChange=round(x_mark - _f(prev.get("optionMark")), 4),
                                     modelChange=round(m1 - m0, 4), earnings=(hits[0]["date"] if hits else None),
                                     earningsSrc=(hits[0]["src"] if hits else None),
                                     earningsKnown=[k["date"] for k in known] or None))


def settled_by_deal(t):
    """z371: closed by a deal's terms, not by a quote."""
    return str(t.get("exitReason") or "") == "bought out" or any(a.get("type") == "settled" for a in (t.get("corporateActions") or []))


def check_company(t, out):
    """z371: every open trade, shares or option, whose company was bought, merged, renamed or delisted - or is about to be."""
    c, p, tk = t.get("companyEvent") or {}, t.get("pendingDeal") or {}, t.get("ticker")
    cost = _money(_f(t.get("dollars") or t.get("notional")) or 0)
    src = f" Source: {c['source']}." if c.get("source") else ""
    if c.get("dead"):
        out.append(_find("opened-after-stop", "error", t, f"{tk} was bought on {t.get('entryDate')}, after it had stopped trading",
                         f"{c.get('why')}. Cost {cost}.{src}", "Bust it (config/trade_corrections.json, kind bust): no fill was possible.", event=c.get("event")))
    elif c.get("frozen"):
        out.append(_find("company-event", "error", t, f"{tk} is frozen at its last price: {c.get('why')}",
                         f"Open since {t.get('entryDate')}, cost {cost}, last marked at {t.get('lastPrice')}. No stop, target or sale acts on it.{src}",
                         ("It settles by itself at expiry." if c.get("settles") else
                          "Add the terms with their filing (deal: cash a share, the buyer's shares a share, basis, source) to "
                          "TRAPP2-ANALYTICS config/symbol_events.json - the next pass settles it. No terms to add: bust it or close it (a correction)."),
                         event=c.get("event")))
    elif c:
        out.append(_find("company-watch", "watch", t, f"{tk}: {c.get('why')}", f"Open since {t.get('entryDate')}, cost {cost}. It is still managed at its quote.{src}",
                         "Find out what happened; add it to TRAPP2-ANALYTICS config/symbol_events.json.", event=c.get("event")))
    if p:
        gives = " and ".join(x for x in (f"${p['cash']:g} in cash" if _f(p.get("cash")) else "", f"{p['ratio']:g} {p.get('byTicker') or 'of the buyer'} shares" if _f(p.get("ratio")) else "") if x)
        out.append(_find("deal-announced", "watch", t, f"{tk}: a deal to buy the company is announced and not closed",
                         " · ".join(x for x in (p.get("text"), f"by {p['by']}" if p.get("by") else "", f"pays {gives} a share" if gives else "the terms are not read yet",
                                                f"announced {p['announced']}" if p.get("announced") else "", f"expected {p['expected']}" if p.get("expected") else "",
                                                f"last price {t.get('lastPrice')}", p.get("source")) if x),
                         "Nothing to do: the trade keeps its plan and settles on the deal's terms when it closes."))


def check_shares(t, today, out):
    if t.get("status") == "closed":
        e, x = _f(t.get("entryPrice")), _f(t.get("exitPrice"))
        held = tb.sessions_between(t.get("entryDate"), t.get("exitDate")) if t.get("entryDate") and t.get("exitDate") else 0
        forced = str(t.get("exitReason") or "").split(" ")[0] in FORCED
        if e and x and abs(x - e) < 1e-6 and (held or 0) >= 3 and not forced:
            out.append(_find("dead-round-trip", "error", t, f"{t.get('ticker')} closed at exactly its entry price ({x}) after {held} sessions",
                             f"Opened {t.get('entryDate')}, closed {t.get('exitDate')} ('{t.get('exitReason')}') at the price it was "
                             f"bought at - a quote nobody traded. P/L {_money(realized(t))} (fees only).",
                             "Bust it (config/trade_corrections.json, kind bust) - no fill was possible.", held=held, price=x))
        cost = _f(t.get("dollars") or t.get("notional"))
        if (t.get("direction") or "long") == "long" and cost and -realized(t) > cost + (_f(t.get("fees")) or 0) * 2 + TOL:
            out.append(_find("loss-beyond-max", "error", t, f"{t.get('ticker')} long shares lost {_money(-realized(t))} - more than its cost {_money(cost)}",
                             "A long share position can't lose more than it cost.", "Find the wrong number; correct it.",
                             pnl=realized(t), cost=cost))
        exp = ts.arith_exit_pl(t)                       # z117: shares x (exit - entry) x leverage - fees (+ runner trims)
        pnl = _f(t.get("pnl"))
        if exp is not None and pnl is not None and abs(exp - pnl) > TOL and not (t.get("direction") == "short" and t.get("dividendCarry")):
            out.append(_find("pnl-mismatch", "error", t, f"{t.get('ticker')}: P/L {_money(pnl)} doesn't follow from its entry / exit / "
                                                         f"shares ({_money(exp)})",
                             "z117's rule: a closed share trade's P/L is its shares x (exit - entry) x leverage less fees (plus its "
                             "trims under the runner's semantics).", "Find which number is wrong; correct it.", pnl=pnl, expected=round(exp, 2)))
        return
    if t.get("status") != "open":
        return
    if (t.get("companyEvent") or {}).get("frozen"):
        return                                           # z371: check_company says it
    since = t.get("unpricedSince")
    if since:
        n = tb.sessions_between(since, today)
        if (n or 0) >= 2:
            out.append(_find("open-unpriced", "error", t, f"{t.get('ticker')} has had no price since {since} ({n} sessions) - open since {t.get('entryDate')}",
                             f"{t.get('name') or t.get('ticker')}: no book prices it and Yahoo has no quote, so the bot can't mark it, "
                             f"stop it or exit it. Cost {_money(_f(t.get('dollars') or t.get('notional')) or 0)}.",
                             "Find out why (delisted? renamed?) - then bust it, or close it at a real price (a correction).",
                             unpricedSince=since, sessions=n))
            return
    held = tb.sessions_between(t.get("entryDate"), today) if t.get("entryDate") else 0
    dead = t.get("quoteDead")
    same = (_f(t.get("lastPrice")) is not None and _f(t.get("entryPrice")) is not None
            and abs(_f(t.get("lastPrice")) - _f(t.get("entryPrice"))) < 1e-6 and (held or 0) >= rb.DEAD_SESSIONS)
    if (dead or same) and (t.get("instrument") or "shares") == "shares":
        why = (dead or {}).get("why") if isinstance(dead, dict) else None
        why = why or f"still at its entry price {t.get('lastPrice')} after {held} sessions"
        out.append(_find("open-dead-quote", "error", t, f"{t.get('ticker')} is held on a quote that isn't trading - {why}",
                         f"Open since {t.get('entryDate')} ({held} sessions). No stop, target or horizon exit can act on a price "
                         f"nobody trades (the runner freezes it from z234).",
                         "Bust it (kind bust) if it could never have been filled; else close it at a real price.",
                         sessions=held, since=(dead or {}).get("since") if isinstance(dead, dict) else None))


FLAT_BPS = 5.0           # the runner's FEE_BPS (0.0005) in bps a side


def fill_shadow(trades, dv_now=None):
    """z256 (build order #23 - liquidity (1), §1r entry 36 "costs in every result"): what the closed share trades cost as
    booked against two models, WITHOUT changing the ledger. Booked = the trade's `fees` (5 bps of the ENTRY notional - a
    full close charges no exit side; a trim does); flat = 5 bps on both sides; model = QUANT's half spread from the name's
    20-day dollar volume (the trade's liquidity card at entry, else today's from the runner, else the base 2 bps) on both
    sides. -> {trades, bookedUSD, flatUSD, modelUSD, gapUSD (model - booked), buckets, thinnest, method}."""
    dv_now = dv_now or {}
    rows = []
    for t in trades or []:
        if not isinstance(t, dict) or t.get("status") != "closed" or (t.get("instrument") or "shares") != "shares":
            continue
        sh = _f(t.get("sharesAtExit")) or _f(t.get("shares"))
        ep, xp = _f(t.get("entryPrice")), _f(t.get("exitPrice"))
        if not sh or not ep or not xp:
            continue
        en, xn = abs(sh * ep), abs(sh * xp)
        liq = t.get("liquidity") or {}
        dv, src = _f(liq.get("dv20")), "entry"
        if not dv:
            dv, src = _f(dv_now.get(t.get("ticker"))), "today"
        if not dv:
            src = "none"
        bps = tb.half_spread_bps(dv)
        rows.append({"ticker": t.get("ticker"), "id": t.get("id"), "booked": _f(t.get("fees")) or 0.0,
                     "flat": (en + xn) * FLAT_BPS / 1e4, "model": (en + xn) * bps / 1e4, "bps": round(bps, 2), "dv": dv, "src": src})
    if not rows:
        return None

    def tot(k, rs=rows):
        return round(sum(r[k] for r in rs), 2)
    buckets = {}
    for name, lo, hi in (("$50M+ a day", 5e7, float("inf")), ("$5M-50M", 5e6, 5e7), ("under $5M", 0.0, 5e6)):
        rs = [r for r in rows if r["dv"] and lo <= r["dv"] < hi]
        if rs:
            buckets[name] = {"trades": len(rs), "bookedUSD": tot("booked", rs), "modelUSD": tot("model", rs)}
    rs = [r for r in rows if not r["dv"]]
    if rs:
        buckets["no dollar volume (2 bps)"] = {"trades": len(rs), "bookedUSD": tot("booked", rs), "modelUSD": tot("model", rs)}
    thin = sorted((r for r in rows if r["dv"]), key=lambda r: r["dv"])[:5]
    return {"trades": len(rows), "bookedUSD": tot("booked"), "flatUSD": tot("flat"), "modelUSD": tot("model"),
            "gapUSD": round(tot("model") - tot("booked"), 2),
            "zeroFees": sum(1 for r in rows if not r["booked"]),             # booked with no cost at all (the app era)
            "dvFrom": {k: sum(1 for r in rows if r["src"] == k) for k in ("entry", "today", "none")},
            "buckets": buckets,
            "thinnest": [{"ticker": r["ticker"], "dv20": round(r["dv"]), "bps": r["bps"], "modelUSD": round(r["model"], 2),
                          "bookedUSD": round(r["booked"], 2)} for r in thin],
            "method": ("shadow only - the ledger is unchanged. booked = the trade's fees (5 bps of the entry notional; a full "
                       "close books no exit side); flat = 5 bps a side; model = TRAPP2-QUANT's half spread from the 20-day "
                       "dollar volume (1-15 bps a side) on both sides. Switching the ledger is the owner's call.")}


def audit(state, start=START, now_iso=None, earnings=None, dv_now=None):
    """z250: `earnings` - {TICKER: [{date, time, src}]} past and next earnings from the runner (calendar + 8-K Item 2.02);
    the doc keeps them as earningsSeen for the tickers with a closed option stop, so the next audit still has them."""
    now = now_iso or _now()
    today = _today(now)
    trades = [t for t in (state.get("trades") or []) if isinstance(t, dict)]
    out, seen, dup = [], set(), set()
    counts = {"trades": len(trades), "open": 0, "closed": 0, "void": 0, "corrected": 0}
    for t in trades:
        tid = t.get("id")
        if tid in seen:
            dup.add(tid)
        seen.add(tid)
        st = t.get("status")
        if st in ("open", "closed", "void"):
            counts[st] += 1
        else:
            out.append(_find("journal-integrity", "error", t, f"{t.get('ticker')}: status '{st}' isn't open / closed / void", "",
                             "Fix the record."))
            continue
        counts["corrected"] += bool(t.get("corrections"))
        if st == "void":
            continue
        # a closed trade needs its exit date and P/L; an exit price unless partial sells / trims carried it all out (the
        # app's legacy 'rebalance-cash' closes: fraction 1, realized in partialSells - z118)
        if st == "closed" and (t.get("exitDate") is None or t.get("pnl") is None or (t.get("exitPrice") is None and not ts.trim_events(t))):
            out.append(_find("journal-integrity", "error", t, f"{t.get('ticker')}: a closed trade with no exit date / price / P&L",
                             f"exitDate {t.get('exitDate')}, exitPrice {t.get('exitPrice')}, pnl {t.get('pnl')}.", "Fix the record."))
            continue
        try:
            if st == "open":
                check_company(t, out)
            if t.get("instrument") == "option":
                if st == "closed":
                    check_option(t, out, earnings)
            else:
                check_shares(t, today, out)
        except Exception as e:                           # noqa: BLE001 - one odd record never stops the audit
            out.append(_find("journal-integrity", "watch", t, f"{t.get('ticker')}: the audit couldn't read this trade ({type(e).__name__})",
                             str(e)[:200], "Look at the record."))
    for tid in sorted(dup, key=str):
        out.append(_find("journal-integrity", "error", tid, f"trade id {tid} is in the journal twice", "", "Remove the duplicate."))
    ledger = ts.ledger_bankroll(state, start)
    stored = _f(state.get("bankroll"))
    if stored is not None and abs(stored - ledger) >= 0.01:
        out.append(_find("bankroll-mismatch", "error", "bankroll", f"The stored bankroll {_money(stored)} isn't the ledger {_money(ledger)}",
                         "The ledger: start + deposits / withdrawals / adjustments + every trim + every closed trade's exit P/L + "
                         "dividends (trade_sync.ledger_bankroll; the app's botLedgerBankroll).",
                         "The runner re-derives it every pass; a gap that stays means a record changed outside it.",
                         stored=stored, ledger=ledger))
    order = {"error": 0, "watch": 1}
    out.sort(key=lambda x: (order.get(x["sev"], 9), str(x.get("date") or ""), x["id"]))
    by = {}
    for x in out:
        by[x["check"]] = by.get(x["check"], 0) + 1
    counts.update({"errors": sum(1 for x in out if x["sev"] == "error"), "watch": sum(1 for x in out if x["sev"] == "watch"),
                   "byCheck": by})
    stopped = sorted({str(t.get("ticker")) for t in trades if t.get("instrument") == "option" and t.get("status") == "closed"
                      and str(t.get("exitReason") or "").startswith(tb.STOP_EXITS)})
    seen = {}
    for k, v in (earnings or {}).items():
        if k not in stopped or not v:
            continue
        rows, have = [], set()
        for d, tm, sc in sorted({(str(e["date"])[:10], str(e.get("time") or "").upper(), e.get("src") or "")
                                 for e in v if isinstance(e, dict) and e.get("date")}):
            if (d, tm) not in have:                      # one row per date: the filing ("8-K ...") sorts before the calendar
                have.add((d, tm))
                rows.append((d, tm, sc))
        seen[k] = rows
    return {"build": BUILD, "asOf": now, "start": start, "bankroll": stored, "ledger": ledger, "counts": counts,
            "findings": out, "corrections": state.get("corrections") or [],
            "earningsSeen": {k: [{"date": d, "time": tm, "src": sc} for d, tm, sc in v] for k, v in sorted(seen.items())},
            "fillCost": fill_shadow(trades, dv_now),                    # z256: shadow only
            "note": "Every trade in the bot's journal checked against what can be true (pipeline/ledger_audit.py). Errors: a loss "
                    "beyond what the position could lose, an option exit at an impossible value, a stop on a quote the stock "
                    "doesn't explain, a P/L that doesn't follow from its own numbers, a round trip or an open position on a quote "
                    "nobody trades, a position with no price, a bankroll that isn't the ledger, an option sold into no bid (z250), "
                    "a trade frozen because its company was bought or delisted and the terms aren't confirmed (z371). "
                    "Watch: an option exit far from the model or priced from an earlier day's chain, a stop after earnings. "
                    "Corrections are the owner's (config/trade_corrections.json)."}


def seen_earnings(path=OUT):
    """z250: the earnings dates the last audit file kept (earningsSeen) - {TICKER: [{date, time, src}]}."""
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:                                    # noqa: BLE001
        return {}
    es = doc.get("earningsSeen") if isinstance(doc, dict) else None
    return {k: [e for e in v if isinstance(e, dict)] for k, v in (es or {}).items() if isinstance(v, list)}


def is_filing(src):
    """z259: a date from the SEC filing itself (8-K Item 2.02), not a calendar or an estimate."""
    return str(src or "").startswith("8-K")


def merge_earnings(*maps):
    """z250: {TICKER: [{date, time, src}]} maps merged - one row per (date, time), the first source kept.
    z259: the SEC filing wins. An 8-K for a date already kept from a calendar takes over that row's label - the same
    (date, time), or the same date where the 8-K has no time (the calendar's AMC / BMO stays: the 8-K carries a date
    only); a calendar row for a date an 8-K already holds adds only a time the 8-K row lacks. GME 12-08: the calendar's
    'last' came first in the runner's list and in the kept file, so the report named the calendar (live check #871)."""
    out = {}
    for m in maps:
        for k, v in (m or {}).items():
            rows = out.setdefault(k, [])
            for e in v or []:
                if not (isinstance(e, dict) and e.get("date")):
                    continue
                d, tm, src = str(e["date"])[:10], str(e.get("time") or "").upper(), e.get("src") or ""
                same = next((r for r in rows if r["date"] == d and r["time"] == tm), None)
                if same is None and is_filing(src) and not tm:
                    same = next((r for r in rows if r["date"] == d and not is_filing(r["src"])), None)
                if same is None and not is_filing(src):
                    f = next((r for r in rows if r["date"] == d and is_filing(r["src"]) and not r["time"]), None)
                    if f is not None:
                        f["time"] = f["time"] or tm
                        continue
                if same is None:
                    rows.append({"date": d, "time": tm, "src": src})
                elif is_filing(src) and not is_filing(same["src"]):
                    same["src"] = src
    return out


STAMP_H = 20                     # z238: an unchanged audit is re-stamped this often - the Market Wrap calls it stale after 4 days


def write(doc, path=OUT):
    path = Path(path)
    old = None
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except Exception:                                    # noqa: BLE001
        pass
    if old and {k: v for k, v in old.items() if k != "asOf"} == json.loads(json.dumps({k: v for k, v in doc.items() if k != "asOf"})):
        try:
            age_h = (datetime.fromisoformat(str(doc["asOf"]).replace("Z", "+00:00"))
                     - datetime.fromisoformat(str(old.get("asOf")).replace("Z", "+00:00"))).total_seconds() / 3600
        except (TypeError, ValueError, KeyError):
            age_h = STAMP_H
        if age_h < STAMP_H:
            return False                                 # nothing changed - no churn commit (z238: but once a day, a new stamp)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, separators=(",", ":")))
    return True


def summary(doc):
    c = doc["counts"]
    head = (f"ledger audit: {c['trades']} trades ({c['open']} open · {c['closed']} closed · {c['void']} void · {c['corrected']} "
            f"corrected) · {c['errors']} error(s) · {c['watch']} to watch · bankroll {doc.get('bankroll')} = ledger {doc.get('ledger')}")
    lines = [head] + [f"::{'error' if x['sev'] == 'error' else 'warning'}::ledger {x['check']}: {x['title']}" for x in doc["findings"][:15]]
    return lines


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    src = Path(argv[0]) if argv else STATE
    state = json.loads(src.read_text(encoding="utf-8"))
    doc = audit(state, _f(state.get("startingBankroll")) or START, earnings=seen_earnings(OUT))
    w = write(doc, OUT)
    for line in summary(doc):
        print(line)
    print(f"{'wrote' if w else 'unchanged'} {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
