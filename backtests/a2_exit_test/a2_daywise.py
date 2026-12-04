"""Day-by-day A2 under the live rule from 4 Dec (lock at Rs10k keep 50%, re-enter on 10% dip while line agrees).
REAL Nifty TrendIkaterr signals + REAL option 1-min candles (data/cache). Read-only. Writes a2_daywise.csv."""
import csv, backtest_indices as bi, bt_rules as bf
bi.load_real("NIFTY", "nifty-real-trendikaterr-signals-aug-nov.csv")
P = dict(bf.BASE, cap=8000, minhold=30, maxtr=1, nofirst=30, lastentry=810, lockrs=10000, lockfrac=0.5, remode="dip", redip=0.10)
rows = []
for d in bf.load("NIFTY"):
    r = bf.run_day("NIFTY", d, P)
    if not r: continue
    tr = [t for t in r[1] if t["plan"] == "A"]
    desc = " | ".join(f'{t["opt"]} {t["in"]}->{t["out"]} {t["buy"]}->{t["sell"]} x{t["qty"]} ({t["why"]}) {t["net"]}' for t in tr) or "no trade"
    rows.append([r[0]["day"], r[0]["A"], len(tr), desc])
with open("a2_daywise.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["day", "net", "trades", "detail"]); w.writerows(rows)
print("day,net,trades,detail")
for x in rows: print(",".join(str(v) for v in x))
print("TOTAL", sum(x[1] for x in rows))
