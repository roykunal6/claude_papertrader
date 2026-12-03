"""Profit-lock test for A2 and A on REAL Nifty TrendIkaterr signals + REAL option 1-min candles (data/cache).
Lock: once open profit (after charges) reaches LOCK rupees, exit if it falls back to FRAC x the peak open profit.
Run: python3 a2_lock.py  (from this folder, with data/cache present). Read-only, no orders.
"""
from collections import defaultdict
from datetime import datetime, timedelta
import backtest_indices as bi, bt_rules as bf
bi.load_real("NIFTY", "nifty-real-trendikaterr-signals-aug-nov.csv")
PLANS = {"A2": dict(cap=8000, minhold=30, maxtr=1, nofirst=30, lastentry=810),
         "A": dict(cap=8000, minhold=30)}
V = {"now": {},
     "lock50%@5k": dict(lockrs=5000, lockfrac=0.5),
     "lock50%@8k": dict(lockrs=8000, lockfrac=0.5),
     "lock70%@8k": dict(lockrs=8000, lockfrac=0.7),
     "lock50%@10k": dict(lockrs=10000, lockfrac=0.5)}
datas = bf.load("NIFTY")
for plan, base in PLANS.items():
    res = {}
    for name, v in V.items():
        P = dict(bf.BASE, **base, **v); days = []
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
    print(f"=== PLAN {plan} ===")
    print("WEEK_OF," + ",".join(names))
    for k in sorted(wk[names[0]]): print(k + "," + ",".join(str(wk[n][k]) for n in names))
    print("MONTH," + ",".join(names))
    for k in sorted(mo[names[0]]): print(k + "," + ",".join(str(mo[n][k]) for n in names))
    print("STAT," + ",".join(names))
    for lab, f in [("total", lambda d: sum(x[1] for x in d)), ("days", len), ("trades", lambda d: sum(x[2] for x in d)),
                   ("win_days", lambda d: sum(x[1] > 0 for x in d)), ("worst_day", lambda d: min(x[1] for x in d)),
                   ("best_day", lambda d: max(x[1] for x in d)),
                   ("lock_exits", lambda d: sum(w == "profit lock" for x in d for w in x[3]))]:
        print(lab + "," + ",".join(str(f(res[n])) for n in names))
