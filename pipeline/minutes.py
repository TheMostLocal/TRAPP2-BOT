# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/minutes.py
#  z296 - THE SESSION MINUTES (build order #10, §1o chip 5 - the debate layer's first form). data/floor/minutes/<session
#  date>.jsonl: JSON lines, one per thing said in a pass, sorted by who said it -
#    VAL   (the original bot, the only desk trading): her scan, the candidates she took or passed on and why, the option
#          structure she chose, each position's review verdict, what she learned
#    VERA  (the risk manager - risk_book.py and the runner's limits): the drawdown throttle, the book's exposures, the caps
#          she enforced and the trades she vetoed
#    floor (the shared market): the snapshot the pass read (the session, quotes, regime, rates, credit, volatility …),
#          data the floor refused (dead quotes, renamed symbols), what the pass did in all
#  They are the runner's own log lines, word for word - nothing here writes a sentence of its own. A line that would
#  only repeat what was said earlier that session (the same verdict and reason, the same snapshot - numbers aside) is
#  left out, so a HOLD for the same reason every 30 minutes is said once; a changed verdict, reason or wording is said
#  again. An opened, closed, trimmed or reviewed trade carries `ref` - its id in the journal and the decision log (z295).
#  Append-only: a pass adds lines to the day's file, never rewrites one. Nothing here changes a decision.
#  Record: {"t": when the pass said it, "who", "kind", "ticker"?, "text", "ref"?}
#  Kinds - VAL: scan, candidate, take, pass, note, review, close, trim, rotate, learning · VERA: limits, limit, veto ·
#  floor: snapshot, data, summary.
#  z360: the floor's other traders speak for themselves: "VINCE · take PNC: …" (floor_book.Book.say) is VINCE's line, with
#  the trade's id in HIS book as `ref`. Their kinds: scan, take, trim, close, note, limit.
# ============================================================
import json
import re
from pathlib import Path

VERSION = 1
BUILD = "z296"
WHO = ("VAL", "VERA", "floor")

# (pattern on the line without its leading spaces, who, kind, the group holding the ticker or None). First match wins.
_TK = r"([A-Z0-9][A-Z0-9.\-=^:/]{0,15})"
RULES = [
    (re.compile(r"^review " + _TK + r" (?:long|short)\b.*→ [A-Z]+"), "VAL", "review", 1),
    (re.compile(r"^opened " + _TK + r" "), "VAL", "take", 1),
    (re.compile(r"^closed " + _TK + r" "), "VAL", "close", 1),
    (re.compile(r"^trimmed " + _TK + r" "), "VAL", "trim", 1),
    (re.compile(r"^rotated out " + _TK + r" "), "VAL", "rotate", 1),
    (re.compile(r"^risk: skip " + _TK + r"\b"), "VERA", "veto", 1),
    (re.compile(r"^liquidity: skip " + _TK + r"\b"), "VERA", "veto", 1),
    (re.compile(r"^" + _TK + r": one contract .* is more than the .* available"), "VERA", "veto", 1),
    (re.compile(r"^risk: daily halt\b"), "VERA", "limit", None),
    (re.compile(r"^risk: "), "VERA", "limit", None),
    (re.compile(r"^(?:at max positions|fully invested|only \$[\d,]+ deployable)"), "VERA", "limit", None),
    (re.compile(r"^limits: "), "VERA", "limits", None),
    (re.compile(r"^skip " + _TK + r":"), "VAL", "pass", 1),
    (re.compile(r"^" + _TK + r": no option\b"), "VAL", "pass", 1),
    (re.compile(r"^" + _TK + r": .*→ "), "VAL", "note", 1),
    (re.compile(r"^reserved (?:a slot|\d+ slot)"), "VAL", "note", None),
    (re.compile(r"^(?:mode=|scores: |short side: |pattern factor: |alt research: |entries: )"), "VAL", "scan", None),
    (re.compile(r"^" + _TK + r"\s{2,}tech [-+]\d"), "VAL", "candidate", 1),       # an alt-research idea the gate weighed
    (re.compile(r"^(?:learning: |web context grades: )"), "VAL", "learning", None),
    (re.compile(r"^\d+ not traded - "), "floor", "data", None),
    (re.compile(r"^summary: "), "floor", "summary", None),
    (re.compile(r"^the floor's meeting: "), "floor", "summary", None),            # z413: then each new objection as "<ID> · note <ticker>: ..."
    (re.compile(r"^(?:market: |quotes: |regime: |regime certainty: |today's trends[: -]|early warning: |"
                r"(?:bond trend|fed|curve|credit|volatility|labor) \(context|credit ratings: |management score: |"
                r"Business Web (?:context|links): |IPO calendar: |filings / short: |patterns: |quant signals: |state: bankroll )"),
     "floor", "snapshot", None),
]
# z360: a line another trader said: "<ID> · <kind>[ <ticker>]: <words>"
OTHER = re.compile(r"^([A-Z][A-Z0-9]{2,11}) · (scan|take|trim|close|note|limit)(?: " + _TK + r")?: (.+)$", re.S)
# said once a session unless the words change (numbers aside); the rest - takes, passes, vetoes, exits - every time
ONCE = {"review", "snapshot", "limit", "limits", "learning", "data", "scan"}
_NUM = re.compile(r"[-+−]?\$?\d[\d,]*(?:\.\d+)?%?")


