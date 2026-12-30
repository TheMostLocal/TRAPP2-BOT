# ============================================================
#  >>> DESTINATION: TheMostLocal/TRAPP2-BOT
#  >>> FILE PATH:   pipeline/trader_virgil.py
#  z360 - VIRGIL: whole markets through funds, long with the trend, short only when banks and the Fed are both weak (the
#  Trading Floor, build order #10; rules approved by Collin 2026-12-30, TRAPP2-FIRM ROSTER.md; the numbers are data:
#  config/floor/mandates.json). Never one company.
#    LONG      90 % of his book while the S&P 500 is above its 200-day average, 30 % while it is below. Half of that or more is
#              the S&P 500 fund; the rest up to 4 funds (Nasdaq 100, small caps, 11 sectors, countries) that are above their
#              own 200-day average and ahead of the S&P 500 over 6 months. A fund he holds stays while it qualifies.
#    A 3 % DAY he halves his longs and waits 10 sessions to rebuild them
#    SHORT     only while banks and the Fed are BOTH weak and the S&P 500 is under its average: he sells every long and puts
#              30 % in the inverse fund SH (Yahoo's own quote when no book has it), or, without a quote for that, buys
#              S&P 500 put spreads that cost 3 % at most
#    COVERS    7 % off the low, back above the average, either signal clears, or 3 months. After a cover with the signal still
#              on he stays in cash until it resets.
#  THE SIGNAL is TRAPP2-ANALYTICS data/derived/credit_context.json `together` (z248). It is the only macro reading that can
#  open a short (owner 12-21: no trader shorts on a macro forecast). A reading that is missing or over 5 days old opens nothing, and it doesn't
#  close a short by itself either: the other ways out still work.
#  WHEN: he decides once a session, on the closes up to yesterday, and trades at the first pass after 10:00 ET. That is what the
#  approved test did, a day late instead of at the close; on 1990-2026 it made no difference that matters. The 3 % day is
#  judged at the last pass before the close, or on the close itself the next morning: acting the moment it is touched
#  inside a day sold twice as often and earned less (tests/test_virgil.py, STATUS z360).
#  decide() is the whole rule and reads nothing but its arguments, so the test on past prices runs the same code.
# ============================================================
import risk_book as rb
import trade_book as tb
from datetime import date, datetime, timedelta, timezone

from floor_book import MIN_TRADE, num, read_iso
from trader_vince import day

ID = "VIRGIL"
SIGNAL = "TRAPP2-ANALYTICS/main/data/derived/credit_context.json"
LAST_PASS_MIN = 40                # the last pass before the close: under 40 minutes left (they run every 30)
EXPIRY_DAYS = 7                   # a put spread this close to its expiry is closed (and bought again if the short still stands)


def _days(a, b):
    try:
        return (date.fromisoformat(str(b)[:10]) - date.fromisoformat(str(a)[:10])).days
    except ValueError:
        return 0


