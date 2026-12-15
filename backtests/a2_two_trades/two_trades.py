"""A2 with 1 vs 2 vs 3 fresh signal trades/day. REAL TrendIkaterr signals + REAL option 1-min candles (data/cache). Read-only.
Run from repo root with this folder's files copied in:  python3 two_trades.py NIFTY|SENSEX
Re-entries after profit lock don't count as fresh trades (max 2/day as now). Rs 8k cap, 2-loss stop are for the whole day.
"""
import sys
from collections import defaultdict
from datetime import datetime, timedelta
import backtest_indices as bi, bt_rules as bf
IDX = sys.argv[1] if len(sys.argv) > 1 else "NIFTY"
bi.load_real(IDX, {"NIFTY": "nifty-real-trendikaterr-signals-aug-nov.csv", "SENSEX": "sensex-real-trendikaterr-signals.csv"}[IDX])
A2 = dict(cap=8000, minhold=30, maxtr=1, nofirst=30, lastentry=810, lockrs=10000, lockfrac=0.5, remode="dip", redip=0.10)
V = {"A2 now": {}, "1/day (fresh count)": dict(freshcount=True, maxtr=1),
     "2/day": dict(freshcount=True, maxtr=2), "3/day": dict(freshcount=True, maxtr=3)}
datas = bf.load(IDX); res = {}; trs = {}
for name, v in V.items():
    P = {**bf.BASE, **A2, **v}; days = []; tl = []
    for d in datas:
        r = bf.run_day(IDX, d, P)
        if r: days.append((r[0]["day"], r[0]["A"], r[0]["At"])); tl += [t for t in r[1] if t["plan"] == "A"]
    res[name] = days; trs[name] = tl
names = list(V); wk = {n: defaultdict(int) for n in names}; mo = {n: defaultdict(int) for n in names}
for n in names:
    for day, net, _ in res[n]:
        d0 = datetime.strptime(day, "%Y-%m-%d")
        wk[n][(d0 - timedelta(days=d0.weekday())).strftime("%Y-%m-%d")] += net; mo[n][day[:7]] += net
print(IDX, "days", datas[0]["day"], "to", datas[-1]["day"])
print("WEEK_OF|" + "|".join(names))
for k in sorted(wk[names[0]]): print(k + "|" + "|".join(str(wk[n][k]) for n in names))
print("MONTH|" + "|".join(names))
for k in sorted(mo[names[0]]): print(k + "|" + "|".join(str(mo[n][k]) for n in names))
print("STAT|" + "|".join(names))
for lab, f in [("total", lambda n: sum(x[1] for x in res[n])), ("days", lambda n: len(res[n])), ("trades", lambda n: len(trs[n])),
               ("win_trades", lambda n: sum(t["net"] > 0 for t in trs[n])), ("win_days", lambda n: sum(x[1] > 0 for x in res[n])),
               ("loss_days", lambda n: sum(x[1] < 0 for x in res[n])), ("worst_day", lambda n: min(res[n], key=lambda x: x[1])),
               ("best_day", lambda n: max(res[n], key=lambda x: x[1]))]:
    print(lab + "|" + "|".join(str(f(n)) for n in names))
# P&L of trades that only exist in the 2/day run (the extra fresh trades)
for n in ("2/day", "3/day"):
    base = {(t["day"], t["in"], t["opt"]) for t in trs["1/day (fresh count)"]}
    ex = [t for t in trs[n] if (t["day"], t["in"], t["opt"]) not in base]
    print(f"\nExtra/changed trades in {n}: {len(ex)}, wins {sum(t['net']>0 for t in ex)}, net {sum(t['net'] for t in ex):+,}")
    for t in ex: print("  ", t["day"], t["opt"], t["in"], t["out"], t["why"], t["net"])