def minute_of(line):
    """A log line -> {who, kind, ticker?, text} or None (not part of the minutes)."""
    s = str(line or "").strip()
    if not s or s.startswith("::") or s.startswith("[") or len(s) > 2000:
        return None
    if s.startswith("summary: +0 opened · 0 closed"):
        return None                                        # nothing done this pass
    m = OTHER.match(s)
    if m:
        return {"who": m.group(1), "kind": m.group(2), "text": (f"{m.group(3)}: " if m.group(3) else "") + m.group(4), **({"ticker": m.group(3)} if m.group(3) else {})}
    for rx, who, kind, g in RULES:
        m = rx.match(s)
        if m:
            rec = {"who": who, "kind": kind, "text": s}
            if g:
                rec["ticker"] = m.group(g)
            return rec
    return None


def key_of(rec):
    """What makes a line 'said already': who, kind, ticker and the words with every number blanked."""
    return (rec.get("who"), rec.get("kind"), rec.get("ticker"), _NUM.sub("#", rec.get("text") or ""))


def refs_of(state, day, books=None):
    """{ticker: id} - the trade a line about a ticker means: the newest trade of that ticker opened, open or closed on
    the session day (the journal's own id, the decision log's key). z360: another trader's under "<ID> <ticker>"."""
    out = _refs(state, day)
    for who, b in (books or {}).items():
        out.update({f"{who} {k}": v for k, v in _refs(b, day).items()})
    return out


def _refs(state, day):
    best = {}
    for t in (state or {}).get("trades") or []:
        if not isinstance(t, dict) or not t.get("id") or not t.get("ticker") or t.get("status") == "void":
            continue
        if t.get("status") == "open" or str(t.get("exitDate") or "")[:10] == day or str(t.get("entryDate") or "")[:10] == day:
            tk = str(t["ticker"]).upper()
            at = str(t.get("entryAt") or t.get("entryDate") or "")
            if tk not in best or at >= best[tk][0]:
                best[tk] = (at, t["id"])
    return {k: v[1] for k, v in best.items()}


def read_day(path):
    """The day's records so far ([] when none; an unreadable line is skipped, never rewritten)."""
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for ln in f:
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(r, dict):
                    out.append(r)
    except OSError:
        pass
    return out


def append_minutes(path, lines, now_iso, refs=None):
    """z296: this pass's log lines -> the day's minutes (appended). -> counts {added, skipped, VAL, VERA, floor}."""
    p = Path(path)
    said = {key_of(r) for r in read_day(p) if r.get("kind") in ONCE}
    new, skipped = [], 0
    for ln in lines or []:
        rec = minute_of(ln)
        if not rec:
            continue
        k = key_of(rec)
        if rec["kind"] in ONCE:
            if k in said:
                skipped += 1
                continue
            said.add(k)
        out = {"t": now_iso, **rec}
        if rec.get("ticker") and refs and rec["kind"] in ("take", "close", "trim", "review", "rotate"):
            ref = refs.get(rec["ticker"].upper() if rec["who"] in WHO else f"{rec['who']} {rec['ticker'].upper()}")
            if ref:
                out["ref"] = ref
        new.append(out)
    n = {"added": len(new), "skipped": skipped, **{w: sum(1 for r in new if r["who"] == w) for w in WHO + tuple(sorted({r["who"] for r in new} - set(WHO)))}}
    if new:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            for r in new:
                f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")
    return n
