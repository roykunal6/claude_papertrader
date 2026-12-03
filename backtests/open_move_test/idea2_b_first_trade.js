// Idea 2 test (2 Dec 2026). READ-ONLY, runs inside Kunal's INDstocks flash tab (no orders, never clicks anything).
// Uses the REAL TrendIkaterr study values on the three loaded charts: Nifty (chart 0), Call (chart 1), Put (chart 2).
// B rules as live (sim_abc.js, from 1 Dec): option-chart 1st BUY -> buy, 1st SELL -> sell; later only BUY #3,#5.. held to 3:15;
// Call only if Nifty line blue and Nifty above 9:15 open, Put only if red and below; 20% stop; once +10% trail 10% below peak;
// exit at buy price after +5% (all trades); Rs5k daily cap; no entries after 14:45; stop after 2 losses; 3:15 close.
// Variant "hold": trade #1 ignores the 1st SELL and the back-to-buy-price exit; it holds while the Nifty line agrees
// (red for Put, blue for Call) and exits on the first closed minute where it does not (stop/trail/cap/3:15 still apply).
(() => {
  const w = document.querySelector('iframe[id^=tradingview_]').contentWindow;
  const charts = w.chartWidgetCollection.getAll();
  const IST = 19800;
  const read = (c) => {
    const m = c.model().model(), ms = m.mainSeries();
    const st = m.dataSources().find(s => s.metaInfo && /TRENDIKATERR/i.test(s.metaInfo().description || ''));
    const sd = {}; st.data().each((i, v) => { sd[v[0]] = v; return false; });
    const out = {}; ms.bars().each((i, v) => { const s = sd[v[0]] || []; out[v[0]] = { c: v[4], col: s[2], buy: s[3] != null, sell: s[4] != null }; return false; });
    return out;
  };
  const N = read(charts[0]), CE = read(charts[1]), PE = read(charts[2]);
  const day = t => new Date((t + IST) * 1000).toISOString().slice(0, 10);
  const hm = t => { const d = new Date((t + IST) * 1000); return d.getUTCHours() * 60 + d.getUTCMinutes(); };
  const chg = (v, side) => { const b = 10, ex = v * 0.0003503, se = v * 0.000001; return b + ex + se + (side === 'S' ? v * 0.001 : v * 0.00003) + (b + ex + se) * 0.18; };
  const SLIP = 0.003, LOT = 65, CAPITAL = 50000;
  const lotsFor = p => { let n = Math.floor(CAPITAL / (p * LOT)); while (n > 0 && p * n * LOT + chg(p * n * LOT, 'B') > CAPITAL) n--; return n; };
  const days = [...new Set(Object.keys(N).map(Number).map(day))].sort();
  const res = [];
  for (const D of days) {
    const ts = Object.keys(N).map(Number).filter(t => day(t) === D && hm(t) >= 555 && hm(t) <= 929).sort((a, b) => a - b);
    if (ts.length < 30 || !ts.some(t => CE[t]) || !ts.some(t => PE[t])) continue;
    if (!Object.keys(PE).some(t => day(+t) < D) && !Object.keys(CE).some(t => day(+t) < D)) {} // first day of a contract still counts
    const open915 = N[ts[0]].c; // close of 9:15 bar is not the open; use bar open below
    const out = {};
    for (const variant of ['now', 'hold']) {
      let pos = null, pnl = 0, n = 0, losses = 0, stopped = false; const cnt = { CE: [0, 0], PE: [0, 0] }; const tr = [];
      const last = { CE: null, PE: null };
      const close = (t, px, why) => { const sell = px * (1 - SLIP); const vb = pos.buy * pos.q, vs = sell * pos.q; const net = vs - vb - chg(vb, 'B') - chg(vs, 'S');
        tr.push(`${pos.typ}#${pos.k} ${String(Math.floor(hm(pos.t)/60)).padStart(2,'0')}:${String(hm(pos.t)%60).padStart(2,'0')}-${String(Math.floor(hm(t)/60)).padStart(2,'0')}:${String(hm(t)%60).padStart(2,'0')} ${pos.buy.toFixed(1)}->${sell.toFixed(1)} ${why} ${Math.round(net)}`);
        pnl += net; n++; if (net < 0) losses++; pos = null; };
      for (const t of ts) {
        const nb = N[t]; const O = { CE: CE[t], PE: PE[t] };
        for (const k of ['CE', 'PE']) if (O[k]) last[k] = O[k].c;
        if (hm(t) >= 915) { if (pos) close(t, last[pos.typ], '3:15'); break; }
        if (pos && O[pos.typ]) {
          const px = O[pos.typ].c; pos.peak = Math.max(pos.peak, px);
          const open = (px * (1 - SLIP)) * pos.q - pos.buy * pos.q - chg(pos.buy * pos.q, 'B') - chg(px * pos.q, 'S');
          if (px <= pos.buy * 0.8) close(t, px, 'stop20');
          else if (pnl + open <= -5000) { close(t, px, 'cap'); stopped = true; }
          else if (pos.peak >= pos.buy * 1.10 && px <= pos.peak * 0.90) close(t, px, 'trail');
          else if (variant === 'hold' && pos.k === 1) { const agree = pos.typ === 'CE' ? nb.col === 2 : nb.col === 0; if (!agree) close(t, px, 'Nifty line turned'); }
          else if (pos.peak >= pos.buy * 1.05 && px <= pos.buy * 1.01) close(t, px, 'back-to-buy');
        }
        if (pnl <= -5000) stopped = true;
        for (const k of ['CE', 'PE']) {
          const o = O[k]; if (!o) continue;
          if (o.buy) { cnt[k][0]++; const kk = cnt[k][0];
            if (!pos && kk % 2 === 1 && !stopped && losses < 2 && hm(t) <= 885) {
              const okLine = k === 'CE' ? nb.col === 2 : nb.col === 0; const okDir = k === 'CE' ? nb.c > dOpen(ts) : nb.c < dOpen(ts);
              if (okLine && okDir) { const buy = o.c * (1 + SLIP); const l = lotsFor(buy); if (l > 0) pos = { typ: k, buy, q: l * LOT, t, peak: buy, k: kk, hold: kk >= 3 }; }
            } }
          if (o.sell) { cnt[k][1]++; if (cnt[k][1] === 1 && pos && pos.typ === k && !pos.hold && !(variant === 'hold' && pos.k === 1)) close(t, o.c, '1st SELL'); }
        }
      }
      out[variant] = { net: Math.round(pnl), trades: tr };
    }
    res.push({ D, open: dOpen(ts), ...out });
  }
  function dOpen(ts) { let o = null; charts[0].model().model().mainSeries().bars().each((i, v) => { if (v[0] === ts[0]) { o = v[1]; return true; } return false; }); return o; }
  window.__ikIdea2 = res;
  return JSON.stringify(res.map(r => [r.D, r.open, r.now.net, r.hold.net, r.now.trades.join(' | '), r.hold.trades.join(' | ')]));
})()
