# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/trade_book.py
#
#  z138 - HOW THE BOT HOLDS THINGS. Pure helpers used by bot_runner.py:
#   • Three horizons for longs AND shorts - SHORT (~2 weeks), MEDIUM (~2 months), LONG
#     (~6+ months) - each with its own minimum hold, stop, target and option expiry window.
#     Nothing the bot opens is closed the next day: inside the minimum hold only a disaster
#     move (shares) or expiry settlement (options) can close it.
#   • A mix: the open book is steered toward ~35 % short / 40 % medium / 25 % long, so the
#     record covers every kind of trade (the data trains on variety, not one habit).
#   • Options: calls for longs, puts for shorts (defined risk - the premium is the most it
#     can lose), used for high conviction and for catalysts inside the horizon; the expiry
#     is chosen for the horizon (time management) and marked from the TRAPP2-OPTIONS chain.
#   • Catalysts: the next earnings date + the name's beat record (TRAPP2-ANALYTICS
#     earnings calendar) - timing for the short horizon and a signal in the blend.
#   • A review of every open position on every pass: what it is, how it's doing, what's
#     coming (catalyst / stop / target / expiry), and what the bot decided and why.
# ============================================================
import math
from datetime import date, datetime, timedelta

HZ = {
    #          planned days, min hold (sessions), stop / target (shares, frac), disaster stop inside the hold,
    #          option expiry window (calendar days), option take-profit (x premium), roll-off DTE
    "short":  {"days": 10,  "min_hold": 2,  "stop": 0.07, "target": 0.12, "disaster": 0.12,
               "dte": (14, 45),   "opt_tp": 1.00, "exit_dte": 5,  "delta": 0.45},
    "medium": {"days": 40,  "min_hold": 5,  "stop": 0.12, "target": 0.25, "disaster": 0.18,
               "dte": (45, 120),  "opt_tp": 1.50, "exit_dte": 14, "delta": 0.50},
    "long":   {"days": 180, "min_hold": 15, "stop": None, "target": None, "disaster": 0.25,
               "dte": (180, 560), "opt_tp": 2.00, "exit_dte": 30, "delta": 0.65},
}
MIX_TARGET = {"short": 0.35, "medium": 0.40, "long": 0.25}
OPT_CONF = 0.68                 # conviction that earns an options trade (or a catalyst inside the horizon)
# z186: options were sized like stock (1.0 → 2.5 % of the bankroll, 4 % deep): five medium-term calls stopped at
# -57 .. -67 % and a put credit spread lost 2.6 % of the book in one trade. A premium is the most a trade can lose,
# so it IS the risk: 0.4 → 1.0 % with confidence, 1.5 % for deep conviction, all premium at risk <= 6 %.
OPT_TRADE_PCT = (0.004, 0.010)  # premium per option trade: 0.4 % → 1.0 % of the bankroll with confidence
DEEP_CONV, DEEP_PCT = 0.85, 0.015  # deep conviction (≥ 0.85): up to 1.5 % of the bankroll in premium - the big-money trades


def option_budget(bankroll, conf, explore=False):
    """Premium for one option trade. Exploratory trades are smaller, but never below the normal floor."""
    if conf >= DEEP_CONV:
        return bankroll * DEEP_PCT                     # deep conviction is sized as such, exploratory or not
    pct = OPT_TRADE_PCT[0] + (OPT_TRADE_PCT[1] - OPT_TRADE_PCT[0]) * max(0.0, min(1.0, (conf - 0.5) / (DEEP_CONV - 0.5)))
    if explore:
        pct = max(OPT_TRADE_PCT[0], pct * 0.7)
    return bankroll * pct
OPT_BOOK_PCT = 0.06             # all premium at risk ≤ 6 % of the bankroll (z186; was 12 %)
OPT_STOP = 0.50                 # −50 % of the premium (after the minimum hold)
OPT_FEE = 0.65                  # $ per contract per side
MIN_OI, MIN_VOL = 50, 5         # liquidity
MAX_SPREAD = 0.15               # (ask − bid) ≤ 15 % of mid (or ≤ $0.10)
CHAIN_MAX_AGE_D = 3             # a chain older than this isn't traded on


def _d(s):
    try:
        return date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


