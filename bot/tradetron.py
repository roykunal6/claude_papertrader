"""Copy A2's buys and sells to a Tradetron "Signal Bridge" strategy by webhook.

Who decides what:
  * The A2 rules still run in the INDstocks Chrome tab on the REAL TrendIkaterr lines (chart_watcher/sim.js).
  * When the A2 bot (bot/a2_exec.py) buys, this sends Tradetron "BUY" for the matching option, and
    "BUY EXIT" when it sells. Tradetron only places the order; it makes no trading decision of its own.
  * Whether Tradetron places a real order depends on how the strategy is DEPLOYED on Tradetron:
    Live Offline = no orders (paper), Live Auto with your broker = real orders. This file can't change that.

The Tradetron strategy (template 999707746, "A2 Exec Bridge (real lines)") holds 10 option rules:
NIFTY50_<CE|PE>_<ATMM2|ATMM1|ATM|ATMP1|ATMP2>, Current Week. Tradetron picks the strike from Nifty spot
when the BUY arrives, so we send the rule whose offset matches the chart's strike (e.g. a 25700 Call with
Nifty at 25790 -> ATM 25800 -> 2 strikes below -> NIFTY50_CE_ATMM2).

The webhook token is a password: it lives only in .env as TT_SIGNAL_TOKEN, never in git.
"""
from __future__ import annotations

import json
import os
import threading
import urllib.error
import urllib.request
from datetime import date

from .instruments import Contract

WEBHOOK_URL = "https://api.tradetron.tech/api?"


def strike_offset(strike: float, spot: float, step: int = 50) -> int:
    """How many strikes the chart's strike is above (+) or below (-) the ATM strike for this spot."""
    atm = round(spot / step) * step
    return int(round((strike - atm) / step))


def variable_for(opt_type: str, offset: int) -> str:
    tail = "ATM" if offset == 0 else (f"ATMP{offset}" if offset > 0 else f"ATMM{-offset}")
    return f"NIFTY50_{opt_type}_{tail}"


def is_current_week(c: Contract, contracts: list[Contract], today: date) -> bool:
    """Tradetron's rules use the Current Week expiry. True if the chart's contract is that expiry."""
    live = sorted({x.expiry for x in contracts if x.expiry >= today})
    return bool(live) and c.expiry == live[0]


class TradetronMirror:
    def __init__(self, cfg: dict, contracts: list[Contract], spot, alert, log=print, token: str | None = None,
                 post=None, background: bool = True):
        self.t = cfg.get("tradetron") or {}
        self.token = (token if token is not None else os.environ.get("TT_SIGNAL_TOKEN", "")).strip()
        self.contracts, self.spot, self.alert, self.log = contracts, spot, alert, log
        self.max_off = int(self.t.get("max_offset", 2))
        self.step = int(self.t.get("strike_step", 50))
        self._post = post or self._http_post
        self.background = background

    @property
    def on(self) -> bool:
        return bool(self.t.get("enabled")) and bool(self.token)

    # ---- sending
    def _http_post(self, body: dict) -> str:
        req = urllib.request.Request(WEBHOOK_URL, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.read(2000).decode(errors="replace")

    def _send(self, pairs: list[tuple[str, str]], what: str) -> None:
        body = {"auth-token": self.token}
        for i, (k, v) in enumerate(pairs):
            n = "" if i == 0 else str(i)
            body[f"key{n}"], body[f"value{n}"] = k, v

        def go():
            err = ""
            for _ in range(3):
                try:
                    reply = self._post(body)
                    self.log(f"Tradetron: sent {what}. Reply: {reply[:200]}")
                    return
                except (urllib.error.URLError, OSError, ValueError) as e:
                    err = f"{e.__class__.__name__}: {e}"
            self.alert.send("⚠️ Tradetron signal failed", f"Couldn't send {what}: {err}. Check Tradetron by hand.",
                            speak="Tradetron signal failed.")

        if self.background:
            threading.Thread(target=go, daemon=True).start()
        else:
            go()

    # ---- called by the A2 bot
    def on_buy(self, c: Contract, lots: int, today: date) -> str:
        """Send BUY for the rule matching contract c. Returns the variable used ('' if nothing was sent)."""
        if not self.on:
            return ""
        if not is_current_week(c, self.contracts, today):
            self.alert.send("⚠️ Tradetron not sent", f"{c.symbol} isn't the current-week expiry (expiry day?). "
                            "Tradetron's rules only trade the current week, so it's skipped today.")
            return ""
        spot = self.spot()
        if not spot:
            self.alert.send("⚠️ Tradetron not sent", "No Nifty price to work out the strike.")
            return ""
        off = strike_offset(c.strike, spot, self.step)
        if abs(off) > self.max_off:
            self.alert.send("⚠️ Tradetron not sent", f"{c.symbol} is {off:+d} strikes from ATM (Nifty {spot:.0f}); "
                            f"the Tradetron strategy only has ATM±{self.max_off}.")
            return ""
        var = variable_for(c.opt_type, off)
        self._send([(f"{var}_qm", "1"), (f"{var}_qty", str(int(lots) * c.lot_size)), (var, "BUY")],
                   f"BUY {var} ({lots} lot, chart {c.symbol}, Nifty {spot:.0f})")
        return var

    def on_sell(self, var: str) -> None:
        if self.on and var:
            self._send([(var, "BUY EXIT")], f"BUY EXIT {var}")