# ----------------------------------------------------------------------------------------------------------- the rule ----
def decide(state, closes, weak, long_now, R):
    """The rule, once a session. state: {"mode": long | short | cash, "shortFrom", "fall": {"date", "cap"}, "decided"};
    closes: [(date, close)] of the S&P 500 fund through the last finished session; weak: banks AND the Fed (True / False, None =
    not known); long_now: what share of the book is long now. -> (state, plan)."""
    st = {k: v for k, v in (state or {}).items() if k in ("mode", "shortFrom", "fall", "decided")}
    st.setdefault("mode", "long")
    d1, last = closes[-1]
    n = int(R["trendSessions"])
    avg = sum(c for _, c in closes[-n:]) / n
    above = last > avg
    why = [f"The S&P 500 fund closed at ${last:,.2f} on {day(d1)}, {abs(last / avg - 1) * 100:.1f} % {'above' if above else 'under'} its {n}-day average of ${avg:,.2f}."]
    off = above or weak is False                             # the crash signal is not on (an unknown reading proves nothing)
    # 1 - the short
    if st["mode"] == "short":
        frm = st.get("shortFrom") or d1
        low = min(c for d, c in closes if d >= frm)
        if off:
            st["mode"] = "long"
            why.append("Covers the short: " + ("the S&P 500 is back above its average." if above else "banks and the Fed are no longer both weak."))
        elif last >= low * (1 + R["coverOffLowPct"] / 100):
            st["mode"] = "cash"
            why.append(f"Covers the short: the S&P 500 is {(last / low - 1) * 100:.1f} % off its low of ${low:,.2f}. Cash until the signal resets.")
        elif _days(frm, d1) >= round(R["coverMonths"] * 30.44):
            st["mode"] = "cash"
            why.append(f"Covers the short: {R['coverMonths']:g} months. Cash until the signal resets.")
        else:
            why.append(f"The short stands: banks and the Fed are both weak and the S&P 500 is under its average ({(last / low - 1) * 100:.1f} % off its low).")
    elif st["mode"] == "cash":
        if off:
            st["mode"] = "long"
            why.append("The crash signal has reset: he may be long again.")
        else:
            why.append("In cash: the crash signal is still on after a cover.")
    if st["mode"] == "long" and weak is True and not above:
        st.update(mode="short", shortFrom=d1, fall=None)
        why.append("Banks and the Fed are both weak and the S&P 500 is under its average: he sells every long and shorts the market.")
    if st["mode"] != "short":
        st["shortFrom"] = None
    # 2 - the 3 % day: every fall since the last decision that he hasn't acted on already
    fall = st.get("fall")
    if st["mode"] == "long":
        since = st.get("decided") or ""
        for (_, c0), (d, c) in zip(closes[:-1], closes[1:]):
            if since and d > since and c / c0 - 1 <= -R["fallPct"] / 100 and (fall or {}).get("date") != d:
                fall = {"date": d, "cap": round((min(long_now, fall["cap"]) if fall else long_now) / 2, 4)}
        if fall and sum(1 for d, _ in closes if d > fall["date"]) >= R["fallWaitSessions"]:
            why.append(f"{R['fallWaitSessions']:g} sessions since the {day(fall['date'])} fall: he rebuilds his longs.")
            fall = None
    else:
        fall = None
    st["fall"] = fall
    st["decided"] = d1
    # 3 - how much
    base = (R["longAbovePct"] if above else R["longBelowPct"]) / 100
    target = {"long": base, "cash": 0.0, "short": 0.0}[st["mode"]]
    if fall:
        if fall["cap"] < target:
            why.append(f"The S&P 500 fell {R['fallPct']:g} % or more on {day(fall['date'])}: his longs stay halved, at {fall['cap'] * 100:.0f} % of the book, for {R['fallWaitSessions']:g} sessions.")
        target = min(target, fall["cap"])
    if st["mode"] == "long":
        why.append(f"{target * 100:.0f} % long.")
    return st, {"mode": st["mode"], "long": round(target, 4), "short": R["shortPct"] / 100 if st["mode"] == "short" else 0.0,
                "above": above, "close": last, "average": round(avg, 4), "through": d1, "why": why}


def rank_funds(closes_of, spy, names, R):
    """The funds that qualify today, best first: [(ticker, lead over the S&P 500 in points)] and what each reads.
    closes_of(ticker) -> [(date, close)] through the last session, or None."""
    n, k = int(R["trendSessions"]), int(R["leadSessions"])
    base = spy[-1][1] / spy[-1 - k][1] - 1
    out, read = [], {}
    for t in names:
        h = closes_of(t)
        if not h or len(h) < max(n, k + 1) or h[-1][0] != spy[-1][0]:
            read[t] = {"why": "no daily history to the last session"}
            continue
        avg = sum(c for _, c in h[-n:]) / n
        back = next((c for d, c in reversed(h[:-1]) if d <= spy[-1 - k][0]), None)
        lead = h[-1][1] / back - 1 - base if back else None
        ok = lead is not None and h[-1][1] > avg and lead > 0
        read[t] = {"aboveAverage": h[-1][1] > avg, "leadPts": None if lead is None else round(lead * 100, 2), "qualifies": ok}
        if ok:
            out.append((t, lead))
    return sorted(out, key=lambda x: (-x[1], x[0])), read


def pick_funds(ranked, held, share, R):
    """Up to maxFunds, those he holds first while they still qualify, one fund a country, country funds inside their cap."""
    ctry, out, used, money = R["countryFunds"], [], set(), 0.0
    order = [t for t, _ in ranked if t in held] + [t for t, _ in ranked if t not in held]
    for t in order:
        if len(out) >= R["maxFunds"]:
            break
        c = ctry.get(t)
        if c and (c in used or money + share > R["maxCountryPct"] / 100 + 1e-9):
            continue
        if c:
            used.add(c)
            money += share
        out.append(t)
    return out


