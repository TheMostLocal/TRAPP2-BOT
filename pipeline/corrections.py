# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/corrections.py
#  z234 - THE OWNER'S CORRECTIONS TO THE JOURNAL: approved, append-only, applied once.
#
#  config/trade_corrections.json lists every correction the owner approved (he approves one by merging the PR that adds
#  it). Each runner pass applies the ones not applied yet - idempotent: a trade carries the ids applied to it. Nothing is
#  deleted or rewritten silently:
#    * the trade keeps what it said before under corrections[].before (and pnlRecorded, z117's convention); ledgerFix says
#      why; updatedAt is stamped so the Supabase merge (trade_sync.winner) keeps this version;
#    * state["corrections"] logs each one applied - id, trade, kind, the ledger's change, when, who approved;
#    * the bankroll follows by itself: ledger_bankroll() sums the trades (the app's botLedgerBankroll the same), and
#      retrain() replays the journal into the learned weights - nobody edits a bankroll or learnedWeights by hand.
#  Kinds:
#    reprice-exit  a closed option trade whose exit was taken on a quote that couldn't be real: the exit is re-priced by
#                  the bot's own model at the exit's date and stock price (trade_book.spread_value / option_mark with no
#                  chain) and executed the way every exit is - long legs at the bid, short legs at the ask (EOG 12-02).
#    bust          a trade that could not have been filled - its quote wasn't trading (SSNLF) or the fund no longer
#                  existed (PBRG): status 'void' (z116's final state: out of the bankroll, the win rate, the learning and
#                  the open book). A closed one's P/L and fees come back; an open one's cost returns to cash.
# ============================================================
import json
from datetime import datetime, timezone
from pathlib import Path

import trade_book as tb
import trade_sync as ts

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "trade_corrections.json"
KINDS = ("reprice-exit", "bust")
SNAP = ("status", "exitDate", "exitPrice", "exitReason", "optionExit", "pnl", "realizedPL", "returnPct", "won", "lastPrice")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load(path=CONFIG):
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    return [c for c in (doc.get("corrections") or []) if isinstance(c, dict) and c.get("id") and c.get("trade")]


def _applied(state, t, cid):
    return any(x.get("id") == cid for x in (t.get("corrections") or [])) or \
        any(x.get("id") == cid for x in (state.get("corrections") or []))


def _realized(t):
    return round(ts.exit_realized(t) + ts.trim_total(t), 2) if t.get("status") == "closed" else 0.0


def _reprice(t):
    """-> (new exit per share, P/L, source) or raises ValueError."""
    if t.get("status") != "closed" or t.get("instrument") != "option":
        raise ValueError("reprice-exit is for a closed option trade")
    spot, day = t.get("exitPrice"), t.get("exitDate")
    if not spot or not day:
        raise ValueError("no exit date / stock price on the trade")
    if t.get("optionLegs"):
        mv, ev, src = tb.spread_value(t, None, float(spot), day)
        if ev is None:
            raise ValueError(f"the model can't price it ({src})")
        return round(ev, 4), tb.spread_pnl(t, ev, fee_sides=2), f"{src}, mid {mv:+.4f}"
    m, b, src = tb.option_mark(t, None, float(spot), day)
    if b is None:
        raise ValueError(f"the model can't price it ({src})")
    return round(b, 4), tb.option_pnl(t, b, fee_sides=2), f"{src}, mid {m:.4f}"


def apply(state, today=None, corrections=None, log=print, now_iso=None):
    """Apply every approved correction not applied yet. -> [ids applied this pass]."""
    now = now_iso or _now()
    cs = load() if corrections is None else corrections
    trades = state.get("trades") or []
    by_id = {}
    for t in trades:
        by_id.setdefault(t.get("id"), t)
    done = []
    for c in cs:
        cid, kind = c["id"], c.get("kind")
        t = by_id.get(c["trade"])
        if t is None:
            log(f"  correction {cid}: no trade {c['trade']} in the journal - not applied")
            continue
        if _applied(state, t, cid):
            continue
        if kind not in KINDS:
            log(f"  correction {cid}: unknown kind '{kind}' - not applied")
            continue
        before = {k: t.get(k) for k in SNAP if k in t}
        was = _realized(t)
        why = str(c.get("why") or "").strip().rstrip(".")
        try:
            if kind == "reprice-exit":
                px, pl, src = _reprice(t)
                orig = str(t.get("exitReason") or "")
                t.update({"optionExit": px, "pnl": pl, "realizedPL": pl, "won": pl > 0,
                          "returnPct": round(pl / (t.get("notional") or t.get("dollars") or 1) * 100, 2),
                          "exitReason": f"corrected: {orig.split(' (')[0]} taken on a quote that couldn't be real - "
                                        f"re-priced by the model ({cid})"})
                note = (f"{cid}: the exit ({before.get('optionExit')}/sh, {before.get('pnl'):+,.2f}) was taken on a quote that "
                        f"couldn't be real; re-priced by the bot's model at {t.get('exitDate')} with the stock at "
                        f"{t.get('exitPrice')}: {px:+.4f}/sh executable ({src}) -> {pl:+,.2f}. {why}").strip()
            else:
                opened = t.get("status") == "open"
                t.update({"status": "void", "pnl": 0.0, "realizedPL": 0.0, "returnPct": 0.0, "won": False,
                          "voidReason": why or "busted - no fill was possible", "voidedAt": now,
                          "exitReason": f"busted ({cid}): {why or 'no fill was possible'}",
                          "exitDate": t.get("exitDate") or str(today or now)[:10]})
                note = (f"{cid}: busted - {why or 'no fill was possible'}. "
                        + ("Its cost returns to cash." if opened else f"Its {before.get('pnl'):+,.2f} comes back.")).strip()
        except ValueError as e:
            log(f"  correction {cid} ({kind} {t.get('ticker')}): not applied - {e}")
            continue
        if t.get("pnlRecorded") is None and before.get("pnl") is not None:
            t["pnlRecorded"] = before.get("pnl")
        # z117's shape (trade_sync.repair_pnl) - what the P/L was, what it is, the rule; plus which correction
        t["ledgerFix"] = {"at": now, "pnlWas": before.get("pnl"), "pnlNow": t.get("pnl"), "rule": note, "correction": cid}
        t["updatedAt"] = now
        after = {k: t.get(k) for k in SNAP if k in t}
        rec = {"id": cid, "kind": kind, "at": now, "approvedBy": c.get("approvedBy"), "approvedAt": c.get("approvedAt"),
               "found": c.get("found"), "before": before, "after": after}
        t.setdefault("corrections", []).append(rec)
        change = round(_realized(t) - was, 2)
        state.setdefault("corrections", []).append({"id": cid, "trade": t.get("id"), "ticker": t.get("ticker"), "kind": kind,
                                                    "ledgerChange": change, "appliedAt": now, "approvedBy": c.get("approvedBy"),
                                                    "approvedAt": c.get("approvedAt"), "note": note})
        done.append(cid)
        log(f"  correction {cid}: {kind} {t.get('ticker')} ({t.get('id')}) - ledger {change:+,.2f} · {note[:160]}")
    return done