def sessions_between(d0, d1, day_status=None):
    """NYSE sessions after d0 up to and including d1 (weekends and, with market_hours, holidays out)."""
    a, b = _d(d0), _d(d1)
    if not a or not b or b <= a:
        return 0
    n, d = 0, a
    while d < b:
        d += timedelta(days=1)
        if d.weekday() >= 5:
            continue
        if day_status:
            try:
                if not day_status(d)[0]:
                    continue
            except Exception:
                pass
        n += 1
    return n


# ---------------------------------------------------------------- catalysts
def catalyst_info(cal, ticker, today):
    """{type, date, days, time, est, beatRate, avgSurprise, n} for the next earnings, or None."""
    c = (cal or {}).get(str(ticker or "").upper())
    if not c:
        return None
    nx = c.get("next") or {}
    days = None
    if nx.get("date"):
        dd = _d(nx["date"])
        if dd:
            days = (dd - _d(today)).days
    return {"type": "earnings", "date": nx.get("date"), "days": days, "time": nx.get("time") or "",
            "est": nx.get("est"), "beatRate": c.get("beatRate"), "avgSurprise": c.get("avgSurprise"), "n": c.get("n") or 0}


def catalyst_signal(info):
    """Signed −0.5…+0.5: a name that beats (and by how much) leans long into its report, one that
    misses leans short; strongest with the report 1–15 days out, fading beyond 45 days."""
    if not info or info.get("beatRate") is None:
        return None
    br, av, n = info["beatRate"], info.get("avgSurprise") or 0.0, info.get("n") or 0
    v = (br - 0.5) * 1.0 + max(-0.25, min(0.25, av / 20.0))
    d = info.get("days")
    t = 1.0 if (d is not None and 1 <= d <= 15) else 0.6 if (d is not None and 16 <= d <= 45) else 0.3
    v *= t * (1.0 if n >= 4 else 0.5)
    return round(max(-0.5, min(0.5, v)), 3)


# ---------------------------------------------------------------- horizon + mix
def open_mix(trades):
    m = {"short": 0, "medium": 0, "long": 0}
    for t in trades:
        if t.get("status") == "open":
            m[horizon_class(t)] += 1
    return m


def horizon_class(t):
    h = t.get("horizonClass")
    if h in HZ:
        return h
    return "long" if t.get("horizonType") == "core" else "medium"     # pre-z138 trades: core → long, swing → medium


def choose_horizon(conf, lean, cat, direction, mix, core_conf=0.62):
    """The horizon the signals ask for, nudged toward the mix the book is short of."""
    aligned_cat = cat and cat.get("days") is not None and 2 <= cat["days"] <= 12 and \
        cat.get("beatRate") is not None and ((cat["beatRate"] >= 0.6) if direction == "long" else (cat["beatRate"] <= 0.45))
    if aligned_cat:
        want, why = "short", f"earnings in {cat['days']}d - a catalyst trade"
    elif conf >= core_conf and lean >= 0.55:
        want, why = "long", f"conf {conf:.2f} on slow signals (lean {lean:.2f})"
    elif lean < 0.35:
        want, why = "short", f"momentum-led (lean {lean:.2f})"
    else:
        want, why = "medium", f"mixed signals (lean {lean:.2f})"
    total = sum(mix.values()) or 1
    share = {k: mix[k] / total for k in mix}
    over = share[want] - MIX_TARGET[want]
    steered = False
    if over > 0.10 and not aligned_cat:
        # a borderline name may take the neighbouring horizon the book lacks
        nbrs = {"short": ["medium"], "medium": ["short", "long"], "long": ["medium"]}[want]
        need = sorted(nbrs, key=lambda k: share[k] - MIX_TARGET[k])
        alt = need[0]
        if share[alt] - MIX_TARGET[alt] < -0.05 and (alt != "long" or conf >= core_conf - 0.07):
            why += f"; steered {want}→{alt} (book {share[want]:.0%} {want} vs {MIX_TARGET[want]:.0%} target)"
            want, steered = alt, True
    return want, why, steered


# ---------------------------------------------------------------- options
def chain_fresh(chain, today):
    if not isinstance(chain, dict) or not chain.get("expiries"):
        return False
    a = _d(chain.get("asOf"))
    return bool(a and (_d(today) - a).days <= CHAIN_MAX_AGE_D)


