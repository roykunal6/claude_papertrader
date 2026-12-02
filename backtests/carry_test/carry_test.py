"""Carry-over test: a Nifty TrendIkaterr BUY/SELL on the last candles (at/after 15:15, after the close-all)
is counted as a signal at the next trading day's open, if no newer signal came and the line still has
the signal's colour (blue for BUY, red for SELL).
  A: carried signal at 9:15.   A2 and C: carried signal at 9:45 (their first allowed entry).
REAL Nifty TrendIkaterr signals + REAL expired option 1-min candles (data/cache). Nothing simulated.
Run from the folder with bt_rules.py, backtest_indices.py, nifty-real-trendikaterr-signals-aug-nov.csv and data/cache.
"""
import bisect
from collections import defaultdict
from datetime import datetime, timedelta
import backtest_indices as bi, bt_rules as bf
from backtest_indices import ist, hm

bi.load_real("NIFTY", "nifty-real-trendikaterr-signals-aug-nov.csv")
BASE_EV = list(bi.REAL["NIFTY"])
datas = bf.load("NIFTY")

PLANS = {
 "A":  dict(cap=8000, minhold=30),
 "A2": dict(cap=8000, minhold=30, maxtr=1, nofirst=30, lastentry=810),
 "C":  dict(maxtr=1, nofirst=30, lastentry=810, target=5000, cap=2500),
}
CARRY_AT = {"A": 555, "A2": 585, "C": 585}   # minutes after midnight: 9:15 / 9:45

def day_first_ts(data):
    idx = sorted(data.get("index") or [], key=lambda c: c["ts"])
    d = data["day"]
    return [c["ts"] for c in idx if ist(c["ts"]).strftime("%Y-%m-%d") == d and 555 <= hm(c["ts"]) <= 929]

def carried_events(at_min):
    ev = sorted(BASE_EV); ts = [e[0] for e in ev]; added = []
    days = sorted(datas, key=lambda d: d["day"])
    for d in days:
        bars = day_first_ts(d)
        if not bars: continue
        start = bars[0]
        tgt = next((t for t in bars if hm(t) >= at_min), None)
        if tgt is None: continue
        i0 = bisect.bisect_left(ts, start) - 1      # last event before today's open
        # find the last signal before today's open
        j = i0
        while j >= 0 and not ev[j][2]: j -= 1
        if j < 0: continue
        st, scol, ssig = ev[j]
        if not (hm(st) >= 915 and ist(st).strftime("%Y-%m-%d") < d["day"]): continue
        if (start - st) > 4 * 86400: continue         # only the previous trading day
        # no newer signal between today's open and the carry time
        k = bisect.bisect_right(ts, tgt) - 1
        if any(ev[x][2] for x in range(i0 + 1, k + 1)): continue
        col_now = ev[k][1] if k >= 0 else None
        want = "B" if ssig == "BUY" else "R"
        if col_now != want: continue
        added.append((tgt // 60 * 60, want, ssig, d["day"], ist(st).strftime("%m-%d %H:%M")))
    new = ev + [(a[0], a[1], a[2]) for a in added]
    new.sort(key=lambda e: (e[0], 0 if e[2] else 1))
    # drop a plain colour row sharing the carried timestamp so the signal row wins
    out = []
    for e in new:
        if out and out[-1][0] == e[0]:
            if out[-1][2]: continue
            out[-1] = e; continue
        out.append(e)
    return out, added

def run(plan, carry):
    if carry:
        bi.REAL["NIFTY"], added = carried_events(CARRY_AT[plan])
    else:
        bi.REAL["NIFTY"], added = BASE_EV, []
    P = dict(bf.BASE, **PLANS[plan]); days = []; tr = []
    for d in datas:
        r = bf.run_day("NIFTY", d, P)
        if r:
            days.append((r[0]["day"], r[0]["A"], r[0]["At"]))
            tr += [t for t in r[1] if t["plan"] == "A"]
    return days, tr, added

cols = []; res = {}; adds = {}; trades = {}
for plan in PLANS:
    for carry in (False, True):
        n = f"{plan} {'carry' if carry else 'now'}"; cols.append(n)
        res[n], trades[n], adds[n] = run(plan, carry)
bi.REAL["NIFTY"] = BASE_EV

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
print("CARRIED_SIGNALS")
for plan in PLANS:
    n = f"{plan} carry"; base = {x[0]: x[1] for x in res[f'{plan} now']}; car = {x[0]: x[1] for x in res[n]}
    for a in adds[n]:
        print(f"{plan},{a[3]},{a[2]} from {a[4]},now {base.get(a[3],'nd')},carry {car.get(a[3],'nd')}")
