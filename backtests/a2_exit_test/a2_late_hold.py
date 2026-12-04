"""A2 late-entry filter + no-30-min-hold test on REAL Nifty TrendIkaterr signals + REAL option 1-min candles (data/cache). Read-only.
A2 now = 1 trade/day, entries 9:45-13:30, Rs 8k cap, 30-min hold, lock@10k (exit at 50% of peak) + dip10% re-entry (max 2).
Late filters: move = |Nifty - 9:15 open| at the signal; swing = Nifty distance from the last-30-min high (Put) / low (Call).
Skipped signal -> wait for the next one (still 1 trade/day).
"""
from collections import defaultdict
from datetime import datetime, timedelta
import backtest_indices as bi, bt_rules as bf
bi.load_real("NIFTY", "nifty-real-trendikaterr-signals-aug-nov.csv")
A2 = dict(cap=8000, minhold=30, maxtr=1, nofirst=30, lastentry=810, lockrs=10000, lockfrac=0.5, remode="dip", redip=0.10)
V = {"A2 now": {}}
for x in (75, 100, 125, 150): V[f"skip move>{x}"] = dict(maxmove=x)
for x in (60, 80, 100, 120): V[f"skip swing>{x}"] = dict(maxswing=x)
V["no hold (exit on opp signal)"] = dict(minhold=0)
V["no hold (exit when line turns)"] = dict(minhold=0, oppexit=True)
V["15-min hold"] = dict(minhold=15)
datas = bf.load("NIFTY")
res, trs = {}, {}
for name, v in V.items():
    P = {**bf.BASE, **A2, **v}; days = []; tl = []
    for d in datas:
        r = bf.run_day("NIFTY", d, P)
        if r:
            days.append((r[0]["day"], r[0]["A"], r[0]["At"])); tl += [t for t in r[1] if t["plan"] == "A"]
    res[name] = days; trs[name] = tl
names = list(V)
wk = {n: defaultdict(int) for n in names}; mo = {n: defaultdict(int) for n in names}
for n in names:
    for day, net, _ in res[n]:
        d0 = datetime.strptime(day, "%Y-%m-%d")
        wk[n][(d0 - timedelta(days=d0.weekday())).strftime("%Y-%m-%d")] += net; mo[n][day[:7]] += net
print("WEEK_OF|" + "|".join(names))
for k in sorted(wk[names[0]]): print(k + "|" + "|".join(str(wk[n][k]) for n in names))
print("MONTH|" + "|".join(names))
for k in sorted(mo[names[0]]): print(k + "|" + "|".join(str(mo[n][k]) for n in names))
print("STAT|" + "|".join(names))
for lab, f in [("total", lambda d: sum(x[1] for x in d)), ("days", len), ("trades", lambda d: sum(x[2] for x in d)),
               ("win_days", lambda d: sum(x[1] > 0 for x in d)), ("loss_days", lambda d: sum(x[1] < 0 for x in d)),
               ("worst_day", lambda d: min(x[1] for x in d)), ("best_day", lambda d: max(x[1] for x in d))]:
    print(lab + "|" + "|".join(str(f(res[n])) for n in names))
print("\nA2-now first trades by Nifty move from 9:15 open at entry (abs pts)")
first = {}
for t in trs["A2 now"]: first.setdefault(t["day"], t)
def bucket(key, edges):
    for lo, hi in edges:
        g = [t for t in first.values() if lo <= abs(t[key]) < hi]
        if g: print(f"  {key} {lo}-{hi}: n={len(g)} wins={sum(t['net']>0 for t in g)} capHits={sum(t['why']=='daily cap' for t in g)} net={sum(t['net'] for t in g):+,} avg={sum(t['net'] for t in g)//len(g):+,}")
bucket("mv", [(0, 50), (50, 75), (75, 100), (100, 125), (125, 150), (150, 200), (200, 999)])
bucket("sw", [(0, 40), (40, 60), (60, 80), (80, 100), (100, 120), (120, 999)])
print("\nTRADES A2 now")
for t in trs["A2 now"]: print(t["day"], t["opt"], t["in"], t["out"], t["why"], t["net"], "mv", t["mv"], "sw", t["sw"])
for n in ("no hold (exit on opp signal)", "no hold (exit when line turns)"):
    w = defaultdict(int)
    for t in trs[n]: w[t["why"]] += 1
    print(n, "exits:", dict(w), "trades", len(trs[n]), "wins", sum(t["net"] > 0 for t in trs[n]))