def pick_contract(chain, direction, hclass, today, cat=None):
    """Call for a long, put for a short: expiry inside the horizon's window (and after the catalyst
    + 5 days), the strike nearest the horizon's delta, liquid and with a sane spread. Fill at the ask."""
    if not chain_fresh(chain, today):
        return None, "no fresh chain"
    lo, hi = HZ[hclass]["dte"]
    t0 = _d(today)
    after = (_d(cat["date"]) + timedelta(days=5)) if (cat and cat.get("date") and _d(cat["date"])) else None
    def window(a, b):
        out = []
        for e in chain.get("expiries") or []:
            ed = _d(e.get("expiry"))
            if not ed:
                continue
            dte = (ed - t0).days
            if a <= dte <= b and (after is None or ed >= after):
                out.append((dte, e))
        return out
    exps = window(lo, hi)
    if not exps:
        # the chains sample expiries (weeklies, then monthlies, then LEAPS): with nothing inside the
        # window, take the nearest one past it (up to 1.8x) - more time than planned, never less
        exps = sorted(window(lo, int(hi * 1.8)), key=lambda x: x[0])[:1]
    if not exps:
        return None, f"no expiry {lo}-{int(hi * 1.8)} days out"
    mid_target = (lo + hi) / 2 if hclass != "long" else lo + 60
    exps.sort(key=lambda x: abs(x[0] - mid_target))
    kind = "call" if direction == "long" else "put"
    want = HZ[hclass]["delta"]
    for dte, e in exps[:3]:
        best = None
        for o in e.get("calls" if kind == "call" else "puts") or []:
            bid, ask, mid = o.get("bid") or 0, o.get("ask") or 0, o.get("mid") or 0
            if not (ask > 0 and mid > 0):
                continue
            if (o.get("openInterest") or 0) < MIN_OI and (o.get("volume") or 0) < MIN_VOL:
                continue
            if (ask - bid) > max(0.10, MAX_SPREAD * mid):
                continue
            dl = o.get("delta")
            score = abs(abs(dl) - want) if dl is not None else abs((o.get("strike") or 0) - (chain.get("spot") or 0)) / max(1e-9, chain.get("spot") or 1)
            if best is None or score < best[0]:
                best = (score, o)
        if best:
            o = best[1]
            return {"type": kind, "strike": o["strike"], "expiry": e["expiry"], "dte": dte, "ask": o["ask"], "bid": o.get("bid"),
                    "mid": o.get("mid"), "delta": o.get("delta"), "iv": o.get("iv"), "oi": o.get("openInterest"),
                    "chainAsOf": chain.get("asOf"), "spot": chain.get("spot")}, "ok"
    return None, "no liquid contract near the target delta"


def _ncdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def bs_price(kind, S, K, T, r, iv):
    if not (S and K and T and iv) or S <= 0 or K <= 0 or T <= 0 or iv <= 0:
        return max(0.0, (S - K) if kind == "call" else (K - S)) if (S and K) else None
    d1 = (math.log(S / K) + (r + iv * iv / 2) * T) / (iv * math.sqrt(T))
    d2 = d1 - iv * math.sqrt(T)
    if kind == "call":
        return S * _ncdf(d1) - K * math.exp(-r * T) * _ncdf(d2)
    return K * math.exp(-r * T) * _ncdf(-d2) - S * _ncdf(-d1)


CHAIN_SPOT_TOL = 0.05     # z229: a chain whose own spot is 5 %+ off the stock's price is another day's - not a mark


def chain_usable(chain, spot):
    """z229: the chain's quotes belong to today's stock price (its spot within CHAIN_SPOT_TOL of the mark's)."""
    cs = (chain or {}).get("spot") if isinstance(chain, dict) else None
    try:
        return not (cs and spot and abs(float(cs) / float(spot) - 1) > CHAIN_SPOT_TOL)
    except (TypeError, ValueError, ZeroDivisionError):
        return True


def half_spread_bps(dollar_volume, base=2.0):
    """z256: the modelled half spread a share trade pays on each side, from the name's 20-day dollar volume - the SAME
    formula as TRAPP2-QUANT quant/backtest.py half_spread_bps (z174): ~2 bps at $200M a day, ~4 at $50M, ~9 at $10M,
    15 at most, 1 at least; no figure -> the base 2 bps."""
    try:
        dv = float(dollar_volume) if dollar_volume else 0.0
    except (TypeError, ValueError):
        dv = 0.0
    if dv <= 0 or dv != dv:
        return base
    return max(1.0, min(15.0, base * (2e8 / max(dv, 1e6)) ** 0.5))


