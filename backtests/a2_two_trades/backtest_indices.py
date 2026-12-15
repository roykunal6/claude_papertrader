"""Backtest Plans A and B on Nifty, Bank Nifty and Sensex, Sep-Nov 2026 (paper, look-alike indicator).

Run from the repo root on the Mac:  .venv/bin/python data/other_indices/backtest_indices.py
With the REAL TrendIkaterr signals read off the INDstocks chart (index chart only):
   .venv/bin/python data/other_indices/backtest_indices.py SENSEX data/other_indices/sensex-real-trendikaterr-signals.csv
Reads   data/cache/*.json.gz                 (Nifty)
        data/other_indices/BANKNIFTY/*.json.gz
        data/other_indices/SENSEX/*.json.gz
Writes  data/other_indices/results/<INDEX>-days.csv, <INDEX>-trades.csv and prints a monthly summary.

TrendIkaterr itself is a closed INDstocks indicator. Its history can only be read off the chart in Chrome,
so this uses the repo's earlier look-alike (11-EMA of 1-min closes; BLUE when close > line and line rising,
RED when close < line and line falling, else keep colour; BUY = flip to blue, SELL = flip to red).
Option prices are REAL 1-min candles from the INDstocks expired-contracts API.

Rules (agreed 27 Nov), Rs 50k per plan, max lots that fit, one position at a time per plan:
  Both: entries 9:15-14:45, square-off 15:15. Call only if index > its 9:15 open, Put only if below.
        No new trades after 2 losing trades in a day.
  A: index chart. BUY (+blue) -> exit Put, buy Call. SELL (+red) -> exit Call, buy Put. No stops.
  B: option charts (CE and PE of the day's ATM strike, fixed at 9:15 like the chart). Per chart:
     1st BUY -> buy, 1st SELL -> sell. Then buy only on BUY #3, #5, ... and hold to 3:15; exit early only if
     the option was 5%+ up and a candle closes back within 1% of the buy price; 20% hard stop.
     Call only when the index line is blue, Put only when red.
Fills: at the close of the signal minute, 0.3% slippage, charges as in sim_abc.js.
Expiry: nearest expiry on/after the day; on expiry day use the next one.
"""
import csv
import glob
import gzip
import json
import math
import os
from collections import defaultdict
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
CAP, SLIP, STOP = 50000, 0.003, 0.20
LOT = {"NIFTY": 65, "BANKNIFTY": 30, "SENSEX": 20}
STEP = {"NIFTY": 50, "BANKNIFTY": 100, "SENSEX": 100}
SRC = {"NIFTY": "data/cache", "BANKNIFTY": "data/other_indices/BANKNIFTY", "SENSEX": "data/other_indices/SENSEX"}
FIRST, LAST = "2026-08-01", "2026-11-27"
OUT = "data/other_indices/results"


def charges(v, side):
    b, ex, sebi = 10, v * 0.0003503, v * 0.000001
    return b + ex + sebi + (v * 0.001 if side == "S" else v * 0.00003) + (b + ex + sebi) * 0.18


def ist(ts):
    return datetime.fromtimestamp(ts, IST)


def hm(ts):
    d = ist(ts)
    return d.hour * 60 + d.minute


def colours(closes, n=11):
    """Look-alike TrendIkaterr: returns list of (colour, signal)."""
    k, line, out, col = 2 / (n + 1), None, [], None
    prev_line = None
    for i, c in enumerate(closes):
        line = c if line is None else line + k * (c - line)
        prev_col = col
        if i >= n and prev_line is not None:
            if c > line and line > prev_line:
                col = "B"
            elif c < line and line < prev_line:
                col = "R"
        sig = None
        if prev_col is not None and col != prev_col:
            sig = "BUY" if col == "B" else "SELL"
        out.append((col, sig))
        prev_line = line
    return out


def lots_for(price, lot):
    n = math.floor(CAP / (price * lot))
    while n > 0 and price * n * lot + charges(price * n * lot, "B") > CAP:
        n -= 1
    return n


def pick_chain(chains, day):
    exps = sorted(e for e in chains if e >= day)
    if not exps:
        return None, None
    e = exps[0]
    if e == day and len(exps) > 1:
        e = exps[1]
    return e, chains[e]


