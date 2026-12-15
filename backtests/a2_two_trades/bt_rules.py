"""Loss-reduction variants for Plans A and B on real TrendIkaterr index signals.
Usage: python3 fixes.py   (run from folder with data/ and backtest_indices.py and *-real-trendikaterr-signals.csv)
"""
import glob, gzip, json, os, sys, itertools, csv
from collections import defaultdict
from datetime import datetime, timedelta
import backtest_indices as bi
from backtest_indices import ist, hm, charges, lots_for, pick_chain, get_candles, candle_map, colours, LOT, STEP, SLIP

BASE = dict(nodir=False, tp=0.0, lastentry=885, colexit=False, trail=0.0, lockafter=0.0, maxloss_tr=0, stoporder=False, target=0, lockrs=0, lockfrac=0.0, remode="", redip=0.0, be=0, rebounce=0.0, remax=2, maxmove=0, maxswing=0, oppexit=False, trend=False, chop=0, sl=0.0, cap=0, minhold=0, nofirst=0, maxtr=0)


def run_day(index, data, P):
    day = data["day"]
    allidx = sorted(data.get("index") or [], key=lambda c: c["ts"])
    today = [c for c in allidx if ist(c["ts"]).strftime("%Y-%m-%d") == day and 555 <= hm(c["ts"]) <= 929]
    if len(today) < 30:
        return None
    prevs = [c for c in allidx if ist(c["ts"]).strftime("%Y-%m-%d") < day and hm(c["ts"]) <= 930]
    prev_close = prevs[-1]["c"] if prevs else None
    ipt = bi.real_points(index, today)
    open915 = today[0]["o"]
    exp, chain = pick_chain(data.get("chains") or {}, day)
    if not chain:
        return None
    atm = round(open915 / STEP[index]) * STEP[index]
    opts = {}
    for typ in ("CE", "PE"):
        cands = [ct for ct in chain["contracts"] if ct["opt_type"] == typ and get_candles(chain, ct["scrip"])]
        ct = min(cands, key=lambda x: abs(float(x["strike"]) - atm))
        cm = candle_map(get_candles(chain, ct["scrip"]))
        day_cs = [(t, cm[t]) for t in sorted(cm) if ist(t).strftime("%Y-%m-%d") == day]
        sig = colours([p for _, p in day_cs])
        raw = get_candles(chain, ct["scrip"]); lo, hi = {}, {}
        for x in raw:
            if isinstance(x, dict): t0, h0, l0 = x["ts"], x["h"], x["l"]
            else: t0, h0, l0 = x[0], x[2], x[3]
            lo[int(t0)//60*60] = float(l0); hi[int(t0)//60*60] = float(h0)
        opts[typ] = {"lo": lo, "hi": hi, "ct": ct, "px": cm, "sig": {t: sig[i] for i, (t, _) in enumerate(day_cs)}}
    lot = LOT[index]
    trades = []

    def price(typ, ts):
        px = opts[typ]["px"]; t = ts // 60 * 60
        while t not in px and t > ts - 600:
            t -= 60
        return px.get(t)

    def pnl(p, px):
        sell = px * (1 - SLIP); vb, vs = p["buy"] * p["qty"], sell * p["qty"]
        return vs - vb - charges(vb, "B") - charges(vs, "S")

    def close(book, ts, why, px=None):
        p = book["pos"]
        px = px or price(p["typ"], ts) or p["buy"]
        net = pnl(p, px)
        trades.append({"day": day, "plan": book["name"], "opt": p["typ"], "in": ist(p["t"]).strftime("%H:%M"),
                       "out": ist(ts).strftime("%H:%M"), "buy": round(p["buy"], 2), "sell": round(px * (1 - SLIP), 2),
                       "qty": p["qty"], "why": why, "net": round(net), "mv": p.get("mv"), "sw": p.get("sw")})
        book["pos"] = None; book["pnl"] += net; book["n"] += 1
        if net < 0:
            book["losses"] += 1

    def allowed(book, typ, c, col, ts):
        if book["losses"] >= 2 or hm(ts) > P["lastentry"] or book["stopped"]:
            return False
        if P["maxtr"] and book.get("nf", book["n"]) >= P["maxtr"]:
            return False
        if P["nofirst"] and hm(ts) < 555 + P["nofirst"]:
            return False
        if P["chop"] and nsig[0] > P["chop"]:
            return False
        if P["maxmove"] and abs(c["c"] - open915) > P["maxmove"]:
            return False
        if P["maxswing"]:
            win = [x for x in today if ts - 1800 <= x["ts"] <= ts]
            ref = max(x["h"] for x in win) if typ == "PE" else min(x["l"] for x in win)
            if abs(c["c"] - ref) > P["maxswing"]:
                return False
        above, below = c["c"] > open915, c["c"] < open915
        if P["trend"] and prev_close:
            above = above and c["c"] > prev_close
            below = below and c["c"] < prev_close
        if P["nodir"]:
            return True
        return above if typ == "CE" else below

    def open_(book, typ, ts):
        px = price(typ, ts)
        if not px:
            return False
        buy = px * (1 + SLIP); n = lots_for(buy, lot)
        if n <= 0:
            return False
        book["pos"] = {"typ": typ, "buy": buy, "qty": n * lot, "t": ts, "peak": buy}
        cc = [x for x in today if x["ts"] <= ts]
        win = [x for x in cc if ts - 1800 <= x["ts"]]
        book["pos"]["mv"] = round(cc[-1]["c"] - open915) if cc else 0
        book["pos"]["sw"] = round(cc[-1]["c"] - (max(x["h"] for x in win) if typ == "PE" else min(x["l"] for x in win))) if win else 0
        return True

    def can_exit_on_signal(book, ts):
        return not P["minhold"] or (ts - book["pos"]["t"]) >= P["minhold"] * 60

    A = {"name": "A", **({"nf": 0} if P.get("freshcount") else {}), "pos": None, "losses": 0, "pnl": 0, "n": 0, "stopped": False}
    B = {"name": "B", "pos": None, "losses": 0, "pnl": 0, "n": 0, "stopped": False, "count": {"CE": [0, 0], "PE": [0, 0]}}
    nsig = [0]
    for c in today:
        ts, t = c["ts"], hm(c["ts"])
        col, sig = ipt[ts]
        if t >= 15 * 60 + 15:
            for bk in (A, B):
                if bk["pos"]:
                    close(bk, ts, "3:15")
            break
        # risk checks on open positions (stop-loss, daily cap) using this minute's option close
        for bk in (A, B):
            p = bk["pos"]
            if not p:
                continue
            px = price(p["typ"], ts)
            if not px:
                continue
            p["peak"] = max(p["peak"], px)
            sl = P["sl"] if P["sl"] else (0.20 if bk is B else 0)
            if bk is B and P["sl"]:
                sl = min(P["sl"], 0.20)
            if sl and px <= p["buy"] * (1 - sl):
                close(bk, ts, f"stop{int(sl*100)}"); continue
            if P["stoporder"]:
                tm = ts // 60 * 60; q = p["qty"]; cb = charges(p["buy"] * q, "B") + charges(p["buy"] * q, "S")
                lvl = lambda goal: (goal - bk["pnl"] + p["buy"] * q + cb) / (q * (1 - SLIP))
                l0, h0 = opts[p["typ"]]["lo"].get(tm), opts[p["typ"]]["hi"].get(tm)
                if P["cap"] and l0 is not None and l0 <= lvl(-P["cap"]):
                    close(bk, ts, "stop order", px=min(lvl(-P["cap"]), opts[p["typ"]]["px"].get(tm, 1e9) if l0 > lvl(-P["cap"]) else lvl(-P["cap"]))); bk["stopped"] = True; continue
                if P["target"] and h0 is not None and h0 >= lvl(P["target"]):
                    close(bk, ts, "target order", px=lvl(P["target"])); bk["stopped"] = True; continue
            if P["cap"] and bk["pnl"] + pnl(p, px) <= -P["cap"]:
                close(bk, ts, "daily cap"); bk["stopped"] = True; continue
            if P["target"] and bk["pnl"] + pnl(p, px) >= P["target"]:
                close(bk, ts, "daily target"); bk["stopped"] = True; continue
            if bk is A and P["tp"] and px >= p["buy"] * (1 + P["tp"]):
                close(bk, ts, "take profit"); continue
            if bk is A and P["trail"] and p["peak"] >= p["buy"] * (1 + P["lockafter"]) and px <= p["peak"] * (1 - P["trail"]):
                close(bk, ts, "trail"); continue
            if bk is A and P["lockrs"]:
                op = pnl(p, px); p["pkp"] = max(p.get("pkp", -1e9), op)
                if p["pkp"] >= P["lockrs"] and op <= p["pkp"] * P["lockfrac"]:
                    typ0 = p["typ"]; close(bk, ts, "profit lock")
                    if P["remode"] and bk.get("nre", 0) < P["remax"]:
                        bk["re"] = {"typ": typ0, "exit": px, "low": px, "ts": ts}
                    continue
            if bk is A and P["be"]:
                op2 = pnl(p, px); p["pkb"] = max(p.get("pkb", -1e9), op2)
                if p["pkb"] >= P["be"] and op2 <= 0:
                    close(bk, ts, "breakeven"); continue
            if bk is A and P["maxloss_tr"] and pnl(p, px) <= -P["maxloss_tr"]:
                close(bk, ts, "trade stop"); continue
            if bk is B and p.get("hold") and p["peak"] >= p["buy"] * 1.05 and px <= p["buy"] * 1.01:
                close(bk, ts, "back-to-buy")
        for bk in (A, B):
            if (P["cap"] and bk["pnl"] <= -P["cap"]) or (P["target"] and bk["pnl"] >= P["target"]):
                bk["stopped"] = True
        if sig:
            nsig[0] += 1
        # A re-entry after a profit-lock exit (only while the Nifty line still agrees)
        re = A.get("re")
        if re and not A["pos"]:
            typ = re["typ"]; agree = (typ == "CE" and col == "B") or (typ == "PE" and col == "R")
            if not agree or A["stopped"] or A["losses"] >= 2 or hm(ts) > P["lastentry"]:
                A["re"] = None
            elif ts > re["ts"]:
                px = price(typ, ts)
                if px:
                    re["low"] = min(re["low"], px); go = False
                    if P["remode"] == "dip":
                        go = px <= re["exit"] * (1 - P["redip"])
                    elif P["remode"] == "bounce":
                        go = re["low"] <= re["exit"] * (1 - P["redip"]) and px >= re["low"] * (1 + P["rebounce"])
                    elif P["remode"] == "nifty":
                        go = px <= re["exit"] * (1 - P["redip"]) and ((typ == "CE" and c["c"] > c["o"]) or (typ == "PE" and c["c"] < c["o"]))
                    if go and open_(A, typ, ts):
                        A["re"] = None; A["nre"] = A.get("nre", 0) + 1
        elif re and A["pos"]:
            A["re"] = None
        # A
        if sig == "BUY" and col == "B":
            if A["pos"] and A["pos"]["typ"] == "PE" and can_exit_on_signal(A, ts):
                close(A, ts, "BUY signal")
            if not A["pos"] and allowed(A, "CE", c, col, ts):
                if open_(A, "CE", ts) and P.get("freshcount"): A["nf"] = A.get("nf", 0) + 1
        elif sig == "SELL" and col == "R":
            if A["pos"] and A["pos"]["typ"] == "CE" and can_exit_on_signal(A, ts):
                close(A, ts, "SELL signal")
            if not A["pos"] and allowed(A, "PE", c, col, ts):
                if open_(A, "PE", ts) and P.get("freshcount"): A["nf"] = A.get("nf", 0) + 1
        if P["oppexit"] and A["pos"]:
            p = A["pos"]
            if (p["typ"] == "CE" and col == "R") or (p["typ"] == "PE" and col == "B"):
                close(A, ts, "line against")
        if P["colexit"] and A["pos"] and can_exit_on_signal(A, ts):
            p = A["pos"]
            if (p["typ"] == "CE" and col != "B") or (p["typ"] == "PE" and col != "R"):
                close(A, ts, "colour turned")
        # A with min-hold: if a held position's opposite signal was skipped, exit once hold passes and line is against it
        if P["minhold"] and A["pos"]:
            p = A["pos"]
            against = (p["typ"] == "CE" and col == "R") or (p["typ"] == "PE" and col == "B")
            if against and can_exit_on_signal(A, ts) and p.get("skipped"):
                close(A, ts, "late exit")
            elif against and not can_exit_on_signal(A, ts) and sig:
                p["skipped"] = True
        # B
        for typ in ("CE", "PE"):
            s = opts[typ]["sig"].get(ts // 60 * 60)
            if not s or not s[1]:
                continue
            cnt = B["count"][typ]
            if s[1] == "BUY":
                cnt[0] += 1; k = cnt[0]
                if B["pos"] is None and k % 2 == 1:
                    ok = ((typ == "CE" and col == "B") or (typ == "PE" and col == "R")) and allowed(B, typ, c, col, ts)
                    if ok and open_(B, typ, ts):
                        B["pos"]["hold"] = k >= 3
            else:
                cnt[1] += 1
                if cnt[1] == 1 and B["pos"] and B["pos"]["typ"] == typ and not B["pos"].get("hold") and can_exit_on_signal(B, ts):
                    close(B, ts, "1st SELL")
    else:
        for bk in (A, B):
            if bk["pos"]:
                close(bk, today[-1]["ts"], "eod")
    return {"day": day, "A": round(A["pnl"]), "B": round(B["pnl"]), "At": A["n"], "Bt": B["n"]}, trades


def load(index):
    out = []
    for f in sorted(glob.glob(os.path.join(bi.SRC[index], "*.json.gz"))):
        d = os.path.basename(f)[:10]
        if bi.FIRST <= d <= bi.LAST:
            data = json.load(gzip.open(f)); data.setdefault("day", d); out.append(data)
    return out


def stats(days, k):
    tot = sum(r[k] for r in days)
    worst = min(days, key=lambda r: r[k])
    wk = defaultdict(int); mo = defaultdict(int)
    for r in days:
        d0 = datetime.strptime(r["day"], "%Y-%m-%d")
        wk[(d0 - timedelta(days=d0.weekday())).strftime("%d %b")] += r[k]
        mo[r["day"][:7]] += r[k]
    eq = peak = dd = 0
    for r in days:
        eq += r[k]; peak = max(peak, eq); dd = min(dd, eq - peak)
    lossdays = sum(r[k] for r in days if r[k] < 0)
    return dict(total=tot, worst_day=worst[k], worst_day_d=worst["day"], worst_week=min(wk.values()), maxdd=dd,
                lossdays=lossdays, wk=wk, mo=mo, trades=sum(r[k + "t"] for r in days))


VARIANTS = {
    "now": {},
    "trend": dict(trend=True),
    "chop4": dict(chop=4),
    "sl15": dict(sl=0.15),
    "sl10": dict(sl=0.10),
    "cap8k": dict(cap=8000),
    "cap5k": dict(cap=5000),
    "hold30": dict(minhold=30),
    "skip15": dict(nofirst=15),
    "1trade": dict(maxtr=1),
    "trend+chop4": dict(trend=True, chop=4),
    "trend+sl15": dict(trend=True, sl=0.15),
    "trend+cap8k": dict(trend=True, cap=8000),
    "trend+sl15+cap8k": dict(trend=True, sl=0.15, cap=8000),
    "trend+chop4+sl15+cap8k": dict(trend=True, chop=4, sl=0.15, cap=8000),
    "trend+sl15+cap5k": dict(trend=True, sl=0.15, cap=5000),
    "trend+1trade+sl15": dict(trend=True, maxtr=1, sl=0.15),
    "sl15+cap8k": dict(sl=0.15, cap=8000),
}

if __name__ == "__main__":
    bi.load_real("SENSEX", "sensex-real-trendikaterr-signals.csv")
    bi.load_real("NIFTY", "nifty-real-trendikaterr-signals.csv")
    res = {}
    for index in ("SENSEX", "NIFTY"):
        datas = load(index)
        for name, v in VARIANTS.items():
            P = dict(BASE, **v)
            days = []
            for d in datas:
                r = run_day(index, d, P)
                if r:
                    days.append(r[0])
            res[(index, name)] = {k: stats(days, k) for k in ("A", "B")}
            s = res[(index, name)]
            print(f"{index:6} {name:24} " + "  ".join(
                f"{k}: tot {s[k]['total']:+8,.0f} wDay {s[k]['worst_day']:+7,.0f} wWk {s[k]['worst_week']:+8,.0f} DD {s[k]['maxdd']:+8,.0f} lossDays {s[k]['lossdays']:+9,.0f} n{s[k]['trades']}"
                for k in ("A", "B")))
    json.dump({f"{a}|{b}": v for (a, b), v in res.items()}, open("fixes_results.json", "w"), default=dict)