def two_sided(o):
    """z250: (bid, ask) when the contract has a two-sided market (bid > 0, ask >= bid), else (None, None).
    A 11-09 0950 ET: the Jan-2027 180 call had no bid and an ask near 11.20; TRAPP2-OPTIONS then averaged the missing bid
    as 0, so its 'mid' read 5.60 - the bot marked the call at 5.60, stopped out at -61 % and booked the exit at 5.60 with
    no bid to sell into (the exit falls back to the mid when there is no bid). A mark, a stop and an exit now need both
    sides; without them the model prices the contract (TRAPP2-OPTIONS z250 stores no mid for a one-sided quote either)."""
    try:
        bid, ask = float(o.get("bid") or 0), float(o.get("ask") or 0)
    except (TypeError, ValueError):
        return None, None
    return (bid, ask) if (bid > 0 and ask > 0 and ask >= bid) else (None, None)


def option_mark(pos, chain, spot, today):
    """(mark per share, bid per share, source). The same contract in the latest chain (mid; bid for
    an exit) - else Black-Scholes at the entry IV - and intrinsic from the expiry date on.
    z250: only a two-sided quote (two_sided) is a chain mark - the mid is (bid + ask) / 2 and the exit side is the bid.
    z229: a chain quote is used only when it can be real - the chain's spot near the stock's, the mid not below the
    contract's intrinsic value (EOG 12-02: a 145 / 155 call spread marked 0.60 with the stock at 155, worth ~6, closed
    as a -103 % "spread-stop"); otherwise the model prices it."""
    kind, K, exp = pos.get("optionType"), pos.get("optionStrike"), pos.get("optionExpiry")
    ed, t0 = _d(exp), _d(today)
    intrinsic = max(0.0, (spot - K) if kind == "call" else (K - spot)) if (spot and K) else None
    if ed and t0 and t0 >= ed:
        return intrinsic, intrinsic, "expiry (intrinsic)"
    if isinstance(chain, dict) and chain_usable(chain, spot):
        for e in chain.get("expiries") or []:
            if str(e.get("expiry"))[:10] != str(exp)[:10]:
                continue
            for o in e.get("calls" if kind == "call" else "puts") or []:
                if abs((o.get("strike") or 0) - K) < 1e-6:
                    bid, ask = two_sided(o)
                    if bid is None:
                        break                                 # z250: no bid or no ask - not a market: the model instead
                    mid = round((bid + ask) / 2.0, 4)
                    if intrinsic is not None and mid < intrinsic - max(0.10, 0.05 * intrinsic):
                        break                                 # below intrinsic: stale / mismatched - the model instead
                    return mid, bid, f"chain {str(chain.get('asOf'))[:16]}"
    if ed and t0 and spot:
        T = max(1, (ed - t0).days) / 365.0
        p = bs_price(kind, spot, K, T, 0.04, pos.get("optionIV") or 0.4)
        if p is not None:
            return p, p * 0.97, "model (Black-Scholes, entry IV)"
    return None, None, "no mark"


def option_pnl(pos, px_per_share, fee_sides=1):
    c = pos.get("optionContracts") or 0
    return round((px_per_share - (pos.get("optionPremium") or 0)) * 100 * c - OPT_FEE * c * fee_sides, 2)


