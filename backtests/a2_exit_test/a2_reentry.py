"""A2 profit lock + re-entry test on REAL Nifty TrendIkaterr signals + REAL option 1-min candles (data/cache). Read-only.
Lock: once open profit >= LOCK, exit if it falls to 50% of peak. Re-entry (max 2/day) only while the Nifty line still agrees,
before 13:30, cap/2-loss rules intact. Modes: dip = option falls X% below lock-exit price; bounce = falls X% then rises Y% off its low;
nifty = option X% below exit AND the Nifty 1-min candle closes in trend direction.
"""
from collections import defaultdict
from datetime import datetime, timedelta
import backtest_indices as bi, bt_rules as bf
bi.load_real("NIFTY", "nifty-real-trendikaterr-signals-aug-nov.csv")
A2 = dict(cap=8000, minhold=30, maxtr=1, nofirst=30, lastentry=810)
V = {"now": {}}
for L in (8000, 10000):
    k = f"{L//1000}k"
    V[f"lock@{k}"] = dict(lockrs=L, lockfrac=0.5)
    V[f"lock@{k}+dip5%"] = dict(lockrs=L, lockfrac=0.5, remode="dip", redip=0.05)
    V[f"lock@{k}+dip10%"] = dict(lockrs=L, lockfrac=0.5, remode="dip", redip=0.10)
    V[f"lock@{k}+bounce5/3"] = dict(lockrs=L, lockfrac=0.5, remode="bounce", redip=0.05, rebounce=0.03)
    V[f"lock@{k}+nifty3%"] = dict(lockrs=L, lockfrac=0.5, remode="nifty", redip=0.03)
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
for lab, f in [("total", lambda d: sum(x[1] for x in d)), ("trades", lambda d: sum(x[2] for x in d)),
               ("win_days", lambda d: sum(x[1] > 0 for x in d)), ("worst_day", lambda d: min(x[1] for x in d)),
               ("best_day", lambda d: max(x[1] for x in d)),
               ("lock_exits", lambda d: sum(w == "profit lock" for x in d for w in x[3]))]:
    print(lab + "," + ",".join(str(f(res[n])) for n in names))
