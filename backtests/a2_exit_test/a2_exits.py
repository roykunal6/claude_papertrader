"""A2 exit test on REAL Nifty TrendIkaterr signals + REAL expired option 1-min candles (data/cache).
Run from the folder that has bt_rules.py, backtest_indices.py, nifty-real-trendikaterr-signals-aug-nov.csv and data/cache.
A2 = 1 trade/day, entries 9:45-13:30, Rs 8k daily cap, 30-min min hold, exit on opposite signal or 3:15, no target.
"""
from collections import defaultdict
from datetime import datetime, timedelta
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import backtest_indices as bi, bt_rules as bf
bi.load_real("NIFTY", os.path.join(HERE, "nifty-real-trendikaterr-signals-aug-nov.csv"))
A2 = dict(cap=8000, minhold=30, maxtr=1, nofirst=30, lastentry=810)
V = {
 "A2 now": {},
 "+20% then trail 5%": dict(lockafter=0.20, trail=0.05),
 "+20% then trail 7%": dict(lockafter=0.20, trail=0.07),
 "book at +20%": dict(tp=0.20),
}
datas = bf.load("NIFTY")
res = {}
for name, v in V.items():
    P = dict(bf.BASE, **A2, **v); days = []
    for d in datas:
        r = bf.run_day("NIFTY", d, P)
        if r: days.append((r[0]["day"], r[0]["A"], r[0]["At"], [t["why"] for t in r[1] if t["plan"] == "A"]))
    res[name] = days
names = list(V)
wk = {n: defaultdict(int) for n in names}; mo = {n: defaultdict(int) for n in names}
for n in names:
    for day, net, _, _ in res[n]:
        d0 = datetime.strptime(day, "%Y-%m-%d")
        wk[n][(d0 - timedelta(days=d0.weekday())).strftime("%Y-%m-%d")] += net; mo[n][day[:7]] += net
print("WEEK_OF," + ",".join(names))
for k in sorted(wk[names[0]]): print(k + "," + ",".join(str(wk[n][k]) for n in names))
print("MONTH," + ",".join(names))
for k in sorted(mo[names[0]]): print(k + "," + ",".join(str(mo[n][k]) for n in names))
print("STAT," + ",".join(names))
for lab, f in [("total", lambda d: sum(x[1] for x in d)), ("days", len), ("trades", lambda d: sum(x[2] for x in d)),
               ("win_days", lambda d: sum(x[1] > 0 for x in d)), ("worst_day", lambda d: min(x[1] for x in d)),
               ("best_day", lambda d: max(x[1] for x in d)),
               ("exits_trail_or_tp", lambda d: sum(w in ("trail", "take profit") for x in d for w in x[3]))]:
    print(lab + "," + ",".join(str(f(res[n])) for n in names))
