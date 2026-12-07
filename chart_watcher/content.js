// TrendIkaterr watcher v3: line colour per chart + the live PAPER trades of plans A2, B, A and C.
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

  const box = document.createElement("div");
  box.style.cssText = "position:fixed;right:8px;bottom:8px;z-index:2147483647;padding:8px 12px;border-radius:10px;" +
    "font:12px/1.45 -apple-system,Segoe UI,sans-serif;color:#fff;background:#263238;max-width:560px;" +
    "box-shadow:0 2px 8px rgba(0,0,0,.35);pointer-events:none";
  document.documentElement.appendChild(box);

  function simHtml() {
    let S = null; try { S = JSON.parse(localStorage.getItem(key()) || "null"); } catch (e) {}
    if (!S) return '<span style="color:#ffd54f">Paper sim: not started yet today</span>';
    const books = [["A2", S.A2]];   // only A2 is traded; the sim still keeps A/B/C in its data for comparison
    let h = "";
    for (const [n, bk] of books) {
      if (!bk) continue;
      const closed = (bk.closed || []).reduce((a, t) => a + t.net, 0); let open = 0; const held = [];
      for (const [pn, p] of Object.entries(bk.pos || {})) {
        const px = ((S.trk || {})[pn] || {}).lastPx || p.entry; open += (px - p.entry) * p.qty;
        held.push(`HOLD ${p.qty / 65} lot ${esc(short(pn))} @₹${p.entry} since ${p.t}`);
      }
      const main = n === "A2" || n === "B";
      h += `<div${main ? "" : ' style="opacity:.75"'}><b>${n}${main ? " ★" : ""}</b> ` +
        `<b style="color:${col(closed + open)}">${fmt(closed + open)}</b> ` +
        `<span style="opacity:.8">(${(bk.closed || []).length} done${bk.capHit ? ", stopped for today" : ""})</span>` +
        (held.length ? ` · <span style="color:#81d4fa">${held.join(", ")}</span>` : " · flat") + "</div>";
    }
    const trades = (S.log || []).filter((l) => /\[A2\] (BUY|SELL) /.test(l)).slice(-5);
    h += '<div style="margin-top:4px;border-top:1px solid #455a64;padding-top:4px">' +
      (trades.length ? trades.map((l) => `<div style="color:${/\] BUY /.test(l) ? "#81d4fa" : "#ffcc80"}">${esc(l)}</div>`).join("")
        : '<span style="opacity:.7">No paper trades yet today</span>') + "</div>";
    const age = S.ts ? Math.round((Date.now() - S.ts) / 1000) : null;
    h += `<div style="opacity:.6">${age == null ? "" : age < 30 ? "sim running · updated " + age + "s ago" : '<span style="color:#ff8a80">sim not updating for ' + Math.round(age / 60) + " min</span>"}</div>`;
    return h;
  }

  let botText = "";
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
    const lines = r.panes.map((p) => `${esc(short(p.pane))}: ${dot[p.state] || "⚪"} ${p.state || ""}`).join(" · ");
    box.innerHTML = `<b>TrendIkaterr PAPER</b> · ${r.hovering ? "line paused (mouse on chart)" : lines || "TRENDIKATERR not found"}<br>` + simHtml() +
      `<div style="margin-top:4px;color:${botText ? "#b9f6ca" : "#ffd54f"}">${botText ? esc(botText) : "A2 bot not running on this Mac"}</div>`;
    try { chrome.runtime.sendMessage({...r, sim: simSnapshot(), visible: document.visibilityState, ts: Date.now()},
      (res) => { void chrome.runtime.lastError; botText = res && res.ok ? res.text || "" : ""; }); } catch (e) {}
  }
  setInterval(tick, 2000); tick();
})();