# ---------------------------------------------------------------- z167: the IV regime decides the structure
# IV high (top 20 % of its own year)  -> SELL premium: credit spreads (defined risk - never naked)
# IV middle 60 %                       -> verticals: credit spreads in the upper half of the band, debit spreads in the lower
# IV low (bottom 20 %)                 -> BUY premium: a long call / put
# IV rank comes from TRAPP2-OPTIONS (its stored 30-day ATM surface, once it has 20+ days); until then implied vs
# realised volatility stands in: IV / HV20 >= 1.35 is rich, <= 0.90 is cheap.
IV_UPPER, IV_LOWER, IV_MID_SPLIT = 80.0, 20.0, 50.0
IVHV_RICH, IVHV_CHEAP, IVHV_MID_SPLIT = 1.35, 0.90, 1.10
SPREADS = {
    #  structure            leg kind   bias      long-leg delta  short-leg delta  credit?
    "bull_call_debit":  {"kind": "call", "bias": "long",  "long": 0.55, "short": 0.30, "credit": False},
    "bear_put_debit":   {"kind": "put",  "bias": "short", "long": 0.55, "short": 0.30, "credit": False},
    "bull_put_credit":  {"kind": "put",  "bias": "long",  "long": 0.20, "short": 0.30, "credit": True},     # ~10-wide wings on
    "bear_call_credit": {"kind": "call", "bias": "short", "long": 0.20, "short": 0.30, "credit": True},     # liquid names
}
CREDIT_DTE = (25, 50)                  # credit spreads: the theta window
CREDIT_MIN_FRACTION = 0.20             # a credit worth at least a fifth of the width
CREDIT_TP, CREDIT_STOP = 0.50, 2.0     # take 50 % of the credit; stop when the loss reaches 2x the credit
DEBIT_TP = 0.60                        # take 60 % of a debit spread's maximum gain
CREDIT_EXIT_DTE = 7                    # close credit spreads a week out (gamma, assignment)


def realized_vol(closes, n=20):
    c = [float(x) for x in (closes or []) if x]
    if len(c) < n + 1:
        return None
    r = [math.log(c[i] / c[i - 1]) for i in range(len(c) - n, len(c)) if c[i - 1] > 0 and c[i] > 0]
    if len(r) < n - 2:
        return None
    m = sum(r) / len(r)
    return math.sqrt(sum((x - m) ** 2 for x in r) / (len(r) - 1)) * math.sqrt(252)


def iv_regime(summary_row, closes=None):
    """{'regime': upper|middle|lower, 'lean': credit|debit (middle only), 'basis', 'ivPct', 'ivHv', 'iv30', 'hv20'}."""
    s = summary_row or {}
    iv30 = s.get("atmIv30") or s.get("atmIv")
    rk = s.get("ivRank") or {}
    out = {"iv30": iv30, "ivPct": None, "ivHv": None, "hv20": None}
    if rk.get("percentile") is not None and (rk.get("n") or 0) >= 20:
        p = float(rk["percentile"])
        out.update(ivPct=p, basis=f"IV percentile {p:.0f} of {rk['n']} days")
        out["regime"] = "upper" if p >= IV_UPPER else ("lower" if p <= IV_LOWER else "middle")
        out["lean"] = ("credit" if p >= IV_MID_SPLIT else "debit") if out["regime"] == "middle" else None
        return out
    hv = realized_vol(closes)
    out["hv20"] = round(hv, 4) if hv else None
    if iv30 and hv:
        q = iv30 / hv
        out.update(ivHv=round(q, 3), basis=f"IV {iv30:.0%} vs 20-day realised {hv:.0%} (x{q:.2f}; IV rank needs 20 days of history)")
        out["regime"] = "upper" if q >= IVHV_RICH else ("lower" if q <= IVHV_CHEAP else "middle")
        out["lean"] = ("credit" if q >= IVHV_MID_SPLIT else "debit") if out["regime"] == "middle" else None
        return out
    out.update(regime="middle", lean="debit", basis="no IV history or realised volatility - middle, debit (defined risk)")
    return out


def choose_structure(direction, reg):
    up = direction == "long"
    r = (reg or {}).get("regime") or "middle"
    if r == "lower":
        return "long_call" if up else "long_put"
    if r == "upper" or (reg or {}).get("lean") == "credit":
        return "bull_put_credit" if up else "bear_call_credit"
    return "bull_call_debit" if up else "bear_put_debit"


def _liquid(o):
    bid, ask, mid = o.get("bid") or 0, o.get("ask") or 0, o.get("mid") or 0
    if not (ask > 0 and mid > 0):
        return False
    if (o.get("openInterest") or 0) < MIN_OI and (o.get("volume") or 0) < MIN_VOL:
        return False
    return (ask - bid) <= max(0.10, MAX_SPREAD * mid)