def candle_map(cs):
    m = {}
    for c in cs or []:
        ts = c.get("ts") if isinstance(c, dict) else c[0]
        cl = c.get("c") if isinstance(c, dict) else c[4]
        m[int(ts) // 60 * 60] = float(cl)
    return m


def get_candles(chain, scrip):
    cand = chain.get("candles") or {}
    if scrip in cand:
        return cand[scrip]
    for ct in chain.get("contracts", []):  # some caches nest candles in the contract
        if ct.get("scrip") == scrip and "candles" in ct:
            return ct["candles"]
    return []


REAL = {}  # index -> sorted list of (ts, colour 'B'/'R'/'G', signal) read off the INDstocks chart


def load_real(index, path):
    ev = []
    with open(path) as fh:
        for row in csv.DictReader(fh):
            ev.append((int(row["ts"]), {"blue": "B", "red": "R", "grey": "G"}[row["colour"]], row["signal"] or None))
    REAL[index] = ev


def real_points(index, bars):
    import bisect
    ev = REAL[index]
    ts_list = [e[0] for e in ev]
    out = {}
    for c in bars:
        t = c["ts"] // 60 * 60
        i = bisect.bisect_right(ts_list, t) - 1
        col = ev[i][1] if i >= 0 else "R"
        sig = ev[i][2] if i >= 0 and ev[i][0] == t else None
        out[c["ts"]] = (col, sig)
    return out


def run_day(index, data):
    day = data["day"]
    allidx = sorted(data.get("index") or [], key=lambda c: c["ts"])
    today = [c for c in allidx if ist(c["ts"]).strftime("%Y-%m-%d") == day and 555 <= hm(c["ts"]) <= 929]
    if len(today) < 30:
        return None
    if index in REAL:
        ipt = real_points(index, today)
    else:
        pts = colours([c["c"] for c in allidx])
        ipt = {c["ts"]: pts[i] for i, c in enumerate(allidx)}
    open915 = today[0]["o"]
    exp, chain = pick_chain(data.get("chains") or {}, day)
    if not chain:
        return None
    step = STEP[index]
    atm = round(open915 / step) * step
    opts = {}
    for typ in ("CE", "PE"):
        cands = [ct for ct in chain["contracts"] if ct["opt_type"] == typ and get_candles(chain, ct["scrip"])]
        if not cands:
            return None
        ct = min(cands, key=lambda x: abs(float(x["strike"]) - atm))
        cs = sorted(get_candles(chain, ct["scrip"]), key=lambda c: c["ts"] if isinstance(c, dict) else c[0])
        cm = candle_map(cs)
        day_cs = [(t, cm[t]) for t in sorted(cm) if ist(t).strftime("%Y-%m-%d") == day]
        sig = colours([p for _, p in day_cs])
        opts[typ] = {"ct": ct, "px": cm, "sig": {t: sig[i] for i, (t, _) in enumerate(day_cs)}}
    lot = LOT[index]
    trades = []

    def price(typ, ts):
        px = opts[typ]["px"]
        t = ts // 60 * 60
        while t not in px and t > ts - 600:
            t -= 60
        return px.get(t)

    def close(book, ts, why):
        p = book["pos"]
        px = price(p["typ"], ts)
        if px is None:
            px = p["buy"]
        sell = px * (1 - SLIP)
        v_b, v_s = p["buy"] * p["qty"], sell * p["qty"]
        net = v_s - v_b - charges(v_b, "B") - charges(v_s, "S")
        trades.append({"day": day, "plan": book["name"], "opt": p["typ"], "strike": p["strike"], "expiry": exp,
                       "qty": p["qty"], "in": ist(p["t"]).strftime("%H:%M"), "buy": round(p["buy"], 2),
                       "out": ist(ts).strftime("%H:%M"), "sell": round(sell, 2), "why": why, "net": round(net)})
        book["pos"] = None
        if net < 0:
            book["losses"] += 1

    def open_(book, typ, ts):
        if book["losses"] >= 2 or hm(ts) > 14 * 60 + 45:
            return False
        px = price(typ, ts)
        if not px:
            return False
        buy = px * (1 + SLIP)
        n = lots_for(buy, lot)
        if n <= 0:
            return False
        book["pos"] = {"typ": typ, "buy": buy, "qty": n * lot, "t": ts, "peak": buy,
                       "strike": opts[typ]["ct"]["strike"]}
        return True

    A = {"name": "A", "pos": None, "losses": 0}
    B = {"name": "B", "pos": None, "losses": 0, "count": {"CE": [0, 0], "PE": [0, 0]}}  # [buys, sells]
    for c in today:
        ts, t = c["ts"], hm(c["ts"])
        col, sig = ipt[ts]
        above, below = c["c"] > open915, c["c"] < open915
        if t >= 15 * 60 + 15:
            for bk in (A, B):
                if bk["pos"]:
                    close(bk, ts, "3:15")
            break
        # ---- A: index chart signals
        if sig == "BUY" and col == "B":
            if A["pos"] and A["pos"]["typ"] == "PE":
                close(A, ts, "BUY signal")
            if not A["pos"] and above:
                open_(A, "CE", ts)
        elif sig == "SELL" and col == "R":
            if A["pos"] and A["pos"]["typ"] == "CE":
                close(A, ts, "SELL signal")
            if not A["pos"] and below:
                open_(A, "PE", ts)
        # ---- B: option chart signals
        if B["pos"]:
            p = B["pos"]
            px = price(p["typ"], ts)
            if px:
                p["peak"] = max(p["peak"], px)
                if px <= p["buy"] * (1 - STOP):
                    close(B, ts, "stop20")
                elif p.get("hold") and p["peak"] >= p["buy"] * 1.05 and px <= p["buy"] * 1.01:
                    close(B, ts, "back-to-buy")
        for typ in ("CE", "PE"):
            s = opts[typ]["sig"].get(ts // 60 * 60)
            if not s or not s[1]:
                continue
            cnt = B["count"][typ]
            if s[1] == "BUY":
                cnt[0] += 1
                k = cnt[0]
                if B["pos"] is None and (k == 1 or k % 2 == 1):
                    ok = (typ == "CE" and col == "B" and above) or (typ == "PE" and col == "R" and below)
                    if ok and open_(B, typ, ts):
                        B["pos"]["hold"] = k >= 3
            else:
                cnt[1] += 1
                if cnt[1] == 1 and B["pos"] and B["pos"]["typ"] == typ and not B["pos"].get("hold"):
                    close(B, ts, "1st SELL")
    else:
        for bk in (A, B):
            if bk["pos"]:
                close(bk, today[-1]["ts"], "eod")
    res = {"day": day, "expiry": exp, "atm": atm, "index_open": open915, "index_close": today[-1]["c"]}
    for nm in ("A", "B"):
        tt = [x for x in trades if x["plan"] == nm]
        res[nm + "_net"] = sum(x["net"] for x in tt)
        res[nm + "_trades"] = len(tt)
    return res, trades


def main():
    import sys
    os.makedirs(OUT, exist_ok=True)
    indices = ("NIFTY", "BANKNIFTY", "SENSEX")
    tag = ""
    if len(sys.argv) > 2:  # e.g.  SENSEX path/to/sensex-real-trendikaterr-signals.csv
        load_real(sys.argv[1], sys.argv[2])
        indices, tag = (sys.argv[1],), "-real"
    for index in indices:
        days, trades, skipped = [], [], []
        for f in sorted(glob.glob(os.path.join(SRC[index], "*.json.gz"))):
            d = os.path.basename(f)[:10]
            if not (FIRST <= d <= LAST):
                continue
            data = json.load(gzip.open(f))
            data.setdefault("day", d)
            try:
                r = run_day(index, data)
            except Exception as e:  # keep going, report
                skipped.append(f"{d}: {e!r}")
                continue
            if r is None:
                skipped.append(f"{d}: no data")
                continue
            days.append(r[0])
            trades += r[1]
        if not days:
            print(index, "no days")
            continue
        with open(f"{OUT}/{index}{tag}-days.csv", "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(days[0].keys()))
            w.writeheader(); w.writerows(days)
        if trades:
            with open(f"{OUT}/{index}{tag}-trades.csv", "w", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=list(trades[0].keys()))
                w.writeheader(); w.writerows(trades)
        m = defaultdict(lambda: {"A": 0, "B": 0})
        for r in days:
            m[r["day"][:7]]["A"] += r["A_net"]
            m[r["day"][:7]]["B"] += r["B_net"]
        print(f"\n== {index}{tag} ({len(days)} days; skipped: {skipped}) ==")
        wk = defaultdict(lambda: {"A": 0, "B": 0, "At": 0, "Bt": 0})
        for r in days:
            d0 = datetime.strptime(r["day"], "%Y-%m-%d")
            mon = (d0 - timedelta(days=d0.weekday())).strftime("%Y-%m-%d")
            wk[mon]["A"] += r["A_net"]; wk[mon]["B"] += r["B_net"]
            wk[mon]["At"] += r["A_trades"]; wk[mon]["Bt"] += r["B_trades"]
        print("  weekly (week starting Monday):")
        for w_ in sorted(wk):
            print(f"    {w_}: A {wk[w_]['A']:+,.0f} ({wk[w_]['At']} trades)   B {wk[w_]['B']:+,.0f} ({wk[w_]['Bt']} trades)")
        print("  monthly:")
        for mo in sorted(m):
            print(f"  {mo}: A {m[mo]['A']:+,.0f}   B {m[mo]['B']:+,.0f}")
        for nm in ("A", "B"):
            tot = sum(r[nm + "_net"] for r in days)
            n = sum(r[nm + "_trades"] for r in days)
            wins = sum(1 for x in trades if x["plan"] == nm and x["net"] > 0)
            worst = min(days, key=lambda r: r[nm + "_net"])
            best = max(days, key=lambda r: r[nm + "_net"])
            print(f"  {nm} total {tot:+,.0f}  trades {n}  wins {wins}  worst {worst[nm+'_net']:+,.0f} on {worst['day']}"
                  f"  best {best[nm+'_net']:+,.0f} on {best['day']}")
    print("\nCSV files in", OUT)


if __name__ == "__main__":
    main()