def weights(target, funds, R):
    """{ticker: share of the book}: half or more in the S&P 500 fund, an equal slice in each other fund, an empty slice's
    money back in the S&P 500 fund."""
    if target <= 0:
        return {}
    slice_ = target * (1 - R["coreSharePct"] / 100) / R["maxFunds"]
    w = {t: slice_ for t in funds}
    w[R["coreFund"]] = target - slice_ * len(funds)
    return w


# ------------------------------------------------------------------------------------------------------------ reading ----
def banks_and_fed(m, R):
    """{"weak": True / False / None, "banks", "fed", "asOf", "why"} - None: missing, half-known or too old."""
    d = m.fetch_json(f"{m.raw}/{SIGNAL}", timeout=30)
    tg = (d or {}).get("together") if isinstance(d, dict) else None
    if not isinstance(tg, dict):
        return {"weak": None, "why": "the banks-and-Fed reading can't be read"}
    out = {"weak": tg.get("both"), "banks": tg.get("banksWeak"), "fed": tg.get("fedWeak"), "asOf": d.get("generatedAt")}
    at = read_iso(d.get("generatedAt"))
    if at is None or (m.now - at).total_seconds() > R["signalMaxAgeDays"] * 86400:
        return dict(out, weak=None, why=f"the banks-and-Fed reading is from {str(d.get('generatedAt'))[:10] or 'an unknown day'}, too old to act on")
    if out["weak"] is None:
        return dict(out, why="half of the banks-and-Fed reading is missing")
    w = lambda x: "weak" if x else "not weak"
    return dict(out, why=f"banks {w(out['banks'])}, the Fed {w(out['fed'])} (read {day(at.date().isoformat())})")


def finished(m, ticker):
    """[(date, close)] through the last finished session, or None. A history one session behind is completed with the quote's
    own previous close; one further behind is not used."""
    u = m.universe.get(ticker) or {}
    h = [(d, c) for d, c in (m.history(ticker, u.get("repo")) or []) if d < m.date] if u.get("repo") else []
    if not h:
        return None
    late = m.sessions(h[-1][0], m.date)                      # 1 = the last bar is the session before today
    if late <= 1:
        return h
    if late == 2 and num(u.get("closeYest")):
        return h + [(m.prev_session(), num(u["closeYest"]))]
    return None


def put_spread(chain, today, R):
    """The S&P 500 put spread of the rules: bought, defined risk, running past the three months he may hold it."""
    if not isinstance(chain, dict):
        return None, "no S&P 500 option chain"
    t0 = date.fromisoformat(today)
    keep = [e for e in chain.get("expiries") or [] if R["spreadMinDays"] <= _days(t0.isoformat(), e.get("expiry")) <= R["spreadMaxDays"]]
    if not keep:
        return None, f"no S&P 500 expiry {R['spreadMinDays']:g} to {R['spreadMaxDays']:g} days out"
    why = None
    for hc in ("medium", "long"):                            # trade_book's two windows: 45-180 and 180-840 days
        sp, no = tb.pick_spread(dict(chain, expiries=keep), "bear_put_debit", hc, today)
        if sp:
            return sp, "ok"
        why = why or no
    return None, why


# ----------------------------------------------------------------------------------------------------------- the pass ----
def long_share(book, R):
    """What share of the book is long now (the inverse fund and put spreads are not)."""
    v = book.value
    return sum(book.worth(t) for t in book.open() if t.get("instrument") == "shares" and t["ticker"] != R["inverseFund"]) / v if v > 0 else 0.0


def shorts(book, R):
    return [t for t in book.open() if t.get("instrument") == "option" or t["ticker"] == R["inverseFund"]]


def sleeve_of(t, R):
    return ("S&P 500 fund" if t == R["coreFund"] else "country fund" if t in R["countryFunds"] else "sector fund" if t in R["sectorFunds"] else "market fund")


