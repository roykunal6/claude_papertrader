"""Opening-move test (2 Dec 2026 idea). READ-ONLY backtest, no orders.
REAL Nifty TrendIkaterr signals (read off the INDstocks chart) + REAL expired option 1-min candles (data/cache).
Nothing simulated: the only new thing is WHEN an existing real signal/colour is allowed to trade.

Idea 1  "confirmed carry": the last real signal came at/after 15:15 the previous trading day (too late to trade).
        Next day it counts only if, after 9:20, a Nifty 1-min close breaks the 9:15-9:20 range (ORB 5) the same way
        (below ORB low for SELL, above ORB high for BUY) by 10:15, with no newer signal and the real line still
        the same colour (red for SELL, blue for BUY). Entry at that minute. Applied to A, A2, C.
Idea 3  "early entry": at 9:20, if Nifty has moved >= X% from its 9:15 open and the real line is already that colour
        (red if down, blue if up), A2 and C may enter at 9:20 instead of waiting for 9:45. X = 0.2/0.3/0.4%.
All other rules unchanged (A: 8k cap, 30-min hold; A2: + 1 trade/day, 9:45-13:30; C: 1 trade/day, +5k/-2.5k).
Run on the Mac from this folder with data/cache reachable:  ln -s ../../data data ; ../../.venv/bin/python open_move_test.py
"""
import bisect
from collections import defaultdict
from datetime import datetime, timedelta
import backtest_indices as bi, bt_rules as bf
from backtest_indices import ist, hm

bi.load_real("NIFTY", "nifty-real-trendikaterr-signals-aug-nov.csv")
BASE_EV = sorted(bi.REAL["NIFTY"])
TS = [e[0] for e in BASE_EV]
datas = sorted(bf.load("NIFTY"), key=lambda d: d["day"])

PLANS = {
 "A":  dict(cap=8000, minhold=30),
 "A2": dict(cap=8000, minhold=30, maxtr=1, nofirst=30, lastentry=810),
 "C":  dict(maxtr=1, nofirst=30, lastentry=810, target=5000, cap=2500),
}

def bars_of(d):
    idx = sorted(d.get("index") or [], key=lambda c: c["ts"])
    return [c for c in idx if ist(c["ts"]).strftime("%Y-%m-%d") == d["day"] and 555 <= hm(c["ts"]) <= 929]

def col_at(t):
    i = bisect.bisect_right(TS, t) - 1
    return BASE_EV[i][1] if i >= 0 else None

def sig_between(t0, t1):          # any real signal with t0 < ts <= t1
    a, b = bisect.bisect_right(TS, t0), bisect.bisect_right(TS, t1)
    return any(BASE_EV[x][2] for x in range(a, b))

