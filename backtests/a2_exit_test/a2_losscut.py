"""Loss-reduction ideas on top of A2's live rule (lock 10k keep half + re-enter on 10% dip). REAL signals + REAL option candles. Read-only."""
from collections import defaultdict
from datetime import datetime, timedelta
import backtest_indices as bi, bt_rules as bf
bi.load_real("NIFTY", "nifty-real-trendikaterr-signals-aug-nov.csv")
BASE = dict(cap=8000, minhold=30, maxtr=1, nofirst=30, lastentry=810, lockrs=10000, lockfrac=0.5, remode="dip", redip=0.10)
V = {"new rule": {},
     "trade stop 4k": dict(maxloss_tr=4000), "trade stop 5k": dict(maxloss_tr=5000), "trade stop 6k": dict(maxloss_tr=6000),
     "hold 15min": dict(minhold=15), "hold 20min": dict(minhold=20), "no hold": dict(minhold=0),
     "breakeven after +3k": dict(be=3000), "breakeven after +5k": dict(be=5000),
     "cap 6k": dict(cap=6000), "stop order at cap": dict(stoporder=True),
     "skip if >3 signals before entry": dict(chop=3), "skip if >5 signals": dict(chop=5)}
datas = bf.load("NIFTY"); res = {}
for name, v in V.items():
    P = dict(bf.BASE, **BASE); P.update(v); days = []
    for d in datas:
        r = bf.run_day("NIFTY", d, P)
        if r: days.append((r[0]["day"], r[0]["A"], r[0]["At"]))
    res[name] = days
names = list(V)
wk = {n: defaultdict(int) for n in names}; mo = {n: defaultdict(int) for n in names}
for n in names:
    for day, net, _ in res[n]:
        d0 = datetime.strptime(day, "%Y-%m-%d"); wk[n][(d0 - timedelta(days=d0.weekday())).strftime("%Y-%m-%d")] += net; mo[n][day[:7]] += net
print("WEEK_OF," + ",".join(names))
for k in sorted(wk[names[0]]): print(k + "," + ",".join(str(wk[n][k]) for n in names))
print("MONTH," + ",".join(names))
for k in sorted(mo[names[0]]): print(k + "," + ",".join(str(mo[n][k]) for n in names))
print("STAT," + ",".join(names))
for lab, f in [("total", lambda d: sum(x[1] for x in d)), ("trades", lambda d: sum(x[2] for x in d)),
               ("win_days", lambda d: sum(x[1] > 0 for x in d)), ("loss_days", lambda d: sum(x[1] < 0 for x in d)),
               ("sum_losses", lambda d: sum(x[1] for x in d if x[1] < 0)), ("worst_day", lambda d: min(x[1] for x in d))]:
    print(lab + "," + ",".join(str(f(res[n])) for n in names))
