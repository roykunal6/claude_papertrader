// Started automatically by the TrendIkaterr Chart Watcher extension (runs in the INDstocks page itself).
// It starts the A/A2/B/C PAPER sim (below, same code as chart-watch/sim_abc.js) in ONE INDstocks tab only:
// the tab that shows the NIFTY 50, Call and Put charts. It restarts the sim when the date changes.
// The sim places no orders. The extension passes the sim's A2 book to the bot on this Mac (python run.py a2).
window.__ikStartSim = function () {
// TrendIkaterr paper simulator, versions A and B (C dropped 27 Nov). Inject into the INDstocks flash tab
// (NIFTY 50 + 25850-style Call + Put charts, each with TRENDIKATERR). Reads the chart data model, so mouse hover / hidden window don't matter.
// Paper only. State per day in localStorage 'ikSim-YYYY-MM-DD'. window.__ikSimState = A book (pos, closed, log, trk); .B = B book.
//
// A (from 30 Nov): follows the NIFTY 50 chart's TrendIkaterr. Nifty BUY + blue line held 5 s -> sell any Put, buy the Call.
//   Nifty SELL + red line held 5 s -> sell any Call, buy the Put. No stops. New entries 9:15-14:45. Square-off 3:15.
// B: option-chart signals. 1st BUY of the day -> buy, 1st SELL -> sell. Then buy only on BUY #3, #5, #7... and hold;
//   sell only if, after being 5%+ up, a candle closes back within 1% of the buy price. 20% hard stop.
//   New 1 Dec: the 5%-then-back-to-buy-price exit applies to trade #1 too; once up 10%, a stop trails 10% below the peak.
//   New 3 Dec: trade #1 instead holds while the Nifty line agrees (exit on first closed Nifty candle that doesn't).
//   New 27 Nov: B only buys when the Nifty line agrees (blue for the Call, red for the Put).
// C (from 30 Nov, chosen 29 Nov after real-data backtest): Nifty BUY+blue / SELL+red held 5 s, ONE trade a day,
//   entries only 9:45-13:30, book at +Rs 5,000 or stop at -Rs 2,500 (incl. charges, live price), else exit on opposite signal / 3:15.
// A2 (from 30 Nov, 29 Nov real-data test): A's signals and A's Rs 8k cap + 30-min hold, but ONE trade a day,
//   entries only 9:45-13:30, no profit target (exit on opposite signal or 3:15).
// G (PAPER TRACK ONLY, from 9 Dec, Kunal chose 8 Dec): "10:30 gap-trend entry". At 10:30, if A2 has no trade yet,
//   buy the Call if the last closed Nifty candle's line is blue AND today opened above yesterday's close AND Nifty is above
//   its 9:15 open (Put: red, gap down, below the open). Exit when the closed Nifty line turns against it; Rs 8k cap,
//   profit lock at Rs 10k (exit at half the peak), 3:15. One trade a day. Never sent to the bot.
// Both (27 Nov 16:05, Kunal): Call only if Nifty is above its 9:15 open, Put only if below; no new trades after 2 losing trades in a day.
if (window.__ikSim) clearInterval(window.__ikSim);
(() => {
  const LOT = 65, CAP = 50000, SLIP = 0.003, STOP = 0.20, HOLD_MS = 5000, B_TRAIL_ON = 0.10, B_TRAIL = 0.10;
  // 28 Nov (Kunal): daily loss cap incl. open trade (A Rs 8k, B Rs 5k); A holds each trade at least 30 min.
  const DAY_CAP = {A: 8000, A2: 8000, B: 5000, C: 2500, G: 8000}, C_TARGET = 5000, A_MIN_HOLD_MS = 30 * 60 * 1000;
  const ist = () => new Date(new Date().toLocaleString('en-US', {timeZone: 'Asia/Kolkata'}));
  const d0 = ist(); const KEY = 'ikSim-' + d0.getFullYear() + '-' + String(d0.getMonth() + 1).padStart(2, '0') + '-' + String(d0.getDate()).padStart(2, '0');
  let S = window.__ikSimState && window.__ikSimState.key === KEY ? window.__ikSimState : null;
  if (!S) { try { S = JSON.parse(localStorage.getItem(KEY) || 'null'); } catch (e) {} }
  S = S || {trk: {}, pos: {}, closed: [], log: []};
  S.key = KEY; S.B = S.B || {pos: {}, closed: []}; S.C = S.C || {pos: {}, closed: []}; S.A2 = S.A2 || {pos: {}, closed: []}; S.G = S.G || {pos: {}, closed: []}; S.nifty = S.nifty || {};
  window.__ikSimState = S; if (window.__ikRep == null || window.__ikRep >= S.log.length) window.__ikRep = S.log.length - 1;
  const books = {A: S, A2: S.A2, B: S.B, C: S.C, G: S.G};
  const save = () => { S.ts = Date.now(); try { localStorage.setItem(KEY, JSON.stringify(S)); } catch (e) {} };
  const r2 = x => Math.round(x * 20) / 20;
  const chg = (v, side) => { const b = 10, ex = v * 0.0003503, sebi = v * 0.000001; return b + ex + sebi + (side === 'S' ? v * 0.001 : v * 0.00003) + (b + ex + sebi) * 0.18; };
  const hm = d => d.getHours() * 60 + d.getMinutes();
  const barMin = t => { const x = new Date((t + 19800) * 1000); return x.getUTCHours() * 60 + x.getUTCMinutes(); };
  const L = m => { const t = ist().toTimeString().slice(0, 8); S.log.push(t + ' ' + m); };
  const colour = d => d[2] === 2 ? 'B' : d[2] === 0 ? 'R' : 'G';
  const signal = d => d[3] != null ? 'BUY' : d[4] != null ? 'SELL' : null;
  // Last 5 closed bars + the live bar for each chart (NIFTY 50, Call, Put).
  function read() {
    const f = document.querySelector('iframe[id^="tradingview_"]'); const w = f && f.contentWindow;
    if (!w || !w.chartWidgetCollection) return null;
    const out = [];
    for (const cw of w.chartWidgetCollection.getAll()) {
      try {
        const m = cw.model().model(), ms = m.mainSeries(), si = ms.symbolInfo && ms.symbolInfo();
        const pane = si && si.description; if (!pane) continue;
        const kind = /Call$/.test(pane) ? 'CE' : /Put$/.test(pane) ? 'PE' : /NIFTY 50/.test(pane) ? 'NIFTY' : null; if (!kind) continue;
        const st = m.dataSources().find(d => { try { return /TRENDIKATERR/.test(d.metaInfo().description); } catch (e) { return false; } });
        if (!st) continue;
        const B = ms.bars(), D = st.data(), li = B.lastIndex(); if (li == null || li < 6) continue;
        const live = B.valueAt(li), dl = D.valueAt(li);
        const bars = [];
        for (let i = li - 5; i <= li - 1; i++) { const b = B.valueAt(i), d = D.valueAt(i); if (!b || !d) continue;
          bars.push({t: b[0], hi: b[2], lo: b[3], px: b[4], val: d[1], st: colour(d), sig: signal(d)}); }
        const dayOf = t => new Date((t + 19800) * 1000).toISOString().slice(0, 10); let j = li; while (j > B.firstIndex() && B.valueAt(j - 1) && dayOf(B.valueAt(j - 1)[0]) === dayOf(live[0])) j--;
        out.push({pane, kind, price: live[4], bars, liveT: live[0], liveSig: dl ? signal(dl) : null, liveSt: dl ? colour(dl) : null, dayOpen: B.valueAt(j)[1], openIs915: barMin(B.valueAt(j)[0]) === 9 * 60 + 15});
      } catch (e) {}
    }
    return out;
  }
  const invested = bk => Object.values(bk.pos).reduce((a, p) => a + p.entry * p.qty, 0);
  function exit(name, pane, px, why) {
    const bk = books[name], p = bk.pos[pane]; if (!p) return; const sell = r2(px * (1 - SLIP));
    const gross = (sell - p.entry) * p.qty, ch = chg(p.entry * p.qty, 'B') + chg(sell * p.qty, 'S');
    bk.closed.push({pane, book: name, entry: p.entry, exit: sell, qty: p.qty, inT: p.t, outT: ist().toTimeString().slice(0, 5), why, net: Math.round(gross - ch)});
    delete bk.pos[pane]; L(`[${name}] SELL ${p.qty / LOT} lot ${pane} @${sell} (${why}) net ₹${Math.round(gross - ch)}`);
  }
  let NX = {px: null, open: null};   // Nifty price + 9:15 open, set each tick
  function enter(name, pane, px, why, extra) {
    const bk = books[name]; if (bk.pos[pane]) return;
    if (bk.capHit) { L(`[${name}] Skip ${pane}: done for today (cap/target hit)`); return; }
    const reent = extra && extra.reentry;
    if ((name === 'C' || name === 'A2' || name === 'G') && !reent && (bk.closed.length || Object.keys(bk.pos).length)) { L(`[${name}] Skip ${pane}: already traded today (1 trade a day)`); return; }
    // Rule 1 (27 Nov): stop new trades after 2 losing trades in the day.
    if (bk.closed.filter(t => t.net < 0).length >= 2) { L(`[${name}] Skip ${pane}: already 2 losing trades today`); return; }
    // Rule 2 (27 Nov): trade with the day's direction - Call only if Nifty is above its 9:15 open, Put only if below.
    if (!reent && NX.px != null && NX.open != null) { const call = /Call$/.test(pane);
      if (call ? NX.px < NX.open : NX.px > NX.open) { L(`[${name}] Skip ${pane}: Nifty ${Math.round(NX.px)} is ${call ? 'below' : 'above'} its 9:15 open ${Math.round(NX.open)}`); return; } }
    const buy = r2(px * (1 + SLIP));
    const lots = Math.floor((CAP - invested(bk)) / (buy * LOT));
    if (lots < 1) { L(`[${name}] Skip ${pane}: not enough of ₹50k left`); return; }
    bk.pos[pane] = Object.assign({entry: buy, qty: lots * LOT, peak: buy, t: ist().toTimeString().slice(0, 5), ms: Date.now()}, extra || {});
    L(`[${name}] BUY ${lots} lot ${pane} @${buy} (${why})`);
  }
  function tick() { window.__ikTicks = (window.__ikTicks || 0) + 1;
    const now = ist(), mnow = hm(now); if (mnow < 9 * 60 + 15) return; const rd = read(); if (!rd) return;
    const opt = rd.filter(r => r.kind !== 'NIFTY'), nf = rd.find(r => r.kind === 'NIFTY');
    // 2 Dec fix: the chart may only hold bars from mid-day, so its first loaded bar is not the 9:15 open.
    // Use the real 9:15 open fetched from the chart's datafeed (S.open915); fall back to the chart only if its first bar is 9:15.
    if (nf && S.open915 == null && nf.openIs915) S.open915 = nf.dayOpen;
    if (nf && S.open915 == null && !S.openWarn) { S.openWarn = 1; L('Warning: real 9:15 open not known yet; Call/Put direction rule paused until it is'); }
    NX = nf ? {px: nf.price, open: S.open915 != null ? S.open915 : null} : {px: null, open: null};
    for (const r of opt) (S.trk[r.pane] || (S.trk[r.pane] = {})).lastPx = r.price;
    if (mnow >= 15 * 60 + 15) { for (const n of ['A','A2','B','C','G']) for (const pn of Object.keys(books[n].pos)) { const r = rd.find(x => x.pane === pn); exit(n, pn, r ? r.price : books[n].pos[pn].entry, '3:15 square-off'); } save(); return; }
    // ---- Daily loss cap (closed trades + open trade marked at live price, after charges) ----
    for (const n of ['A', 'A2', 'B', 'C', 'G']) { const bk = books[n]; if (bk.capHit) continue;
      let day = bk.closed.reduce((a, t) => a + t.net, 0);
      for (const [pn, p] of Object.entries(bk.pos)) { const r = rd.find(x => x.pane === pn); if (!r) continue; const sell = r.price * (1 - SLIP);
        day += (sell - p.entry) * p.qty - chg(p.entry * p.qty, 'B') - chg(sell * p.qty, 'S'); }
      if (n === 'C' && day >= C_TARGET) { bk.capHit = true; L(`[C] Target hit (₹${Math.round(day)}): booking and stopping for today`);
        for (const pn of Object.keys(bk.pos)) { const r = rd.find(x => x.pane === pn); exit(n, pn, r ? r.price : bk.pos[pn].entry, 'target +₹5,000'); } continue; }
      if (day <= -DAY_CAP[n]) { bk.capHit = true; L(`[${n}] Daily loss cap hit (₹${Math.round(day)}): closing and stopping for today`);
        for (const pn of Object.keys(bk.pos)) { const r = rd.find(x => x.pane === pn); exit(n, pn, r ? r.price : bk.pos[pn].entry, 'daily loss cap'); } } }
    const ce = opt.find(r => r.kind === 'CE'), pe = opt.find(r => r.kind === 'PE');
    // ---- A / A2 late exit: an opposite signal was ignored inside 30 min; once 30 min are up, exit if the closed Nifty candle is still against the trade ----
    if (nf && nf.bars.length) { const lcol = nf.bars[nf.bars.length - 1].st;
      for (const n of ['A', 'A2']) for (const [pn, p] of Object.entries(books[n].pos)) {
        if (!p.skipped || Date.now() - (p.ms || 0) < A_MIN_HOLD_MS) continue;
        const call = /Call$/.test(pn); if (call ? lcol === 'R' : lcol === 'B') { const r = opt.find(x => x.pane === pn); exit(n, pn, r ? r.price : p.entry, 'late exit: line still against after 30 min'); } } }
    // ---- A2 profit lock + re-entry (from 4 Dec, Kunal chose 3 Dec; real-data test +3,11,776 vs +2,94,907) ----
    // Once A2's open profit (after charges) reaches Rs10k, exit if it falls back to half its peak. Then buy the same option
    // again if it drops 10% below that exit price, only while the last closed Nifty candle's line still agrees, up to 13:30,
    // max 2 re-entries a day. Rs8k cap, 2-loss rule, 30-min hold and signal exits stay.
    { const A2b = S.A2;
      for (const [pn, p] of Object.entries(A2b.pos)) { const r = opt.find(x => x.pane === pn); if (!r) continue; const sell = r.price * (1 - SLIP);
        const op = (sell - p.entry) * p.qty - chg(p.entry * p.qty, 'B') - chg(sell * p.qty, 'S'); p.pkp = Math.max(p.pkp == null ? -1e9 : p.pkp, op);
        if (p.pkp >= 10000 && op <= p.pkp * 0.5) { exit('A2', pn, r.price, `profit lock: peak +₹${Math.round(p.pkp)}, kept half`);
          if ((A2b.nre || 0) < 2) { A2b.re = {pane: pn, exit: r.price}; L(`[A2] Watching ${pn} for re-entry at or below ₹${r2(r.price * 0.9)}`); } } }
      const re = A2b.re;
      if (re && Object.keys(A2b.pos).length) A2b.re = null;
      else if (re) { const call = /Call$/.test(re.pane), lcol = nf && nf.bars.length ? nf.bars[nf.bars.length - 1].st : null;
        if (A2b.capHit || mnow > 13 * 60 + 30 || (lcol && (call ? lcol !== 'B' : lcol !== 'R'))) { A2b.re = null; L(`[A2] Re-entry watch cancelled (${A2b.capHit ? 'cap hit' : mnow > 13 * 60 + 30 ? 'after 13:30' : 'Nifty line turned'})`); }
        else { const r = opt.find(x => x.pane === re.pane); if (r && r.price <= re.exit * 0.9) { A2b.re = null; A2b.nre = (A2b.nre || 0) + 1;
          enter('A2', re.pane, r.price, `re-entry: 10% below lock exit ₹${re.exit}, Nifty line still agrees`, {reentry: true}); } } } }
    // ---- G: 10:30 gap-trend entry (paper track only; never touches A2 or the bot) ----
    try { const G = S.G, lcG = nf && nf.bars.length ? nf.bars[nf.bars.length - 1].st : null;
      for (const [pn, p] of Object.entries(G.pos)) { const r = opt.find(x => x.pane === pn); if (!r) continue;
        const call = /Call$/.test(pn), sell = r.price * (1 - SLIP);
        const op = (sell - p.entry) * p.qty - chg(p.entry * p.qty, 'B') - chg(sell * p.qty, 'S'); p.pkp = Math.max(p.pkp == null ? -1e9 : p.pkp, op);
        if (p.pkp >= 10000 && op <= p.pkp * 0.5) exit('G', pn, r.price, `profit lock: peak +₹${Math.round(p.pkp)}, kept half`);
        else if (lcG && (call ? lcG === 'R' : lcG === 'B')) exit('G', pn, r.price, 'Nifty line turned against it'); }
      if (!G.checked && mnow >= 10 * 60 + 30 && mnow <= 10 * 60 + 35 && nf && ce && pe) { G.checked = true;
        const a2busy = S.A2.closed.length || Object.keys(S.A2.pos).length || S.A2.re;
        if (a2busy) L('[G] 10:30 check: A2 already traded today, no G trade');
        else if (S.prevClose == null || S.open915 == null) L('[G] 10:30 check: yesterday close or 9:15 open not known, no G trade');
        else { const gap = S.open915 - S.prevClose, up = lcG === 'B' && gap > 0, dn = lcG === 'R' && gap < 0;
          L(`[G] 10:30 check: line ${lcG === 'B' ? 'blue' : lcG === 'R' ? 'red' : 'grey'}, gap ${Math.round(gap)} (open ${S.open915} vs yesterday ${S.prevClose})`);
          if (up) enter('G', ce.pane, ce.price, 'gap-trend: blue line + gap up at 10:30, A2 no trade');
          else if (dn) enter('G', pe.pane, pe.price, 'gap-trend: red line + gap down at 10:30, A2 no trade');
          else L('[G] Line does not agree with the gap: no G trade'); } }
      if (!G.checked && mnow > 10 * 60 + 35) G.checked = true;
    } catch (e) { S.err = (S.err || []).slice(-9).concat([ist().toTimeString().slice(0,8) + ' G: ' + e.message]); }
    // ---- A: Nifty signal, held 5 s ----
    try { if (nf && ce && pe) {
      const k = S.nifty, lc = nf.bars[nf.bars.length - 1], nowMs = Date.now();
      let ev = null, evT = null;
      if (nf.liveSig === 'BUY' && nf.liveSt === 'B' || nf.liveSig === 'SELL' && nf.liveSt === 'R') { ev = nf.liveSig; evT = nf.liveT; }
      else if (lc && (lc.sig === 'BUY' && lc.st === 'B' || lc.sig === 'SELL' && lc.st === 'R')) { ev = lc.sig; evT = lc.t; }
      if (ev && k.done !== ev + evT) {
        if (!k.seen || k.seen.key !== ev + evT) k.seen = {key: ev + evT, at: nowMs};
        else if (nowMs - k.seen.at >= HOLD_MS) {
          k.done = ev + evT; const m = barMin(evT), win = m >= 9 * 60 + 15 && m <= 14 * 60 + 45;
          L(`NIFTY ${ev} signal + ${ev === 'BUY' ? 'blue' : 'red'} line held 5s`);
          const [out, inn] = ev === 'BUY' ? [pe, ce] : [ce, pe];
          const op = S.pos[out.pane], heldMs = op ? Date.now() - (op.ms || Date.now()) : Infinity;
          if (op && heldMs < A_MIN_HOLD_MS) { op.skipped = true; L(`[A] Ignore Nifty ${ev}: ${out.pane} held only ${Math.round(heldMs / 60000)} min (30 min minimum)`); }
          else {
          exit('A', out.pane, out.price, `Nifty ${ev} signal`);
          if (win) enter('A', inn.pane, inn.price, `Nifty ${ev} + ${ev === 'BUY' ? 'blue' : 'red'} line held 5s`); }
          // A2: one trade a day, 9:45-13:30 entries, 30-min hold before an opposite-signal exit
          { const o2 = S.A2.pos[out.pane], h2 = o2 ? Date.now() - (o2.ms || Date.now()) : Infinity;
            if (o2 && h2 < A_MIN_HOLD_MS) { o2.skipped = true; L(`[A2] Ignore Nifty ${ev}: ${out.pane} held only ${Math.round(h2 / 60000)} min (30 min minimum)`); }
            else { exit('A2', out.pane, out.price, `Nifty ${ev} signal`);
              if (m >= 9 * 60 + 45 && m <= 13 * 60 + 30) enter('A2', inn.pane, inn.price, `Nifty ${ev} + ${ev === 'BUY' ? 'blue' : 'red'} line held 5s`); } }
          // C: one trade a day, 9:45-13:30 entries, exits on opposite signal (no min hold)
          exit('C', out.pane, out.price, `Nifty ${ev} signal`);
          if (m >= 9 * 60 + 45 && m <= 13 * 60 + 30) enter('C', inn.pane, inn.price, `Nifty ${ev} + ${ev === 'BUY' ? 'blue' : 'red'} line held 5s`);
        }
      } else if (!ev) k.seen = null;
    } } catch (e) { S.err = (S.err || []).slice(-9).concat([ist().toTimeString().slice(0,8) + ' A: ' + e.message]); }
    // ---- B: option-chart signals on closed candles, Nifty colour filter on entries ----
    const nCol = nf && nf.bars.length ? nf.bars[nf.bars.length - 1].st : null;
    for (const r of opt) { try {
      if (!r.price || r.bars.length < 3) continue;
      const k = S.trk[r.pane];
      const pb = S.B.pos[r.pane];
      if (pb) { pb.peak = Math.max(pb.peak, r.price);
        if (r.price <= pb.entry * (1 - STOP)) exit('B', r.pane, r.price, '20% stop');
        // 1 Dec (Kunal): once up 10%, trail a stop 10% below the peak (live price).
        else if (pb.peak >= pb.entry * (1 + B_TRAIL_ON) && r.price <= pb.peak * (1 - B_TRAIL)) exit('B', r.pane, r.price, `trailing stop: 10% below peak ${pb.peak}`); }
      const c = r.bars[r.bars.length - 1];
      if (k.barT === c.t) continue;               // act once per newly closed candle
      const first = k.barT == null; k.barT = c.t;
      if (k.closed && c.st !== k.closed) L(`${r.pane} candle closed ${c.st === 'B' ? 'BLUE' : c.st === 'R' ? 'RED' : 'GREEN'}`);
      k.closed = c.st;
      if (first) continue;                        // don't trade on the bar that was already closed when we started
      const bm = barMin(c.t), inWin = bm >= 9 * 60 + 15 && bm <= 14 * 60 + 45, px = c.px;
      if (c.sig === 'BUY') k.buyN = (k.buyN || 0) + 1;
      const p = S.B.pos[r.pane];
      if (p) {
        p.up = p.up || c.hi >= p.entry * 1.05;
        // 3 Dec (Kunal, 2 Dec): trade #1 holds while the Nifty line agrees (red for Put, blue for Call) and exits on the
        // first closed Nifty candle that does not; no 1st-SELL or back-to-buy exit for it. 20% stop, 10% trail, Rs5k cap stay.
        if (p.n === 1) { const agreeN = r.kind === 'CE' ? nCol === 'B' : nCol === 'R'; if (nCol && !agreeN) exit('B', r.pane, px, `Nifty line turned ${nCol === 'B' ? 'blue' : nCol === 'R' ? 'red' : 'green'}`); }
        else if (p.up && c.px <= p.entry * 1.01) exit('B', r.pane, px, 'came back to the buy price');
      } else if (c.sig === 'BUY' && inWin && (k.buyN === 1 || (k.buyN >= 3 && k.buyN % 2 === 1))) {
        const agree = r.kind === 'CE' ? nCol === 'B' : nCol === 'R';
        if (agree) enter('B', r.pane, px, `BUY signal #${k.buyN} of the day, Nifty line agrees`, {n: k.buyN});
        else L(`[B] Skip ${r.pane} BUY #${k.buyN}: Nifty line is ${nCol === 'B' ? 'blue' : nCol === 'R' ? 'red' : 'green'}`);
      }
    } catch (e) { S.err = (S.err || []).slice(-9).concat([ist().toTimeString().slice(0,8) + ' ' + r.pane + ': ' + e.message]); } }
    save();
  }
  // Fetch today's real 9:15 Nifty open from the chart datafeed (1-min bars), once per day.
  (async () => { try { if (S.open915 != null) return;
    const host = Object.keys(window).map(k => { try { return window[k]; } catch (e) { return null; } }).find(v => v && v.datafeed && typeof v.datafeed.getBars === 'function');
    if (!host) return; const df = host.datafeed;
    const si = await new Promise((res, rej) => { df.resolveSymbol('INDI00012', res, rej); setTimeout(() => rej('timeout'), 8000); });
    const day = KEY.slice(6), t0 = Math.floor(Date.parse(day + 'T03:40:00Z') / 1000), t1 = Math.floor(Date.parse(day + 'T04:00:00Z') / 1000);
    const bars = await new Promise((res, rej) => { df.getBars(si, '1', {from: t0, to: t1, countBack: 400, firstDataRequest: false}, b => res(b), rej); setTimeout(() => rej('timeout'), 10000); });
    const b = bars.find(x => new Date(x.time + 19800000).toISOString().slice(0, 16) === day + 'T09:15');
    if (b) { S.open915 = b.open; L(`Nifty 9:15 open today = ${b.open} (from chart data)`); save(); }
  } catch (e) { S.err = (S.err || []).slice(-9).concat(['open915: ' + e]); } })();
  // Fetch yesterday's Nifty close (last 1-min bar before today) for plan G's gap check, once per day.
  (async () => { try { if (S.prevClose != null) return;
    const host = Object.keys(window).map(k => { try { return window[k]; } catch (e) { return null; } }).find(v => v && v.datafeed && typeof v.datafeed.getBars === 'function');
    if (!host) return; const df = host.datafeed;
    const si = await new Promise((res, rej) => { df.resolveSymbol('INDI00012', res, rej); setTimeout(() => rej('timeout'), 8000); });
    const day = KEY.slice(6), t1 = Math.floor(Date.parse(day + 'T03:40:00Z') / 1000), t0 = t1 - 6 * 86400;
    const bars = await new Promise((res, rej) => { df.getBars(si, '1', {from: t0, to: t1, countBack: 3000, firstDataRequest: false}, b => res(b), rej); setTimeout(() => rej('timeout'), 10000); });
    const prev = bars.filter(x => new Date(x.time + 19800000).toISOString().slice(0, 10) < day && new Date(x.time + 19800000).toISOString().slice(11, 16) <= '15:29');
    if (prev.length) { const b = prev[prev.length - 1]; S.prevClose = b.close; L(`Nifty yesterday close = ${b.close} (${new Date(b.time + 19800000).toISOString().slice(0, 16).replace('T', ' ')}, for plan G)`); save(); }
  } catch (e) { S.err = (S.err || []).slice(-9).concat(['prevClose: ' + e]); } })();
  window.__ikSim = setInterval(tick, 2000); tick();
})();
// (The old bottom-left P&L badge is gone: the extension's box, bottom right, shows A2.)
if (window.__ikBadgeT) clearInterval(window.__ikBadgeT);
{ const b = document.getElementById('__ikBadge'); if (b) b.remove(); }

};
(() => {
  if (window.__ikAuto) return; window.__ikAuto = true;
  const me = Math.random().toString(36).slice(2), LK = 'ikSimLeader';
  const ist = () => new Date(new Date().toLocaleString('en-US', {timeZone: 'Asia/Kolkata'}));
  const dayKey = () => { const d = ist(); return 'ikSim-' + d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); };
  function hasCharts() {
    const f = document.querySelector('iframe[id^="tradingview_"]'); const w = f && f.contentWindow;
    if (!w || !w.chartWidgetCollection) return false;
    const n = {};
    for (const cw of w.chartWidgetCollection.getAll()) {
      try { const d = cw.model().model().mainSeries().symbolInfo().description;
        n[/Call$/.test(d) ? 'CE' : /Put$/.test(d) ? 'PE' : /NIFTY 50/.test(d) ? 'NIFTY' : 'x'] = 1; } catch (e) {}
    }
    return !!(n.NIFTY && n.CE && n.PE);
  }
  setInterval(() => {
    try {
      let L = null; try { L = JSON.parse(localStorage.getItem(LK) || 'null'); } catch (e) {}
      const mine = !L || L.id === me || Date.now() - L.at > 15000;
      if (!mine || !hasCharts()) return;
      localStorage.setItem(LK, JSON.stringify({id: me, at: Date.now()}));
      const S = window.__ikSimState;
      if (window.__ikSim && S && S.key !== dayKey()) { clearInterval(window.__ikSim); window.__ikSim = null; window.__ikSimState = null; }
      if (!window.__ikSim) window.__ikStartSim();
    } catch (e) {}
  }, 3000);
})();
