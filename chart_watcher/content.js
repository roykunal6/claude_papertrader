// TrendIkaterr watcher v3.1: on-chart panel shows ONLY plan A2 (the bot's real trade, stop loss and P&L).
// The paper simulator (sim.js, started by this extension in the tab with the Nifty, Call and Put charts) saves
// its state in this site's storage (key ikSim-YYYY-MM-DD). Every 2 s this script passes the chart colours and
// the sim's A2 book to the bot on this Mac (python run.py a2, http://127.0.0.1:8765 only).
// The extension itself places no orders; the bot copies A2 (paper or live, as set in config.toml).
(() => {
  if (window.__ikWatchV2) return; window.__ikWatchV2 = true;
  const NAME = "TRENDIKATERR";
  function classify(rgb) {
    const m = (rgb || "").match(/\d+/g); if (!m) return null;
    const [r, g, b] = m.map(Number);
    if (b > r + 60 && b > g) return "BULLISH";
    if (r > g + 60 && r > b + 60) return "BEARISH";
    if (g > r + 40 && g > b + 20) return "RECOVERY";
    return null;
  }
  function readChart() {
    const panes = []; let hovering = false;
    for (const f of document.querySelectorAll('iframe[id^="tradingview_"]')) {
      let d; try { d = f.contentDocument; } catch (e) { continue; } if (!d) continue;
      if (f.matches(":hover")) { hovering = true; continue; }
      for (const t of d.querySelectorAll('[class*="title-"]')) {
        if (t.textContent.trim() !== NAME) continue;
        const item = t.closest('[class*="item-"]'), legend = t.closest('[class*="legend-"]');
        const v = item && item.querySelector('[class*="valueValue"]'); if (!v || !legend) continue;
        const colour = getComputedStyle(v).color;
        panes.push({pane: legend.innerText.split("\n")[0].trim(), value: v.textContent.trim(), colour, state: classify(colour)});
      }
    }
    return {panes, hovering};
  }
  const key = () => { const d = new Date(new Date().toLocaleString("en-US", {timeZone: "Asia/Kolkata"}));
    return "ikSim-" + d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0"); };
  const fmt = (v) => (v >= 0 ? "+₹" : "−₹") + Math.abs(Math.round(v)).toLocaleString("en-IN");
  const col = (v) => v >= 0 ? "#69f0ae" : "#ff8a80";
  const esc = (s) => String(s).replace(/[&<>]/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;"}[c]));
  const short = (p) => p.replace(/^NIFTY \d+ \w+ ₹/, "");
  const dot = {BULLISH: "🔵", BEARISH: "🔴", RECOVERY: "🟢"};

  // ---- the A2 panel (bottom right). Shows only plan A2: the bot's real trade when it has one, else the sim's.
  const box = document.createElement("div");
  box.style.cssText = "position:fixed;right:10px;bottom:10px;z-index:2147483647;padding:12px 16px;border-radius:12px;" +
    "font:15px/1.4 -apple-system,Segoe UI,sans-serif;color:#fff;background:#1c262b;width:360px;" +
    "box-shadow:0 4px 14px rgba(0,0,0,.45);pointer-events:none;border:3px solid #455a64";
  document.documentElement.appendChild(box);
  const rs = (v) => "₹" + Number(v).toLocaleString("en-IN", {maximumFractionDigits: 2});
  const chg = (v, side) => { const b = 10, ex = v * 0.0003503, sebi = v * 0.000001;   // same charges as the sim
    return b + ex + sebi + (side === "S" ? v * 0.001 : v * 0.00003) + (b + ex + sebi) * 0.18; };
  const istNow = () => new Date(new Date().toLocaleString("en-US", {timeZone: "Asia/Kolkata"}));
  const hhmm = (ms) => new Date(new Date(ms).toLocaleString("en-US", {timeZone: "Asia/Kolkata"})).toTimeString().slice(0, 5);
  const row = (k, v, extra) => `<div style="display:flex;justify-content:space-between;gap:10px${extra || ""}">` +
    `<span style="opacity:.7">${k}</span><span style="font-weight:600;text-align:right">${v}</span></div>`;
  const niceOpt = (pane) => { const m = String(pane).match(/(\d+) (\w+) ₹?([\d.]+) (Call|Put)$/);
    return m ? `${m[3]} ${m[4] === "Call" ? "CE" : "PE"} · ${m[1]} ${m[2]}` : esc(short(pane)); };
  let lastBot = null, lastBotAt = 0;

  function panelHtml(r, bot) {
    let S = null; try { S = JSON.parse(localStorage.getItem(key()) || "null"); } catch (e) {}
    const A2 = S && S.A2;
    // older bots send only a text line ("A2 bot LIVE · ..."): use it for the badge until they send details
    const botOn = (!!bot && Date.now() - lastBotAt < 15000) || !!botText;
    const b = bot || lastBot;
    const mode = bot ? bot.mode : botText ? (/LIVE/.test(botText) ? "LIVE" : "PAPER") : null;
    // header: mode badge + Nifty line
    const nifty = r.panes.find((p) => /NIFTY 50/.test(p.pane));
    const line = r.hovering ? '<span style="opacity:.7">line paused (mouse on chart)</span>'
      : nifty ? `Nifty ${dot[nifty.state] || "⚪"} <b>${nifty.state || "?"}</b>` : '<span style="color:#ffd54f">Nifty chart not found</span>';
    const badge = mode === "LIVE" ? '<span style="background:#d32f2f;padding:2px 9px;border-radius:6px;font-weight:800">● LIVE</span>'
      : mode === "PAPER" ? '<span style="background:#607d8b;padding:2px 9px;border-radius:6px;font-weight:800">PAPER</span>'
      : '<span style="background:#f9a825;color:#000;padding:2px 9px;border-radius:6px;font-weight:800">BOT OFF</span>';
    let h = `<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">` +
      `<span style="font-size:20px;font-weight:800">A2 ${badge}</span><span>${line}</span></div>`;
    // which trade to show: the bot's (real fills) first, else the sim's open A2 trade
    const bh = botOn && b && b.held && b.held[0];
    const simPos = A2 && Object.entries(A2.pos || {})[0];
    const sp = bh ? (A2 && A2.pos && A2.pos[bh.pane]) : simPos && simPos[1];
    const pane = bh ? bh.pane : simPos && simPos[0];
    let border = "#455a64";
    if (pane) {
      const ltp = (((S && S.trk) || {})[pane] || {}).lastPx;
      const qty = bh ? bh.qty : sp.qty, entry = bh ? bh.entry : sp.entry, lots = bh ? bh.lots : sp.qty / 65;
      const inCh = bh ? bh.entry_charges : chg(entry * qty, "B");
      const pnl = ltp ? (ltp - entry) * qty - inCh - chg(ltp * qty, "S") : null;
      border = pnl == null ? "#455a64" : pnl >= 0 ? "#2e7d32" : "#c62828";
      const isCall = /Call$/.test(pane);
      h += `<div style="font-size:22px;font-weight:800;color:${isCall ? "#64b5f6" : "#ef9a9a"}">BOUGHT ${niceOpt(pane)}</div>`;
      h += `<div style="font-size:30px;font-weight:800;margin:2px 0 6px;color:${pnl == null ? "#fff" : col(pnl)}">` +
        `${pnl == null ? "P&L …" : fmt(pnl)}<span style="font-size:13px;font-weight:400;opacity:.7"> live, after charges</span></div>`;
      h += row("Qty", `${qty} (${lots} lot${lots === 1 ? "" : "s"})`);
      h += row("Bought", `${rs(entry)} at ${(bh ? bh.time : sp.t).slice(0, 5)}`);
      h += row("Now", ltp ? `<span style="font-size:18px">${rs(ltp)}</span>` : "…");
      if (bh && bh.stop) {
        const loss = (bh.stop - entry) * qty - inCh - chg(bh.stop * qty, "S");
        h += row("STOP LOSS", `<span style="font-size:18px;color:#ff8a80">${rs(bh.stop)}</span>`, ";margin-top:4px") +
          row("", `<span style="font-size:12px;font-weight:400;opacity:.75">${bh.stop_at_broker ? "GTT order with INDstocks" : "watched by the bot (no GTT!)"}` +
            ` · if hit ≈ ${fmt(loss)}</span>`);
      } else if (bh) h += row("STOP LOSS", '<span style="color:#ffd54f">none set: check INDstocks</span>', ";margin-top:4px");
      else h += row("Stop", '<span style="opacity:.8">₹8k day cap (sim)</span>', ";margin-top:4px");
      if (sp) {
        const pk = sp.pkp;
        h += row("Profit lock", pk != null && pk >= 10000
          ? `<span style="color:#69f0ae">ON · peak ${fmt(pk)} · sells at ${fmt(pk / 2)}</span>`
          : `arms at +₹10,000${pk != null && pk > 0 ? ` <span style="opacity:.7">(peak ${fmt(pk)})</span>` : ""}`);
        if (sp.ms) { const end = sp.ms + 30 * 60 * 1000;
          h += row("30-min hold", Date.now() < end ? `till ${hhmm(end)}` : "over: exits on opposite signal"); }
        if (bh && sp.qty !== qty) h += `<div style="font-size:11px;opacity:.6;margin-top:2px">Profit lock is the sim's (${sp.qty} qty, ₹50k); the bot sells when the sim sells.</div>`;
      }
      if (!bh && bot) h += `<div style="color:#ffd54f;margin-top:4px">Sim holds this, the bot does NOT.</div>`;
      else if (!bh && botText) h += `<div style="margin-top:4px;color:#b9f6ca;font-weight:600">${esc(botText.replace(/^A2 bot \w+ · /, "Bot: "))}</div>` +
        '<div style="font-size:11px;opacity:.6">Qty/price above are the sim\'s; the bot line is the real trade.</div>';
    } else {
      const t = istNow(), m = t.getHours() * 60 + t.getMinutes();
      const [fh, fm] = ((b && b.first_entry) || "09:45").split(":").map(Number), [lh, lm] = ((b && b.last_entry) || "13:30").split(":").map(Number);
      const traded = (b && b.buys) || (A2 && (A2.closed || []).length);
      let st;
      if (b && b.halted) st = `Done for today: ${esc(b.halted)}`;
      else if (A2 && A2.capHit) st = "Done for today: ₹8k loss cap hit";
      else if (traded) st = "Done for today (1 trade a day)";
      else if (m >= 15 * 60 + 15) st = "Market closed for the bot";
      else if (m < fh * 60 + fm) st = `Waiting · buys from ${(b && b.first_entry) || "09:45"}`;
      else if (m > lh * 60 + lm) st = `No trade today · no buys after ${(b && b.last_entry) || "13:30"}`;
      else st = "FLAT · waiting for a Nifty signal";
      h += `<div style="font-size:22px;font-weight:800">${st}</div>`;
    }
    // day P&L (bot's booked = real money in LIVE) + last exit
    const simDay = A2 ? (A2.closed || []).reduce((a, c) => a + c.net, 0) : 0;
    const day = b ? b.day_net : simDay;
    h += `<div style="margin-top:8px;padding-top:6px;border-top:1px solid #455a64">` +
      row(`Day booked${b ? "" : " (sim)"}`, `<span style="font-size:18px;color:${col(day)}">${fmt(day)}</span>`);
    const last = b && b.last;
    const sl = !last && A2 && (A2.closed || []).slice(-1)[0];
    if (last) h += row("Last exit", `${esc(last.label)} ${rs(last.entry)}→${rs(last.exit)} at ${esc(last.out)} <span style="color:${col(last.net)}">${fmt(last.net)}</span>`) +
      `<div style="font-size:12px;opacity:.7;text-align:right">${esc(last.why)}</div>`;
    else if (sl) h += row("Last exit (sim)", `${niceOpt(sl.pane)} ${rs(sl.entry)}→${rs(sl.exit)} at ${esc(sl.outT)} <span style="color:${col(sl.net)}">${fmt(sl.net)}</span>`) +
      `<div style="font-size:12px;opacity:.7;text-align:right">${esc(sl.why)}</div>`;
    h += "</div>";
    // footer: health
    const age = S && S.ts ? Math.round((Date.now() - S.ts) / 1000) : null;
    const simOk = age != null && age < 30;
    h += `<div style="font-size:11px;margin-top:6px;opacity:.75">` +
      (S ? (simOk ? `sim OK · ${age}s ago` : `<span style="color:#ff8a80">SIM NOT UPDATING${age == null ? "" : " for " + Math.round(age / 60) + " min"}</span>`) : '<span style="color:#ffd54f">sim not started yet today</span>') +
      " · " + (botOn ? "bot connected" + (!bot && botText ? " · " + esc(botText) : "") : lastBot ? (lastBot.running === false ? "bot finished for today" : '<span style="color:#ffd54f">bot not answering</span>') : '<span style="color:#ffd54f">bot not running on this Mac</span>') + "</div>";
    box.style.borderColor = mode === "LIVE" && !pane ? "#d32f2f" : border;
    return h;
  }

  let botText = "", botStatus = null;
  function simSnapshot() {
    let S = null; try { S = JSON.parse(localStorage.getItem(key()) || "null"); } catch (e) {}
    if (!S || !S.A2) return null;
    const a = S.A2;
    return {key: S.key || key(), ts: S.ts || null, capHit: !!a.capHit, watch: !!a.re, nre: a.nre || 0,
      a2: {open: Object.entries(a.pos || {}).map(([pane, p]) => ({pane, t: p.t, ms: p.ms, entry: p.entry, qty: p.qty})),
           closed: (a.closed || []).map((c) => ({pane: c.pane, inT: c.inT, outT: c.outT, entry: c.entry, exit: c.exit, qty: c.qty, net: c.net, why: c.why}))}};
  }
  function tick() {
    const r = readChart();
    try { box.innerHTML = panelHtml(r, botStatus); } catch (e) { box.textContent = "A2 panel error: " + e.message; }
    try { chrome.runtime.sendMessage({...r, sim: simSnapshot(), visible: document.visibilityState, ts: Date.now()},
      (res) => { void chrome.runtime.lastError; botText = res && res.ok ? res.text || "" : "";
        botStatus = res && res.ok && res.bot && res.bot.mode ? res.bot : null;
        if (botStatus) { lastBot = botStatus; lastBotAt = Date.now(); } }); } catch (e) {}
  }
  setInterval(tick, 2000); tick();
})();
