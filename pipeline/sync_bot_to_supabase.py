#!/usr/bin/env python3
"""
sync_bot_to_supabase.py — push bot_training_data.json → Supabase bot_trades.

Server-side (GitHub Actions). Uses the SERVICE ROLE key. The bot file's `trades`
array IS the transaction history; each trade row is upserted by id so the
`bot_trades` table (and the bot_trades_closed / bot_signal_performance views)
stay current without opening the app.

Env (repo secrets):
  SUPABASE_URL          the BOT project URL
  SUPABASE_SERVICE_KEY  the service_role key
"""
import json, os, sys, urllib.request, urllib.error
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import trade_sync as ts   # z112: shared merge rule (runner pull / this push / the app)
from datetime import datetime, timezone

# ---- Supabase credentials (same block in every Valuatio sync script) --------
# Picks whichever configured key is actually a SERVICE key (legacy JWT with
# role=service_role, or a new sb_secret_ key), so a wrong value in ONE of the
# two secret names can't silently downgrade writes to anon. Never prints keys.
import base64 as _sb_b64, json as _sb_json, os as _sb_os, re as _sb_re
# z121: the runner is the only trader - Supabase mirrors the journal exactly (the
# repo version always wins; rows the journal doesn't have are marked void).
# RUNNER_APP_TRADES=1 restores the z112 two-way merge.
RUNNER_ONLY = os.environ.get("RUNNER_APP_TRADES", "").strip().lower() not in ("1", "true", "yes")
def _sb_auth(key):
    """z345 (STATUS ⏰ 168 (a)): Supabase's new keys (sb_secret_... / sb_publishable_...) are not JWTs and go on the `apikey`
    header only. A legacy JWT key also goes on `Authorization: Bearer`, exactly as before - today's requests don't change,
    and a new key works the day it is swapped into the secret."""
    h = {"apikey": key}
    if isinstance(key, str) and key.startswith("eyJ") and key.count(".") == 2:
        h["Authorization"] = f"Bearer {key}"
    return h


def _sb_claims(k):
    try:
        seg = k.split(".")[1]; seg += "=" * (-len(seg) % 4)
        return _sb_json.loads(_sb_b64.urlsafe_b64decode(seg))
    except Exception:
        return {}
def _sb_kind(k):
    k = (k or "").strip()
    if not k: return "missing"
    if k.startswith("sb_secret_"): return "secret"
    if k.startswith("sb_publishable_"): return "publishable"
    if k.count(".") == 2: return _sb_claims(k).get("role") or "jwt(no role)"
    return "unrecognized"
def _sb_url():
    u = (_sb_os.environ.get("SUPABASE_URL") or "").strip().rstrip("/")
    return _sb_re.sub(r"/rest/v1$", "", u)
def _sb_pick_key():
    names = ("SUPABASE_SERVICE_ROLE", "SUPABASE_SERVICE_KEY", "SUPABASE_KEY", "SUPABASE_ANON_KEY")
    vals = [(n, (_sb_os.environ.get(n) or "").strip()) for n in names]
    have = [(n, v) for n, v in vals if v]
    good = [(n, v) for n, v in have if _sb_kind(v) in ("service_role", "secret")]
    name, key = (good or have or [(None, "")])[0]
    print("[supabase] " + (", ".join(f"{n}={_sb_kind(v)}" for n, v in have) or "no keys set")
          + f" -> using {name or 'none'}")
    if key and _sb_kind(key) not in ("service_role", "secret"):
        print(f"::warning::{name} is a '{_sb_kind(key)}' key, not service_role/secret - "
              "service-only tables (ticker_snapshot, regime_timeline, bot_equity) will reject writes")
    distinct = {v for n, v in have if n in names[:2]}
    if len(distinct) > 1:
        print("::warning::SUPABASE_SERVICE_ROLE and SUPABASE_SERVICE_KEY differ - set both to the same service key")
    ref = _sb_claims(key).get("ref") if key.count(".") == 2 else None
    m = _sb_re.match(r"https://([a-z0-9]+)\.supabase\.co$", _sb_url())
    if ref and m and ref != m.group(1):
        print(f"::error::key belongs to Supabase project '{ref}' but SUPABASE_URL points at '{m.group(1)}' (keys from the other project?)")
    return key
