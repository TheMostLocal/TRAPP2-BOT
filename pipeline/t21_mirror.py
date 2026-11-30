# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/t21_mirror.py
#
#  z210 - TRAPP2-1's FILES FROM ITS MIRROR. GitHub disabled TheMostLocal/TRAPP2-1 on 11-24 (review pending); its
#  sixteen workflows now run on the owner's computer (the local runner), which publishes data/ to a PUBLIC Supabase
#  Storage bucket under the same paths:
#      https://raw.githubusercontent.com/TheMostLocal/TRAPP2-1/main/data/fx/rates.json
#   -> https://gixshznhazbnsnwzmyrr.supabase.co/storage/v1/object/public/mirror/TRAPP2-1/main/data/fx/rates.json
#  A TRAPP2-1 URL is tried on the mirror first, then on GitHub (if the repository comes back nothing has to change).
#  Public URLs only - no key or token is ever sent. Every other URL is not touched (callers check handles()).
#  Object names: characters the bucket refuses are written as "(" + UTF-8 hex + ")" - history/^GSPC.json ->
#  history/(5E)GSPC.json - the same rule as the runner's mirror.py and the app's mirror.js (tests share vectors).
#  Egress: the mirror is metered (Supabase free plan, 5 GB a month for the project), so one job keeps what it read in
#  a small disk cache ($RUNNER_TEMP): price history the whole job (8 h - it changes once a night), FRED series / the
#  Fed monitor / CBOE extras 1 h, everything else - prices, FX, the quad, regime certainty, the tape - never cached.
#  T21_MIRROR=off -> GitHub only; T21_MIRROR=<base url> -> another mirror (Cloudflare R2 ...).
#  One line at exit says what came from where: [t21-mirror] 14 file(s): 12 mirror (5 cached) · 0 GitHub · 2 missing
# ============================================================
import atexit
import gzip
import hashlib
import json
import os
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_MIRROR = "https://gixshznhazbnsnwzmyrr.supabase.co/storage/v1/object/public/mirror"
REPOS = ("TRAPP2-1",)
_RAW = re.compile(r"^https://raw\.githubusercontent\.com/(?P<owner>[^/]+)/(?P<repo>[^/]+)/(?:refs/heads/)?main/(?P<path>[^?#]+)")
KEY_SAFE = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789/!-_.*'):&$@=;+,")
URL_SAFE = "/!-_.*'():&$@=;+,"
TTL_RULES = (("data/history/", 8 * 3600), ("data/macro/quad", 0), ("data/macro/", 3600), ("data/fed/", 3600),
             ("data/extras/", 3600), ("data/", 0))
STATS = {"files": 0, "mirror": 0, "cached": 0, "github": 0, "missing": 0}
_reported = []


def base():
    b = (os.environ.get("T21_MIRROR") or DEFAULT_MIRROR).strip().rstrip("/")
    return "" if b.lower() in ("off", "0", "none", "github") else b


def mirror_key(path):
    """The object name for a repo path (decoded): data/history/^GSPC.json -> data/history/(5E)GSPC.json."""
    return "".join(ch if ch in KEY_SAFE else "(" + ch.encode("utf-8").hex().upper() + ")" for ch in path)


def _match(url):
    m = _RAW.match(url or "")
    return m if m and m.group("repo") in REPOS else None


def handles(url):
    """True for a TRAPP2-1 raw GitHub URL."""
    return _match(url) is not None


def candidates(url):
    """[mirror url, GitHub url] for a TRAPP2-1 URL (the query string is dropped on the mirror - GitHub raw ignores
    it too); [url] for anything else or with the mirror off."""
    m = _match(url)
    b = base()
    if not m or not b:
        return [url]
    path = urllib.parse.unquote(m.group("path"))
    return [f"{b}/{m.group('repo')}/main/{urllib.parse.quote(mirror_key(path), safe=URL_SAFE)}", url]


def ttl(url):
    m = _match(url)
    if not m:
        return 0
    path = urllib.parse.unquote(m.group("path"))
    for p, s in TTL_RULES:
        if path.startswith(p):
            return s
    return 0


def _cache_path(url):
    d = os.path.join(os.environ.get("RUNNER_TEMP") or tempfile.gettempdir(), "t21_mirror_cache")
    return os.path.join(d, hashlib.sha1(url.encode()).hexdigest() + ".json")


def _report():
    if STATS["files"] and not _reported:
        _reported.append(1)
        print(f"[t21-mirror] {STATS['files']} file(s): {STATS['mirror']} mirror ({STATS['cached']} cached) · "
              f"{STATS['github']} GitHub · {STATS['missing']} missing" + ("" if base() else " (mirror off)"), flush=True)


atexit.register(_report)


def _get(url, timeout, ua):
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
            raw = gzip.decompress(raw)
    return json.loads(raw.decode("utf-8"))


def fetch_json(url, timeout=30, ua="valuatio", log=None):
    """A TRAPP2-1 JSON file: the mirror (or this job's cache of it), else GitHub; None when neither has it.
    Quiet on a miss (the mirror may not hold every file yet); a GitHub error other than 404 is logged, as before."""
    STATS["files"] += 1
    cands = candidates(url)
    keep = ttl(url)
    for i, u in enumerate(cands):
        mirror = i == 0 and len(cands) > 1
        cp = _cache_path(u) if (mirror and keep) else None
        if cp:
            try:
                if time.time() - os.path.getmtime(cp) < keep:
                    with open(cp) as f:
                        d = json.load(f)
                    STATS["mirror"] += 1
                    STATS["cached"] += 1
                    return d
            except Exception:
                pass
        try:
            d = _get(u, timeout, ua)
        except urllib.error.HTTPError as e:
            if not mirror and e.code != 404 and log:
                log(f"  ! HTTP {e.code} for {u}")
            continue
        except Exception as e:
            if not mirror and log:
                log(f"  ! fetch failed {u}: {e}")
            continue
        STATS["mirror" if mirror else "github"] += 1
        if cp:
            try:
                os.makedirs(os.path.dirname(cp), exist_ok=True)
                tmp = cp + ".tmp"
                with open(tmp, "w") as f:
                    json.dump(d, f)
                os.replace(tmp, cp)
            except Exception:
                pass
        return d
    STATS["missing"] += 1
    return None