def pick_spread(chain, structure, hclass, today, cat=None):
    """Two legs, one expiry: the long leg near its delta, the short leg near its delta on the right side of it.
    Conservative fills: the long leg at the ask, the short leg at the bid. -> (spread, why)."""
    sp = SPREADS.get(structure)
    if not sp:
        return None, f"unknown structure {structure}"
    if not chain_fresh(chain, today):
        return None, "no fresh chain"
    t0 = _d(today)
    lo, hi = CREDIT_DTE if sp["credit"] else HZ[hclass]["dte"]
    after = (_d(cat["date"]) + timedelta(days=5)) if (cat and cat.get("date") and _d(cat["date"]) and not sp["credit"]) else None
    exps = []
    for e in chain.get("expiries") or []:
        ed = _d(e.get("expiry"))
        if ed and lo <= (ed - t0).days <= int(hi * 1.5) and (after is None or ed >= after):
            exps.append(((ed - t0).days, e))
    if not exps:
        return None, f"no expiry {lo}-{int(hi * 1.5)} days out"
    target = (lo + hi) / 2
    exps.sort(key=lambda x: abs(x[0] - target))
    kind = sp["kind"]
    for dte, e in exps[:3]:
        rows = [o for o in (e.get("calls" if kind == "call" else "puts") or []) if _liquid(o) and o.get("delta") is not None]
        if len(rows) < 2:
            continue
        near = lambda want: min(rows, key=lambda o: abs(abs(o["delta"]) - want))
        L, S = near(sp["long"]), near(sp["short"])
        if L["strike"] == S["strike"]:
            continue
        # strike order: call debit long < short; put debit long > short; put credit short > long; call credit short < long
        ok_order = {"bull_call_debit": L["strike"] < S["strike"], "bear_put_debit": L["strike"] > S["strike"],
                    "bull_put_credit": S["strike"] > L["strike"], "bear_call_credit": S["strike"] < L["strike"]}[structure]
        if not ok_order:
            continue
        width = abs(L["strike"] - S["strike"])
        net = float(L["ask"]) - float(S["bid"])            # > 0 a debit, < 0 a credit
        if sp["credit"]:
            credit = -net
            if credit < CREDIT_MIN_FRACTION * width:
                continue
            max_loss, max_gain = width - credit, credit
            be = S["strike"] - credit if kind == "put" else S["strike"] + credit
        else:
            if not (0 < net < width):
                continue
            max_loss, max_gain = net, width - net
            be = L["strike"] + net if kind == "call" else L["strike"] - net
        if max_gain <= 0 or max_loss <= 0:
            continue
        legs = [{"type": kind, "strike": L["strike"], "side": "long", "price": round(float(L["ask"]), 4), "mid": L.get("mid"),
                 "delta": L.get("delta"), "iv": L.get("iv")},
                {"type": kind, "strike": S["strike"], "side": "short", "price": round(float(S["bid"]), 4), "mid": S.get("mid"),
                 "delta": S.get("delta"), "iv": S.get("iv")}]
        net_delta = round((L.get("delta") or 0) - (S.get("delta") or 0), 3)
        return {"structure": structure, "type": kind, "expiry": e["expiry"], "dte": dte, "legs": legs, "net": round(net, 4),
                "width": round(width, 4), "maxLoss": round(max_loss, 4), "maxGain": round(max_gain, 4), "breakeven": round(be, 4),
                "credit": sp["credit"], "delta": net_delta, "iv": S.get("iv"), "chainAsOf": chain.get("asOf"), "spot": chain.get("spot")}, "ok"
    return None, "no liquid pair of strikes at the target deltas" + (" with enough credit" if sp["credit"] else "")


def spread_value(pos, chain, spot, today):
    """(value per share at mids, value per share if closed now, source). Signed: long legs +, short legs -.
    A credit spread is worth a negative amount (it costs that much to buy back)."""
    mid_v = exit_v = 0.0
    srcs = set()
    legs = pos.get("optionLegs") or []
    width = pos.get("optionWidth") or (abs(legs[0]["strike"] - legs[1]["strike"]) if len(legs) == 2 else None)
    for lg in legs:
        sub = {"optionType": lg["type"], "optionStrike": lg["strike"], "optionExpiry": pos.get("optionExpiry"), "optionIV": lg.get("iv") or pos.get("optionIV")}
        m, b, src = option_mark(sub, chain, spot, today)
        if m is None:
            return None, None, "no mark for a leg"
        srcs.add(src.split(" ")[0])
        if lg["side"] == "long":
            mid_v += m
            exit_v += b if b is not None else m                      # sell the long leg at the bid
        else:
            mid_v -= m
            exit_v -= (m + (m - (b if b is not None else m)))        # buy the short leg back at ~the ask
    # z229: a vertical is worth between 0 and its width (a credit spread: between -width and 0) - outside that the two
    # legs' quotes don't belong together; price both legs by the model, and never close a debit spread below 0
    lo, hi = (-(width or 0), 0.0) if pos.get("optionCredit") else (0.0, width or 0.0)
    if width and chain is not None and not (lo - 0.05 <= mid_v <= hi + 0.05):
        mv, ev, src = spread_value(pos, None, spot, today)
        return mv, ev, ("model (quotes inconsistent)" if src and src != "no mark for a leg" else src)
    if not pos.get("optionCredit"):
        exit_v = max(exit_v, 0.0)
    return round(mid_v, 4), round(exit_v, 4), "+".join(sorted(srcs))