def case_for(t, plan, sig, R, lead=None, short=False):
    see = list(plan["why"]) + [f"The signal: {sig['why']}."]
    if short:
        wrong = [f"the S&P 500 closes {R['coverOffLowPct']:g} % off its low", "it closes back above its 200-day average", "banks or the Fed are no longer weak",
                 f"{R['coverMonths']:g} months"]
    elif t == R["coreFund"]:
        wrong = [f"the S&P 500 closes under its {R['trendSessions']:g}-day average: down to {R['longBelowPct']:g} % long" if plan["above"]
                 else "banks and the Fed turn weak together while it is under its average: he sells every long and shorts", f"it falls {R['fallPct']:g} % in a day: he halves"]
    else:
        see.insert(0, f"It is above its own {R['trendSessions']:g}-day average and {lead * 100:.1f} points ahead of the S&P 500 over 6 months." if lead is not None
                   else "It is above its own average and ahead of the S&P 500 over 6 months.")
        wrong = [f"it closes under its own {R['trendSessions']:g}-day average", "it falls behind the S&P 500 over 6 months", f"the S&P 500 falls {R['fallPct']:g} % in a day: he halves"]
    return {"see": see, "wrongIf": wrong}


def _open_fields(t, plan, sig, R, lead=None, short=False):
    c = case_for(t, plan, sig, R, lead, short)
    return {"case": c, "rationale": [" ".join(c["see"]), "What would prove it wrong: " + "; ".join(c["wrongIf"]) + "."],
            "setup": "crash short" if short else sleeve_of(t, R), "style": "VIRGIL " + ("crash short" if short else sleeve_of(t, R)),
            "horizonReason": f"days to {R['coverMonths']:g} months" if short else "as long as the trend holds", "minHoldDays": 0,
            "facts": [{"what": "S&P 500 fund, last close", "value": f"${plan['close']:,.2f}", "kind": "fact", "asOf": plan["through"]},
                      {"what": f"its {R['trendSessions']:g}-day average", "value": f"${plan['average']:,.2f}", "kind": "fact", "asOf": plan["through"]},
                      {"what": "banks and the Fed", "value": sig["why"], "kind": "model estimate", "asOf": sig.get("asOf")}]}


def set_longs(book, m, want, plan, sig, leads, R, exact, reason):
    """Bring the funds to their sizes: sales first. exact: his total changed (the trend, a 3 % day), so every fund is set;
    otherwise only a fund that is driftPoints off. -> True when nothing is left to do."""
    drift, done = R["driftPoints"] / 100, True
    by = {}
    for t in book.open():
        if t.get("instrument") == "shares" and t["ticker"] != R["inverseFund"]:
            by.setdefault(t["ticker"], []).append(t)
    for tk in sorted(by, key=lambda x: (x in want, x)):
        lots, u = by[tk], m.quote(tk)
        over = sum(book.worth(t) for t in lots) / book.value - want.get(tk, 0.0)
        if over <= 0 or (tk in want and (over * book.value < MIN_TRADE or (not exact and over <= drift))):
            continue
        if not u:
            done = False
            book.say("note", "no quote under 30 minutes old: sold at the next pass that has one", tk)
            continue
        why = reason if tk in want else (reason if exact and not want else "no longer above its average and ahead of the S&P 500")
        need, got = over * book.value / u["price"], 0.0
        for t in sorted(lots, key=lambda t: str(t.get("entryAt"))):
            if tk not in want:
                got += book.sell(t, "fund-out" if want else "to-cash", why) or 0
            elif need * u["price"] >= 1:
                sh = min(num(t["shares"]) or 0, need)
                got += book.trim(t, sh, why) or 0
                need -= sh
        book.say("close" if tk not in want else "trim", f"{'sold' if tk not in want else 'cut to ' + format(want[tk] * 100, '.1f') + ' % of the book'} at ${u['price']:,.2f} (${got:+,.2f}): {why}", tk)
    stop = book.halted()
    for tk in sorted(want, key=lambda x: (x != R["coreFund"], -want[x], x)):
        have = sum(book.worth(t) for t in book.open() if t["ticker"] == tk and t.get("instrument") == "shares") / book.value
        short_by = want[tk] - have
        if short_by * book.value < MIN_TRADE or (have > 0 and not exact and short_by <= drift):
            continue
        if stop:
            book.say("limit", f"{stop}: {short_by * 100:.1f} % of {tk} not bought")
            done = False
            continue
        u = m.quote(tk)
        if not u:
            done = False
            book.say("note", "no quote under 30 minutes old: bought at the next pass that has one", tk)
            continue
        dv = num(u.get("dv20USD")) or (num(u.get("volumeAvg")) or 0) * u["price"]
        t = book.buy(tk, u, min(short_by * book.value, R["maxPctOfDayVolume"] / 100 * dv if dv else 0),
                     "trend up" if tk == R["coreFund"] and plan["above"] else "under its average: small" if tk == R["coreFund"] else "ahead of the S&P 500",
                     **_open_fields(tk, plan, sig, R, leads.get(tk)))
        if t:
            book.say("take", f"bought ${t['notional']:,.0f} at ${t['entryPrice']:,.2f}, to {want[tk] * 100:.1f} % of the book. " + t["case"]["see"][0], tk)
    return done