def idea1(d):
    """Return (entry_ts, signal, note) or None."""
    bars = bars_of(d)
    if len(bars) < 30: return None
    start = bars[0]["ts"]
    j = bisect.bisect_left(TS, start) - 1
    while j >= 0 and not BASE_EV[j][2]: j -= 1
    if j < 0: return None
    st, _, ssig = BASE_EV[j]
    if not (hm(st) >= 915 and ist(st).strftime("%Y-%m-%d") < d["day"] and start - st <= 4 * 86400): return None
    orb = [b for b in bars if hm(b["ts"]) < 560]
    if len(orb) < 3: return None
    hi, lo = max(b["h"] for b in orb), min(b["l"] for b in orb)
    want = "B" if ssig == "BUY" else "R"
    for b in bars:
        t = hm(b["ts"])
        if t < 560: continue
        if t > 615: return None
        if sig_between(start - 60, b["ts"]): return None      # a newer real signal came first
        brk = b["c"] < lo if ssig == "SELL" else b["c"] > hi
        if brk and col_at(b["ts"]) == want:
            return (b["ts"] // 60 * 60, ssig, f"{ssig} from {ist(st).strftime('%m-%d %H:%M')}, ORB {lo:.0f}-{hi:.0f}")
    return None

def idea3(d, thr):
    bars = bars_of(d)
    if len(bars) < 30: return None
    o = bars[0]["o"]; b = next((x for x in bars if hm(x["ts"]) >= 560), None)
    if not b: return None
    mv = (b["c"] - o) / o
    if sig_between(bars[0]["ts"] - 60, b["ts"] - 60): return None   # a real signal already fired 9:15-9:19: normal rules apply
    if mv <= -thr and col_at(b["ts"]) == "R": return (b["ts"] // 60 * 60, "SELL", f"Nifty {mv*100:+.2f}% at 9:20, line red")
    if mv >= thr and col_at(b["ts"]) == "B": return (b["ts"] // 60 * 60, "BUY", f"Nifty {mv*100:+.2f}% at 9:20, line blue")
    return None

def events_with(extra):
    ev = BASE_EV + [(t, "B" if s == "BUY" else "R", s) for t, s in extra]
    ev.sort(key=lambda e: (e[0], 0 if e[2] else 1))
    out = []
    for e in ev:
        if out and out[-1][0] == e[0]:
            if out[-1][2]: continue
            out[-1] = e; continue
        out.append(e)
    return out

def run(plan, rule=None):
    """rule: None | ('carry',) | ('early', thr)"""
    trig = {}
    for d in datas:
        r = None
        if rule and rule[0] == "carry": r = idea1(d)
        if rule and rule[0] == "early": r = idea3(d, rule[1])
        if r: trig[d["day"]] = r
    bi.REAL["NIFTY"] = events_with([(v[0], v[1]) for v in trig.values()])
    days, trades = [], []
    for d in datas:
        P = dict(bf.BASE, **PLANS[plan])
        if d["day"] in trig and P["nofirst"]:
            P["nofirst"] = min(P["nofirst"], hm(trig[d["day"]][0]) - 555)
        r = bf.run_day("NIFTY", d, P)
        if r:
            days.append((r[0]["day"], r[0]["A"], r[0]["At"]))
            trades += [t for t in r[1] if t["plan"] == "A"]
    bi.REAL["NIFTY"] = BASE_EV
    return days, trades, trig

RUNS = [("A", None), ("A", ("carry",)),
        ("A2", None), ("A2", ("carry",)), ("A2", ("early", .002)), ("A2", ("early", .003)), ("A2", ("early", .004)),
        ("C", None), ("C", ("carry",)), ("C", ("early", .002)), ("C", ("early", .003)), ("C", ("early", .004))]
name = lambda p, r: p + " " + ("now" if not r else "carry" if r[0] == "carry" else f"early{r[1]*100:.1f}%")
res, trigs, trs = {}, {}, {}
cols = []
for p, r in RUNS:
    n = name(p, r); cols.append(n); res[n], trs[n], trigs[n] = run(p, r)

wk = {n: defaultdict(int) for n in cols}; mo = {n: defaultdict(int) for n in cols}
for n in cols:
    for day, net, _ in res[n]:
        d0 = datetime.strptime(day, "%Y-%m-%d")
        wk[n][(d0 - timedelta(days=d0.weekday())).strftime("%Y-%m-%d")] += net; mo[n][day[:7]] += net
print("WEEK_OF," + ",".join(cols))
for k in sorted(wk[cols[0]]): print(k + "," + ",".join(str(wk[n][k]) for n in cols))
print("MONTH," + ",".join(cols))
for k in sorted(mo[cols[0]]): print(k + "," + ",".join(str(mo[n][k]) for n in cols))
print("STAT," + ",".join(cols))
for lab, f in [("total", lambda d: sum(x[1] for x in d)), ("days", len), ("trades", lambda d: sum(x[2] for x in d)),
               ("win_days", lambda d: sum(x[1] > 0 for x in d)), ("worst_day", lambda d: min(x[1] for x in d)),
               ("best_day", lambda d: max(x[1] for x in d))]:
    print(lab + "," + ",".join(str(f(res[n])) for n in cols))
print("TRIGGER_DAYS,plan,rule,day,why,net_now,net_new,trade")
for p, r in RUNS:
    if not r: continue
    n = name(p, r); base = {x[0]: x[1] for x in res[name(p, None)]}; new = {x[0]: x[1] for x in res[n]}
    for day, v in sorted(trigs[n].items()):
        tr = next((t for t in trs[n] if t["day"] == day), None)
        tdesc = f"{tr['opt']} {tr['in']}-{tr['out']} {tr['buy']}->{tr['sell']} {tr['why']}" if tr else "no trade"
        print(f"TRIG,{p},{n.split(' ')[1]},{day},{v[2]},{base.get(day,'nd')},{new.get(day,'nd')},{tdesc}")