def spread_pnl(pos, value_per_share, fee_sides=1):
    c = pos.get("optionContracts") or 0
    n_legs = len(pos.get("optionLegs") or []) or 1
    return round((value_per_share - (pos.get("optionNet") or 0)) * 100 * c - OPT_FEE * c * n_legs * fee_sides, 2)


def spread_exit(pos, value, dte, hc):
    """Exit reason for a spread at this value (per share), or None."""
    net, c_max_gain, c_max_loss = pos.get("optionNet") or 0, pos.get("maxGainPerShare") or 0, pos.get("maxLossPerShare") or 0
    gain = value - net                                            # per share, signed
    if dte is not None and dte <= 0:
        return "expiry"
    if pos.get("optionCredit"):
        credit = -net
        if gain >= CREDIT_TP * credit:
            return "credit-target (50 % of the credit kept)"
        if -gain >= min(CREDIT_STOP * credit, 0.9 * c_max_loss):
            return "credit-stop (loss reached 2x the credit)"
        if dte is not None and dte <= max(CREDIT_EXIT_DTE, HZ[hc]["exit_dte"]):
            return "time (expiry near)"
    else:
        if c_max_gain and gain >= DEBIT_TP * c_max_gain:
            return "spread-target (60 % of the maximum gain)"
        if net and -gain >= OPT_STOP * net:
            return "spread-stop (half the debit lost)"
        if dte is not None and dte <= HZ[hc]["exit_dte"]:
            return "time (expiry near)"
    return None


# ---------------------------------------------------------------- z234: no execution on a quote that can't be real
# Two rules on top of z229's (a chain quote only when it can be real):
#  * an exit trades on THIS session's quotes. A chain fetched on an earlier day (at the open, before today's chain is in)
#    prices the exit by the model at the live price instead - XOM 11-02 sold its 180 call at $7.25 from Friday night's
#    chain; the model at Monday's $183.74 said ~$4.80 (+$980 that was never there). Same for a target or a time exit.
#  * a stop needs two independent quotes. The first quote that sets it off ARMS it (pos["stopPending"]); it fires on a
#    later pass whose quote is a different one (a newer chain, or the model at the live price) and still sets it off, and
#    is dropped as soon as a quote doesn't. EOG 12-02 (a 145/155 call spread quoted 0.60 with the stock at 155.47, worth
#    ~6) and A 11-09 (a 180 call quoted 5.60 twenty minutes after 9.80, the stock up) each closed on one bad quote.
STOP_EXITS = ("option-stop", "spread-stop", "credit-stop")