def open_short(book, m, plan, sig, R):
    """The crash short: the inverse fund when it has a fresh quote, else S&P 500 put spreads. -> True when it is on."""
    stop = book.halted()
    if stop:
        book.say("limit", f"{stop}: the short waits")
        return False
    inv, spy = R["inverseFund"], R["coreFund"]
    u = m.quote(inv)
    if not u:                                                # only the laptop's book has it: Yahoo's own quote when that is off
        try:
            u = m.direct(inv)
        except Exception as e:                               # noqa: BLE001 - then the put spreads
            m.log(f"  {inv}: no direct quote ({type(e).__name__})")
    if u and not rb.dead_quote(u):
        dv = num(u.get("dv20USD")) or (num(u.get("volumeAvg")) or 0) * u["price"]
        t = book.buy(inv, u, min(R["shortPct"] / 100 * book.value, R["maxPctOfDayVolume"] / 100 * dv if dv else 0), "banks and the Fed both weak", **_open_fields(inv, plan, sig, R, short=True))
        if t:
            book.say("take", f"bought ${t['notional']:,.0f} of the inverse S&P 500 fund at ${t['entryPrice']:,.2f}. " + " ".join(plan["why"][-2:]), inv)
            return True
    us = m.quote(spy)
    sp, why = put_spread(m.chain(spy), m.date, R) if us else (None, "no fresh quote for the S&P 500 fund")
    if sp:
        n = int(R["spreadMaxCostPct"] / 100 * book.value // (sp["maxLoss"] * 100))
        t = book.buy_spread(spy, us, sp, n, "banks and the Fed both weak", **_open_fields(spy, plan, sig, R, short=True)) if n >= 1 else None
        if t:
            k = "/".join(f"{x['strike']:g}" for x in sorted(sp["legs"], key=lambda x: -x["strike"]))
            book.say("take", f"bought {n} S&P 500 put spread{'s' if n > 1 else ''} {k}, {sp['expiry']}, for ${t['notional']:,.0f} - the most it can lose. " + " ".join(plan["why"][-2:]), spy)
            return True
        why = f"one spread costs ${sp['maxLoss'] * 100:,.0f}, over {R['spreadMaxCostPct']:g} % of the book"
    book.say("note", f"the short is not on yet: {inv} has no fresh quote and {why}. He stays in cash and tries at the next pass")
    return False


def carry_out(book, m, plan, sig, R, on):
    """Make the book match the plan. -> True when it does (else the next pass goes on)."""
    if plan["mode"] != "short":
        for t in shorts(book, R):
            why = next((w for w in plan["why"] if w.startswith("Covers")), "The short is over.")
            r = book.sell(t, "cover", why)
            if r is None:
                book.say("note", "the short has no price to cover at yet", t["ticker"])
                return False
            book.say("close", f"covered at ${t['exitPrice']:,.2f} (${r:+,.2f}). {why}", t["ticker"])
    leads = {t: v["leadPts"] / 100 for t, v in (plan.get("funds") or {}).items() if v.get("leadPts") is not None}
    st = book.state
    exact = abs(plan["long"] - (st.get("longTarget") if st.get("longTarget") is not None else -1)) > 0.004
    if not on:
        plan = dict(plan, weights={k: min(v, sum(book.worth(t) for t in book.open() if t["ticker"] == k) / book.value) for k, v in plan["weights"].items()})
    done = set_longs(book, m, plan["weights"], plan, sig, leads, R, exact, plan["reason"])
    if done:
        st["longTarget"] = plan["long"]
    book.checkpoint()                                        # what he sold is kept; todo stays on until the plan is done
    if plan["mode"] == "short" and done and not shorts(book, R) and on:
        done = open_short(book, m, plan, sig, R)
    return done


def make_plan(book, m, R):
    """Today's decision -> (plan, signal) or (None, why)."""
    spy = finished(m, R["coreFund"])
    if not spy or len(spy) < R["trendSessions"] + 1:
        return None, "the S&P 500 fund's daily closes don't reach the last session"
    sig = banks_and_fed(m, R)
    before = book.state.get("mode") or "long"
    st, plan = decide(book.state, spy, sig["weak"], long_share(book, R), R)
    names = R["marketFunds"] + R["sectorFunds"] + list(R["countryFunds"])
    ranked, read = rank_funds(lambda t: finished(m, t) if t in m.universe else None, spy, names, R)
    held = {t["ticker"] for t in book.open()}
    slice_ = plan["long"] * (1 - R["coreSharePct"] / 100) / R["maxFunds"]
    funds = pick_funds([(t, v) for t, v in ranked if m.quote(t) or t in held], held, slice_, R) if plan["long"] > 0 else []
    was = book.state.get("above")
    plan.update(weights=weights(plan["long"], funds, R), funds=read,
                reason=("the crash signal is on" if plan["mode"] == "short" else "in cash until the signal resets" if plan["mode"] == "cash"
                        else "a day the S&P 500 fell 3 % or more" if st.get("fall") and st["fall"]["cap"] <= plan["long"]
                        else f"the S&P 500 closed {'above' if plan['above'] else 'under'} its average" if was is not None and was != plan["above"] else "back to its size"))
    book.state.update(st, above=plan["above"])
    if before != plan["mode"]:
        book.state["modeSince"] = m.date
    return plan, sig


def fell_today(book, m, R):
    """The 3 % rule at the last pass before the close. -> True when he halved."""
    st, u, plan = book.state, m.quote(R["coreFund"]), book.doc.get("plan") or {}
    left = (m.sess or {}).get("minutesToClose")
    before = num(plan.get("close")) if plan.get("date") == m.date else num((u or {}).get("closeYest"))
    if (st.get("mode") or "long") != "long" or not u or not before or left is None or left > LAST_PASS_MIN or (st.get("fall") or {}).get("date") == m.date:
        return False
    chg = u["price"] / before - 1
    now = long_share(book, R)
    if chg > -R["fallPct"] / 100 or now <= 0:
        return False
    cap = round(now / 2, 4)
    st["fall"] = {"date": m.date, "cap": cap}
    why = f"the S&P 500 is down {chg * 100:.1f} % today: he halves his longs, to {cap * 100:.0f} % of the book, and waits {R['fallWaitSessions']:g} sessions"
    half = {}
    for t in book.open():
        if t.get("instrument") == "shares" and t["ticker"] != R["inverseFund"]:
            half[t["ticker"]] = half.get(t["ticker"], 0) + book.worth(t) / book.value / 2
    set_longs(book, m, half, plan, {}, {}, R, True, why)     # sales only: every size is half of what he holds
    if plan:
        plan.update(long=cap, weights=half)
    st.update(longTarget=cap, todo=False)
    book.say("limit", why)
    return True


def run(book, m, R, on=True, kind="session"):
    """One pass. Off with positions open: he buys nothing and his ways out keep running."""
    book.settle()
    book.mark(closing=kind == "close")
    if kind == "close":
        return book.finish()
    st = book.state
    for t in shorts(book, R):                                # a spread about to expire is closed; the short is bought again if it stands
        if t.get("instrument") == "option" and _days(m.date, t.get("optionExpiry")) <= EXPIRY_DAYS:
            r = book.sell(t, "expiry", "the put spread is about to expire")
            if r is not None:
                book.say("close", f"sold the put spread a week before its expiry (${r:+,.2f})", t["ticker"])
                st["todo"] = True
    if m.entries_open:
        if (book.doc.get("plan") or {}).get("date") != m.date:
            plan, sig = make_plan(book, m, R)
            if plan is None:
                book.say("note", f"no decision this pass: {sig}")
                return book.finish()
            book.doc["plan"] = dict(plan, date=m.date, at=m.now_iso, signal=sig)
            st["todo"] = True
            book.say("scan", " ".join(plan["why"]) + f" The signal: {sig['why']}. "
                     + ("Funds: " + ", ".join(f"{k} {v * 100:.1f} %" for k, v in sorted(plan["weights"].items(), key=lambda kv: -kv[1])) + "." if plan["weights"] else "No longs."))
        if st.get("todo"):
            plan = book.doc["plan"]
            st["todo"] = not carry_out(book, m, plan, plan["signal"], R, on)
    fell_today(book, m, R)
    return book.finish()
