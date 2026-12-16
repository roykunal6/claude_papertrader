// Optional: passes chart readings to the Python bot on this Mac if it is running. Nothing leaves your computer.
chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  fetch("http://127.0.0.1:8765/signal", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(msg)})
    .then((r) => r.json()).then((j) => reply({ok: true, text: j.text, bot: j.bot || null}))
    .catch(() => reply({ok: false}));
  return true;
});