def _sb_finite(obj):
    if isinstance(obj, float):
        return obj if obj == obj and obj not in (float("inf"), float("-inf")) else None
    if isinstance(obj, dict):
        return {k: _sb_finite(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sb_finite(v) for v in obj]
    return obj
# -----------------------------------------------------------------------------
URL = _sb_url()
KEY = _sb_pick_key()
TABLE = "bot_trades"
DATA = "data/bot_training_data.json"

def _req(method, path, body=None, headers=None):
    h = {**_sb_auth(KEY), "Content-Type": "application/json"}
    if headers: h.update(headers)
    data = json.dumps(_sb_finite(body), allow_nan=False).encode() if body is not None else None
    req = urllib.request.Request(URL + path, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()

# ---- Scheduled-run freshness guard -------------------------------------------
# bot_runner rewrites generatedAt on every real run and mirrors to Supabase in
# the same job. The hourly SCHEDULED run is only a backstop; replaying an old
# repo copy would revert trades the app has since updated in Supabase. So a
# scheduled run only syncs a file generated within BOT_SYNC_MAX_AGE_H (default
# 96 h = covers the Fri -> Mon gap between weekday bot runs).
MAX_AGE_H = float(os.environ.get("BOT_SYNC_MAX_AGE_H") or 96)


def _stale_for_schedule(d):
    if (os.environ.get("SYNC_TRIGGER") or "").strip() != "schedule":
        return False
    ts = d.get("generatedAt") if isinstance(d, dict) else None
    try:
        gen = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if gen.tzinfo is None:
            gen = gen.replace(tzinfo=timezone.utc)
        age_h = (datetime.now(timezone.utc) - gen).total_seconds() / 3600
    except Exception:
        age_h = None
    if age_h is not None and age_h <= MAX_AGE_H:
        return False
    shown = "unknown age" if age_h is None else f"{age_h:.0f}h old"
    print(f"::notice::bot: scheduled sync SKIPPED - repo file is {shown} (generatedAt={ts}); "
          "the bot-runner job mirrors fresh trades itself, and a push/manual run always syncs.")
    return True
# -----------------------------------------------------------------------------


def main():
    if not URL or not KEY:
        print("✗ Missing creds. Set SUPABASE_URL and one of SUPABASE_SERVICE_KEY / SUPABASE_SERVICE_ROLE as repo secrets."); return 1
    if not os.path.exists(DATA):
        print(f"No {DATA} — nothing to sync."); return 0
    d = json.load(open(DATA))
    if _stale_for_schedule(d):
        return 0
    # Accept both the standalone training export and an XTRAPP-style dump.
    trades = d.get("trades")
    if trades is None and isinstance(d.get("bot"), dict):
        trades = d["bot"].get("bets")
    trades = trades or []
    now = datetime.now(timezone.utc).isoformat()

    # z112: never overwrite a NEWER version the app wrote. Read what Supabase has
    # and upsert only trades where the repo's version wins under the shared rule
    # (trade_sync.winner: closed beats open, more trims beat fewer, else later
    # updatedAt) or that Supabase doesn't have yet.
    remote = {}
    off = 0
    while True:
        st, body = _req("GET", f"/rest/v1/{TABLE}?select=id,trade&order=id&limit=1000&offset={off}")
        if st != 200:
            print(f"::warning::could not read {TABLE} first (HTTP {st}) - pushing everything as before")
            remote = None
            break
        page = json.loads(body or "[]")
        for r in page:
            if isinstance(r, dict) and isinstance(r.get("trade"), dict):
                remote[r.get("id")] = r["trade"]
        if len(page) < 1000:
            break
        off += 1000
    rows, kept = [], 0
    for i, t in enumerate(trades):
        tid = t.get("id") or f"{t.get('ticker','TX')}-{t.get('entryDate','')}-{i}"
        if not RUNNER_ONLY and remote is not None and tid in remote and ts.winner(t, remote[tid]) == "remote":
            kept += 1                       # Supabase holds a newer version (the app's) - leave it
            continue
        if remote is not None and tid in remote and remote[tid] == t:
            continue                        # identical - nothing to write
        rows.append({"id": tid, "trade": t, "updated_at": now})
    if kept:
        print(f"  kept {kept} newer app version(s) in Supabase (the next runner pull brings them into the repo)")
    # z116: runner trades in Supabase that the repo journal doesn't have came from
    # runs whose state was never committed - mark them void (kept for audit,
    # ignored by the app and the ledger) instead of letting devices load them.
    if remote:
        repo_ids = {t.get("id") for t in trades}
        for rid, rt in remote.items():
            if rid not in repo_ids and (RUNNER_ONLY or ts.is_runner_id(rid)) and rt.get("status") != "void":
                v = dict(rt, status="void", updatedAt=now,
                         voidReason=("runner run never saved (z116 commit fix)" if ts.is_runner_id(rid)
                                     else "not in the runner's journal (runner-only trading, z121)"))
                rows.append({"id": rid, "trade": v, "updated_at": now})
        nv = sum(1 for r in rows if r["trade"].get("status") == "void")
        if nv:
            print(f"  marking {nv} unsaved-run runner trade(s) void in Supabase")

    sent, failed = 0, 0
    for i in range(0, len(rows), 100):
        chunk = rows[i:i+100]
        st, body = _req("POST", f"/rest/v1/{TABLE}?on_conflict=id", chunk,
                        {"Prefer": "resolution=merge-duplicates,return=minimal"})
        if st in (200, 201, 204): sent += len(chunk)
        else:
            print(f"::error::bot_trades upsert chunk {i} -> HTTP {st}: {body[:200]}")
            failed += 1
    if failed:
        print(f"X bot -> Supabase: {sent}/{len(rows)} trade(s) upserted, {failed} chunk(s) rejected")
        return 1
    print(f"✓ bot → Supabase: upserted {sent} trade(s)")
    return 0

if __name__ == "__main__":
    sys.exit(main())
