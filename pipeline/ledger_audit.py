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

BUILD = "z234"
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


def _prev_mark(t):
    """The last review before the close that marked the position (a hold), else None."""
    rv = [r for r in (t.get("reviews") or []) if isinstance(r, dict)]
    if rv and rv[-1].get("decision") == "close":
        rv = rv[:-1]
    for r in reversed(rv):
        if r.get("optionMark") is not None and r.get("price"):
            return r
    return None


def check_option(t, out):
    """Every closed option trade."""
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
    if repriced:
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
    # a stop on a quote the stock doesn't explain
    if reason.startswith(tb.STOP_EXITS):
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
                    cat = (prev.get("catalyst") or {}).get("date")
                    earn = bool(cat and str(prev.get("at"))[:10] <= str(cat)[:10] <= str(t.get("exitDate"))[:10])
                    out.append(_find("stop-after-earnings" if earn else "stop-on-bad-quote", "watch" if earn else "error", t,
                                     f"{what}: '{reason.split(' (')[0]}' while the stock moved {fav * 100:+.1f} % its way - the quote "
                                     f"fell {prev.get('optionMark')} -> {x_mark} /sh, the model only {m0:+.2f} -> {m1:+.2f}",
                                     f"Last mark {prev.get('at')} (stock {p_spot}); the stop {t.get('exitDate')} (stock {x_spot}). "
                                     + (f"Earnings {cat} fell between the two - a volatility crush can do this; check the chain."
                                        if earn else "No earnings between them: a quote that falls this far while the stock moves the "
                                                     "position's way is a bad quote, not a loss. From z234 a stop needs two independent "
                                                     "quotes."),
                                     "Correct it (kind reprice-exit) unless the chain that day really was there.",
                                     stockMove=round(fav, 4), quoteChange=round(x_mark - _f(prev.get("optionMark")), 4),
                                     modelChange=round(m1 - m0, 4), earnings=cat))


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


def audit(state, start=START, now_iso=None):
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
            if t.get("instrument") == "option":
                if st == "closed":
                    check_option(t, out)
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
    return {"build": BUILD, "asOf": now, "start": start, "bankroll": stored, "ledger": ledger, "counts": counts,
            "findings": out, "corrections": state.get("corrections") or [],
            "note": "Every trade in the bot's journal checked against what can be true (pipeline/ledger_audit.py). Errors: a loss "
                    "beyond what the position could lose, an option exit at an impossible value, a stop on a quote the stock "
                    "doesn't explain, a P/L that doesn't follow from its own numbers, a round trip or an open position on a quote "
                    "nobody trades, a position with no price, a bankroll that isn't the ledger. Watch: an option exit far from the "
                    "model or priced from an earlier day's chain. Corrections are the owner's (config/trade_corrections.json)."}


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
    doc = audit(state, _f(state.get("startingBankroll")) or START)
    w = write(doc, OUT)
    for line in summary(doc):
        print(line)
    print(f"{'wrote' if w else 'unchanged'} {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