def chain_day(chain):
    """z234: the New York trading day a chain was fetched on (its asOf is UTC), or None when undated."""
    a = (chain or {}).get("asOf") if isinstance(chain, dict) else None
    if not a:
        return None
    try:
        dt = datetime.fromisoformat(str(a).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            from datetime import timezone
            dt = dt.replace(tzinfo=timezone.utc)
        from zoneinfo import ZoneInfo
        return dt.astimezone(ZoneInfo("America/New_York")).date().isoformat()
    except (ValueError, TypeError):
        return None


def chain_for_exit(chain, today):
    """z234: the chain an exit may trade on - None (the model at the live price) when it was fetched before `today`."""
    d = chain_day(chain)
    return chain if (d is None or d >= str(today)[:10]) else None


def quote_id(src, chain, now_iso):
    """z234: which quote a mark came from - a chain by its fetch time; the model is a new quote every pass."""
    if str(src or "").startswith("chain") and isinstance(chain, dict):
        return f"chain {str(chain.get('asOf'))[:16]}"
    return f"{str(src or 'model').split(' ')[0]} {str(now_iso)[:16]}"


def stop_gate(pos, exit_reason, qid, now_iso, model_sets_off=None):
    """z234: two independent quotes for a stop. -> (fire, note).
    exit_reason: this pass's exit (None / any reason); qid: quote_id() of the mark that decided it; model_sets_off: on a
    pass that still sees the arming quote, whether the model at the live price sets the stop off too (that confirms it)."""
    if not exit_reason or not str(exit_reason).startswith(STOP_EXITS):
        p = pos.pop("stopPending", None)
        return True, (f" (a stop armed {str(p.get('at'))[:16]} on {p.get('quote')} was not confirmed - dropped)" if p else "")
    p = pos.get("stopPending")
    if not p:
        pos["stopPending"] = {"reason": exit_reason, "quote": qid, "at": now_iso}
        return False, f"{exit_reason} set off by {qid} - armed; it fires when a second, independent quote agrees (z234)"
    if p.get("quote") != qid:
        pos.pop("stopPending", None)
        return True, f" - confirmed (armed {str(p.get('at'))[:16]} on {p.get('quote')})"
    if model_sets_off:
        pos.pop("stopPending", None)
        return True, f" - confirmed by the model at the live price (armed {str(p.get('at'))[:16]})"
    return False, (f"{exit_reason} still only on {qid} - the model at the live price doesn't agree; waits for a newer quote "
                   f"(armed {str(p.get('at'))[:16]}, z234)")


# ---------------------------------------------------------------- the review
def review(pos, today, *, price, ret, days_held, min_hold, decision, reason, score_now=None, cat=None,
           mark=None, mark_src=None, dte=None):
    """One open position, this pass: a line for the log and a record on the trade."""
    hc = horizon_class(pos)
    planned = pos.get("horizonDaysPlanned") or HZ[hc]["days"]
    parts = [f"{pos.get('ticker')} {pos.get('direction')}", f"{hc} (day {days_held} of ~{planned}"
             + (f", min hold {min_hold}" if days_held < min_hold else "") + ")"]
    if pos.get("instrument") == "option" and pos.get("optionLegs"):
        ks = "/".join(f"{l['strike']:g}" for l in pos["optionLegs"])
        parts.append(f"{str(pos.get('optionStructure', '')).replace('_', ' ').upper()} {ks} {str(pos.get('optionExpiry'))[:10]} ×{pos.get('optionContracts')}"
                     + (f" · value {pos.get('optionNet'):+.2f}→{mark:+.2f}/sh" if mark is not None else "") + (f" · {dte} DTE" if dte is not None else ""))
    elif pos.get("instrument") == "option":
        parts.append(f"{pos.get('optionType', '').upper()} {pos.get('optionStrike')} {str(pos.get('optionExpiry'))[:10]} ×{pos.get('optionContracts')}"
                     + (f" · premium ${pos.get('optionPremium'):.2f}→${mark:.2f}" if mark is not None else "") + (f" · {dte} DTE" if dte is not None else ""))
    parts.append(f"{ret * 100:+.1f}%")
    if score_now is not None:
        parts.append(f"score {score_now:+.2f} (entry {pos.get('conviction', 0):+.2f})")
    if cat and cat.get("date"):
        parts.append(f"earnings {cat['date']}" + (f" ({cat['days']}d)" if cat.get("days") is not None else ""))
    if pos.get("instrument") != "option" and (pos.get("stopPrice") or pos.get("targetPrice")):
        parts.append(f"stop {pos.get('stopPrice')} / target {pos.get('targetPrice')}")
    line = " · ".join(str(p) for p in parts) + f" → {decision.upper()}: {reason}"
    rec = {"at": today, "decision": decision, "reason": reason, "price": price, "returnPct": round(ret * 100, 2),
           "daysHeld": days_held, "horizonClass": hc, "scoreNow": score_now, "markSource": mark_src}
    if mark is not None:
        rec["optionMark"] = round(mark, 4)
    if cat:
        rec["catalyst"] = {k: cat.get(k) for k in ("date", "days", "time")}
    pos["lastReview"] = rec
    log = pos.setdefault("reviews", [])
    if log and log[-1].get("at") == today and log[-1].get("decision") == decision:
        log[-1] = rec                                          # one entry per day per decision
    else:
        log.append(rec)
    del log[:-12]
    return line
