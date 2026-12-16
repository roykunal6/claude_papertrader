"""Plan A2 on real (or paper) orders: the bot copies what the A2 paper sim does on your INDstocks chart.

Who decides what:
  * The A2 rules run in the INDstocks Chrome tab (chart_watcher/sim.js, started by the Chrome extension).
    They read the REAL TrendIkaterr indicator, so the rules here are exactly the ones we paper-traded.
  * Every 2 seconds the extension sends the sim's A2 book to this program on your Mac (127.0.0.1 only).
  * When the sim's A2 buys an option, this program buys the same option (lots from [a2] lots).
    When the sim's A2 no longer holds it, this program sells.

Safety that does NOT depend on the chart:
  * Live mode places a stop order with INDstocks right after each buy (a GTT trigger sell at the price where
    A2's day loss cap would hit), so a dead Mac, tab or internet can't leave a trade without a stop.
  * 3:15 square-off by the Mac's own clock, a hard day-loss limit, at most [a2] max_buys_per_day buys,
    buying only 09:45-13:30, and a STOP file kill switch (create a file named STOP in this folder).
  * If the chart goes quiet: alert after a minute, sell after [a2] silent_exit_min minutes.
  * Never buys a position the sim opened more than [a2] max_entry_age_s seconds ago (e.g. after a restart).
"""
from __future__ import annotations

import json
import threading
import time as _time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .alerts import Alerter, contract_label
from .broker import tick
from .chart_watch import pane_contract_key
from .costs import order_charges
from .instruments import Contract
from .strategy import IST, Trade, hhmm

ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------- messages from the extension
class Inbox:
    """Latest message from the Chrome extension (chart readings + the sim's A2 book)."""

    def __init__(self, clock=_time.time):
        self._lock = threading.Lock()
        self._clock = clock
        self.msg: dict | None = None
        self.at: float | None = None
        self.sim_at: float | None = None   # when the sim last saved (its own clock, ms -> s)
        self.status_text = "A2 bot starting"
        self.status: dict = {}   # structured status for the chart panel (see A2Executor.panel_status)

    def put(self, msg: dict) -> None:
        with self._lock:
            self.msg, self.at = msg, self._clock()
            sim = msg.get("sim") or {}
            if sim.get("ts"):
                self.sim_at = float(sim["ts"]) / 1000

    def get(self) -> tuple[dict | None, float | None, float | None]:
        with self._lock:
            return self.msg, self.at, self.sim_at


def start_server(inbox: Inbox, port: int, log=print) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def _reply(self, code: int, body: dict) -> None:
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):  # noqa: N802
            if self.path != "/signal":
                return self._reply(404, {"ok": False})
            try:
                n = int(self.headers.get("Content-Length", 0))
                inbox.put(json.loads(self.rfile.read(min(n, 500_000)) or b"{}"))
            except (ValueError, json.JSONDecodeError):
                return self._reply(400, {"ok": False})
            self._reply(200, {"ok": True, "text": inbox.status_text, "bot": inbox.status})

        def do_GET(self):  # noqa: N802
            self._reply(200, {"ok": True, "text": inbox.status_text, "bot": inbox.status})

        def log_message(self, *args):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    log(f"Listening for the Chrome extension on http://127.0.0.1:{port}")
    return srv


# ---------------------------------------------------------------- the executor
@dataclass
class Held:
    sim_id: str
    pane: str
    contract: Contract
    qty: int
    entry_price: float
    entry_time: str
    entry_charges: float
    stop_order_id: str = ""
    stop_price: float = 0.0
    known_sells: list | None = None   # live: SELL order ids on this option before our buy (to find what closed it)


@dataclass
class DayState:
    day: str
    seen: list[str] = field(default_factory=list)      # sim A2 positions already acted on (bought or skipped)
    buys: int = 0
    held: dict = field(default_factory=dict)          # sim_id -> Held as dict
    closed_net: float = 0.0
    halted: str = ""
    tt_vars: dict = field(default_factory=dict)       # sim_id -> Tradetron variable sent BUY (see bot/tradetron.py)
    max_lots: int = 1                                 # most lots bought in one trade today (scales the hard day-loss)


def sim_id(pane: str, t: str) -> str:
    return f"{pane}|{t}"


class A2Executor:
    """Turns snapshots of the sim's A2 book into buys and sells. Paper or live."""

    def __init__(self, cfg: dict, contracts: list[Contract], quote, alert: Alerter, log=print,
                 broker=None, record=None, state_path: Path | None = None, today: date | None = None, mirror=None):
        self.cfg, self.a = cfg, cfg["a2"]
        self.live = broker is not None
        self.mode = "LIVE" if self.live else "PAPER"
        self.contracts, self.quote, self.alert, self.log = contracts, quote, alert, log
        self.broker = broker
        self._bought_at: dict[str, datetime] = {}
        self.record = record or (lambda t: None)
        self.today = today or datetime.now(IST).date()
        self.state_path = state_path
        self.s = DayState(day=self.today.isoformat())
        self.trades: list[Trade] = []   # this run's closed trades, for the day summary
        self.mirror = mirror            # optional TradetronMirror: copies each buy/sell to Tradetron by webhook
        self._zero_warned: set = set()   # held lots already flagged "positions 0, no sell found"
        self._load()

    # ---- state on disk, so a restart can't buy twice
    def _load(self) -> None:
        if not self.state_path or not self.state_path.exists():
            return
        try:
            d = json.loads(self.state_path.read_text())
        except (ValueError, OSError):
            return
        if d.get("day") != self.s.day:
            return
        self.s = DayState(**{k: d[k] for k in ("day", "seen", "buys", "closed_net", "halted", "tt_vars", "max_lots") if k in d})
        for k, h in (d.get("held") or {}).items():
            c = h.pop("contract")
            c["expiry"] = date.fromisoformat(c["expiry"])
            self.s.held[k] = Held(contract=Contract(**c), **h)
        if self.s.held:
            self.log(f"Restored {len(self.s.held)} open {self.mode.lower()} position(s) from {self.state_path.name}.")

    def save(self) -> None:
        if not self.state_path:
            return
        d = asdict(self.s)
        d["held"] = {}
        for k, h in self.s.held.items():
            hd = asdict(h)
            hd["contract"]["expiry"] = h.contract.expiry.isoformat()
            d["held"][k] = hd
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, indent=1))
        tmp.replace(self.state_path)

    # ---- helpers
    def contract_for(self, pane: str) -> Contract | None:
        key = pane_contract_key(pane)
        if not key:
            return None
        day, mon, strike, typ = key
        for c in self.contracts:
            if (c.opt_type == typ and abs(c.strike - strike) < 0.01 and c.expiry.day == day
                    and c.expiry.strftime("%b").lower() == mon.lower()):
                return c
        return None

    def open_pnl(self) -> float:
        tot = 0.0
        for h in self.s.held.values():
            ltp = self.quote(h.contract.scrip)
            if ltp:
                tot += (ltp - h.entry_price) * h.qty
        return tot

    def halt(self, why: str) -> None:
        if not self.s.halted:
            self.s.halted = why
            self.alert.send("🛑 A2 done for today", f"No more buys today: {why}.", speak="A 2 done for today.")
            self.save()

    # ---- snapshot from the sim
    def on_snapshot(self, sim: dict, now: datetime) -> None:
        """sim = {'key': 'ikSim-YYYY-MM-DD', 'ts': ms, 'a2': {'open': [...], 'closed': [...], 'capHit': bool}}"""
        if not sim or sim.get("key") != f"ikSim-{self.today:%Y-%m-%d}":
            return
        a2 = sim.get("a2") or {}
        opens = {sim_id(o["pane"], o["t"]): o for o in a2.get("open") or [] if o.get("pane") and o.get("t")}
        closed = {sim_id(c["pane"], c["inT"]): c for c in a2.get("closed") or [] if c.get("pane") and c.get("inT")}
        # sells first: anything we hold that the sim no longer holds
        for k in list(self.s.held):
            if k not in opens:
                c = closed.get(k) or {}
                self.sell(k, now, f"A2 sim sold ({c.get('why') or 'no longer holds it'})")
        for k, o in opens.items():
            if k in self.s.seen:
                continue
            self.s.seen.append(k)
            self.save()
            age = (now.timestamp() * 1000 - float(o.get("ms") or 0)) / 1000
            if age > self.a.get("max_entry_age_s", 120):
                self.alert.send("⚠️ A2 buy missed", f"The sim bought {o['pane']} at {o['t']}, {age / 60:.0f} min ago. "
                                "Too late to copy, so the bot is not buying it.")
                continue
            self.buy(k, o, sim_closed_net=sum(float(c.get("net") or 0) for c in closed.values()), now=now)

    def why_not_buy(self, now: datetime) -> str:
        a = self.a
        if self.s.halted:
            return self.s.halted
        if self.s.held:
            return "already holding a trade"
        t = now.time()
        if t < hhmm(a.get("first_entry", "09:45")) or t > (datetime.combine(now.date(), hhmm(a.get("last_entry", "13:30")))
                                                            + timedelta(minutes=1)).time():
            return f"outside buying hours ({a.get('first_entry', '09:45')}-{a.get('last_entry', '13:30')})"
        if self.s.buys >= a.get("max_buys_per_day", 3):
            return f"already {self.s.buys} buys today"
        if self.s.closed_net <= -a.get("hard_day_loss", 4000) * max(1, self.s.max_lots):
            return f"day loss ₹{-self.s.closed_net:,.0f} hit the hard limit"
        return ""

    def lots_for(self, c, ltp: float) -> int:
        """[a2] lots = a number, or "max": as many lots as option-buy funds allow (live), keeping
        [a2] funds_reserve (₹5k) aside for charges, never more than [a2] max_lots (5). Paper "max" = 1 lot."""
        want = self.a.get("lots", 1)
        if str(want).lower() != "max":
            return int(want)
        if not self.live:
            return 1
        try:
            funds = self.broker.option_buy_funds()
        except Exception:  # noqa: BLE001
            funds = None
        if funds is None:
            return 1
        per_lot = ltp * c.lot_size * 1.03   # price + the 1% limit buffer + charges
        n = int((funds - self.a.get("funds_reserve", 5000)) // per_lot)
        return max(0, min(n, int(self.a.get("max_lots", 5))))

    def buy(self, k: str, o: dict, sim_closed_net: float, now: datetime) -> None:
        pane = o["pane"]
        why = self.why_not_buy(now)
        if why:
            self.alert.send("⚠️ A2 buy skipped", f"The sim bought {pane}, the bot did not: {why}.")
            return
        c = self.contract_for(pane)
        if not c:
            self.alert.send("⚠️ A2 buy skipped", f"Couldn't find the contract for '{pane}'. Check the Call/Put charts.")
            return
        ltp = self.quote(c.scrip)
        if not ltp:
            self.alert.send("⚠️ A2 buy skipped", f"No price for {contract_label(c)} from INDstocks.")
            return
        lots = self.lots_for(c, ltp)
        if lots < 1:
            self.alert.send("❌ A2 buy skipped: not enough funds", f"{contract_label(c)}: funds don't cover 1 lot "
                            f"(₹{ltp * c.lot_size:,.0f}) after keeping ₹{self.a.get('funds_reserve', 5000):,.0f} aside.",
                            speak="Not enough funds.")
            return
        qty = lots * c.lot_size
        self.s.max_lots = max(self.s.max_lots, lots)
        known = None
        if self.live:
            try:
                known = self.broker.sell_order_ids(c)
            except Exception:  # noqa: BLE001
                known = None
            try:
                funds = self.broker.option_buy_funds()
            except Exception:  # noqa: BLE001  (can't read funds: let INDstocks decide)
                funds = None
            need = ltp * qty * 1.03  # price + the 1% limit buffer + charges
            if funds is not None and funds < need:
                self.alert.send("❌ LIVE BUY SKIPPED: not enough funds",
                                f"{contract_label(c)} needs about ₹{need:,.0f}; INDstocks shows ₹{funds:,.0f} for option buying. "
                                "Add funds to trade.", speak="Not enough funds.")
                return
            f = self.broker.buy(c, qty, ltp)
            if f.qty <= 0:
                self.alert.send("❌ LIVE BUY FAILED", f"{contract_label(c)}: {f.note}", speak="Live buy failed.")
                return
            if f.note:
                self.alert.send("⚠️ Partial buy", f.note)
            qty, price = f.qty, f.price or ltp
        else:
            price = tick(ltp * (1 + self.cfg["paper"]["slippage_pct"] / 100))
        self.s.buys += 1
        self._bought_at[k] = now
        h = Held(k, pane, c, qty, price, f"{now:%H:%M:%S}", order_charges(price * qty, "BUY", self.cfg["charges"]),
                 known_sells=known)
        self.s.held[k] = h
        self.save()
        # broker-side stop at the price where the sim's ₹8k day cap would hit (a bit lower, so the sim acts first)
        sim_qty, sim_entry = float(o.get("qty") or 0), float(o.get("entry") or 0)
        if sim_qty > 0:
            room = self.a.get("sim_day_cap", 8000) + min(sim_closed_net, 0.0)
            pts = max(room, 0) / sim_qty
            h.stop_price = tick(max(price - pts * (1 + self.a.get("stop_extra_pct", 2.0) / 100), 0.05))
        if self.live and self.a.get("broker_stop", True) and h.stop_price >= 1:
            oid, err = self.broker.place_stop(c, qty, h.stop_price)
            if oid:
                h.stop_order_id = oid
            else:
                self.alert.send("⚠️ Stop order not placed", f"INDstocks didn't accept the stop at ₹{h.stop_price}: {err}. "
                                "The bot still watches the trade.", speak="Stop order failed.")
        if self.mirror:
            var = self.mirror.on_buy(c, qty // c.lot_size, self.today)
            if var:
                self.s.tt_vars[k] = var
        self.save()
        self.alert.send(f"🟢 {self.mode} BUY (A2)",
                        f"{contract_label(c)}: {qty // c.lot_size} lot (qty {qty}) at ₹{price} (₹{price * qty:,.0f})."
                        + (f" Stop with INDstocks at ₹{h.stop_price}." if h.stop_order_id else
                           f" Safety stop ₹{h.stop_price} (watched by the bot)." if h.stop_price else ""),
                        speak=f"{self.mode.lower()} buy. Nifty {c.strike:.0f} {'call' if c.opt_type == 'CE' else 'put'}.")

    def sell(self, k: str, now: datetime, reason: str) -> Trade | None:
        h = self.s.held.get(k)
        if not h:
            return None
        ltp = self.quote(h.contract.scrip) or h.entry_price
        qty = h.qty
        if self.live:
            stop_gone = False
            if h.stop_order_id:
                stop_gone = not self.broker.cancel_stop(h.stop_order_id)   # couldn't cancel: it may have filled
                h.stop_order_id = ""
            left = self.broker.held_qty(h.contract)
            if left == 0 or (stop_gone and left is None):
                # never sell what we may not hold: that would open a short position
                reason = "INDstocks stop order filled (or sold by hand)"
                if left is None:
                    self.alert.send("⚠️ Check INDstocks now", f"{contract_label(h.contract)}: couldn't cancel the stop order "
                                    "or read positions. Not selling, so it can't sell twice. Check the position by hand.",
                                    speak="Check your position by hand.")
                    self.halt("couldn't confirm a position")
                    price = h.stop_price or ltp
                else:
                    # the real price it went at (a stop that fired or a hand sell), not the stop's trigger
                    try:
                        fp, fq = self.broker.exit_fill(h.contract, h.known_sells, qty)
                    except Exception:  # noqa: BLE001
                        fp, fq = 0.0, 0
                    if fp:
                        price = fp
                        reason = f"closed outside the bot at ₹{fp} (INDstocks stop or a hand sell)"
                    else:
                        price = h.stop_price or ltp
                        reason = ("closed outside the bot (INDstocks stop or a hand sell); real price not found, "
                                  f"P&L uses ₹{price}: check INDstocks")
            else:
                qty = min(qty, left) if left and left > 0 else qty
                f = self.broker.sell(h.contract, qty, ltp, get_ltp=lambda: self.quote(h.contract.scrip))
                if f.qty < qty:
                    self.alert.send("❌ SELL BY HAND NOW", f"{contract_label(h.contract)}: only {f.qty} of {qty} sold. "
                                    f"{f.note} Open INDstocks and sell the rest.", speak="Sell by hand now.")
                    self.halt("a sell didn't go through")
                    if f.qty == 0:
                        return None
                    qty = f.qty
                price = f.price or ltp
        else:
            price = tick(ltp * (1 - self.cfg["paper"]["slippage_pct"] / 100))
        h_left = h.qty - qty
        if h_left > 0:
            h.qty = h_left
        else:
            self.s.held.pop(k, None)
            if self.mirror and k in self.s.tt_vars:
                self.mirror.on_sell(self.s.tt_vars.pop(k))
        charges = round(h.entry_charges * qty / (qty + max(h_left, 0)) + order_charges(price * qty, "SELL", self.cfg["charges"]), 2)
        gross = round((price - h.entry_price) * qty, 2)
        t = Trade(date=self.today.isoformat(), symbol=h.contract.symbol, opt_type=h.contract.opt_type,
                  strike=h.contract.strike, qty=qty, entry_time=h.entry_time, entry_price=h.entry_price,
                  exit_time=f"{now:%H:%M:%S}", exit_price=price, exit_reason=reason, gross_pnl=gross,
                  charges=charges, net_pnl=round(gross - charges, 2), entry_reason="A2 (copied from the chart sim)")
        self.s.closed_net += t.net_pnl
        self.trades.append(t)
        self.save()
        self.record(t)
        self.alert.send(f"🔴 {self.mode} SELL (A2)", f"{contract_label(h.contract)} qty {qty} at ₹{price} ({reason}). "
                        f"P&L ₹{t.net_pnl:,.0f} after charges. Day so far ₹{self.s.closed_net:,.0f}.",
                        speak=f"{self.mode.lower()} sell.")
        if self.s.closed_net <= -self.a.get("hard_day_loss", 4000) * max(1, self.s.max_lots):
            self.halt(f"day loss ₹{-self.s.closed_net:,.0f} hit the hard limit")
        return t

    def sell_all(self, now: datetime, reason: str) -> None:
        for k in list(self.s.held):
            self.sell(k, now, reason)

    # ---- what the chart panel shows (the bot's real numbers: fills, qty, stop with INDstocks)
    def panel_status(self, running: bool = True) -> dict:
        held = []
        for h in self.s.held.values():
            c = h.contract
            held.append({"pane": h.pane, "label": contract_label(c), "strike": c.strike, "type": c.opt_type,
                         "expiry": c.expiry.isoformat(), "qty": h.qty, "lots": h.qty // max(c.lot_size, 1),
                         "entry": h.entry_price, "time": h.entry_time, "entry_charges": h.entry_charges,
                         "stop": h.stop_price, "stop_at_broker": bool(h.stop_order_id)})
        last = None
        if self.trades:
            t = self.trades[-1]
            last = {"label": f"NIFTY {t.strike:.0f} {t.opt_type}", "qty": t.qty, "entry": t.entry_price,
                    "exit": t.exit_price, "in": t.entry_time[:5], "out": t.exit_time[:5], "why": t.exit_reason,
                    "net": t.net_pnl}
        return {"mode": self.mode, "running": running, "held": held, "day_net": round(self.s.closed_net, 2),
                "buys": self.s.buys, "max_buys": self.a.get("max_buys_per_day", 3), "halted": self.s.halted,
                "first_entry": self.a.get("first_entry", "09:45"), "last_entry": self.a.get("last_entry", "13:30"),
                "last": last}

    # ---- is A2 finished for today?
    def day_done(self, sim: dict | None, now: datetime) -> str:
        """'' while A2 may still trade today, else why it's finished. Only when the bot holds nothing."""
        if self.s.held:
            return ""
        if self.s.halted:
            return self.s.halted
        if self.s.buys >= self.a.get("max_buys_per_day", 3):
            return f"{self.s.buys} buys done (the most A2 takes)"
        last = (datetime.combine(now.date(), hhmm(self.a.get("last_entry", "13:30"))) + timedelta(minutes=2)).time()
        if now.time() > last:
            return f"past {self.a.get('last_entry', '13:30')}, no new buys allowed"
        if not sim or sim.get("key") != f"ikSim-{self.today:%Y-%m-%d}":
            return ""
        a2 = sim.get("a2") or {}
        if a2.get("open"):
            return ""
        if sim.get("capHit"):
            return "A2's daily loss cap was hit"
        # A2 takes one trade a day; after it, only a re-entry after a profit lock (the sim says when it's watching)
        if a2.get("closed") and "watch" in sim and not sim["watch"]:
            return "A2's trade for today is done (no re-entry pending)"
        return ""

    def summary(self) -> str:
        if not self.trades:
            return f"{self.mode}: no A2 trades today."
        lines = [f"{t.entry_time[:5]}→{t.exit_time[:5]} {t.symbol} x{t.qty}: {t.entry_price}→{t.exit_price}, "
                 f"₹{t.net_pnl:,.0f} ({t.exit_reason})" for t in self.trades]
        return f"{self.mode}: {len(self.trades)} trade(s), day ₹{self.s.closed_net:,.0f} after charges.\n" + "\n".join(lines)

    # ---- checks that don't need the chart (called about once a second)
    def guard(self, now: datetime, chart_age_s: float | None, sim_age_s: float | None) -> str | None:
        """Returns 'stop' when the day is over for the bot."""
        a = self.a
        if (ROOT / "STOP").exists():
            self.sell_all(now, "you asked it to stop (STOP file)")
            self.halt("STOP file found")
            return "stop"
        if now.time() >= hhmm(self.cfg["timing"]["square_off"]):
            self.sell_all(now, "3:15 PM square-off")
            return "stop"
        if self.s.held and _time.monotonic() - getattr(self, "_last_check", -99) >= a.get("check_every_s", 5):
            self._last_check = _time.monotonic()
            if self.live:
                for k, h in list(self.s.held.items()):
                    if k in self._bought_at and (now - self._bought_at[k]).total_seconds() < self.a.get("position_grace_s", 30):
                        continue   # INDstocks' positions can lag a fresh buy: don't read a 0 as "stop filled"
                    left = self.broker.held_qty(h.contract)
                    if left == 0:
                        # only believe "gone" when the order book shows a new SELL fill on this option
                        # (positions can lag or label the bot's lot oddly; never drop a lot we may still hold)
                        try:
                            _, fq = self.broker.exit_fill(h.contract, h.known_sells, h.qty)
                        except Exception:  # noqa: BLE001
                            fq = 0
                        if fq > 0:
                            self.sell(k, now, "INDstocks stop order filled (or sold by hand)")
                        elif k not in self._zero_warned:
                            self._zero_warned.add(k)
                            self.alert.send("⚠️ Check INDstocks", f"{contract_label(h.contract)}: positions show 0 but the "
                                            "order book shows no sell. The bot keeps watching it as held.",
                                            speak="Check your position.")
            for k, h in list(self.s.held.items()):   # paper, or live without an INDstocks stop: the bot is the stop
                if not h.stop_order_id and h.stop_price:
                    ltp = self.quote(h.contract.scrip)
                    if ltp and ltp <= h.stop_price:
                        self.sell(k, now, f"safety stop ₹{h.stop_price} (A2's ₹8k cap level)")
            if self.s.held and self.s.closed_net + self.open_pnl() <= -a.get("hard_day_loss", 4000) * max(1, self.s.max_lots):
                self.sell_all(now, "hard day-loss limit")
                self.halt("hard day-loss limit")
            quiet = sim_age_s if sim_age_s is not None else chart_age_s
            if self.s.held and (quiet is None or quiet > a.get("silent_exit_min", 10) * 60):
                self.sell_all(now, f"chart quiet for over {a.get('silent_exit_min', 10)} min")
        return None


CHROME_URL = "https://www.indstocks.com/app/flash/nifty-50"


def open_chrome(url: str, log) -> bool:
    """Mac only: open the INDstocks flash page in Chrome when no tab is talking to the bot yet.
    The page restores your last chart layout (Nifty + Call + Put); the extension then starts the sim."""
    import platform
    import subprocess
    if platform.system() != "Darwin":
        return False
    try:
        subprocess.run(["open", "-a", "Google Chrome", url], check=True, timeout=20)
        log(f"No INDstocks tab was talking to the bot, so I opened {url} in Chrome.")
        return True
    except Exception as e:  # noqa: BLE001
        log(f"Couldn't open Chrome: {e}")
        return False


# ---------------------------------------------------------------- the day's loop
def run_a2(cfg: dict, live: bool) -> None:
    from .broker import LiveBroker
    from .indstocks import ApiError, IndstocksClient, generate_token_from_totp
    from .live import Journal, append_trade
    from .market import load_contracts

    a = cfg["a2"]
    today = datetime.now(IST).date()
    log = Journal(today)
    log("=" * 70)
    log(f"Plan A2 bot for {today} in {'LIVE (REAL MONEY)' if live else 'PAPER'} mode, {a.get('lots', 1)} lot(s).")
    inbox = Inbox()
    try:
        start_server(inbox, int(a.get("port", 8765)), log)
    except OSError:
        log(f"Port {a.get('port', 8765)} is busy: another A2 bot (or `run.py watch`) is already running. Not starting a second one.")
        return
    alert = Alerter(cfg, log)

    client = IndstocksClient.from_env(cfg["api"]["base_url"])

    def relogin() -> bool:
        try:
            client.session.headers["Authorization"] = generate_token_from_totp(cfg["api"]["base_url"])
            log("Logged in to INDstocks again (TOTP).")
            return True
        except ApiError as e:
            log(f"Re-login failed: {e}")
            return False

    try:
        client.profile()
    except ApiError as e:
        if "token rejected" in str(e) and relogin():
            client.profile()
        else:
            alert.send("❌ A2 bot can't log in", f"{e}", speak="Bot cannot log in.")
            raise
    contracts = load_contracts(client, cfg, log)
    log(f"Loaded {len(contracts)} Nifty option contracts.")

    def quote(scrip: str) -> float | None:
        for _ in range(2):
            try:
                return client.ltp([scrip]).get(scrip)
            except ApiError as e:
                log(f"Price problem: {e}")
                if "token rejected" not in str(e) or not relogin():
                    return None
        return None

    broker = None
    if live:
        broker = LiveBroker(client, cfg, log)
        funds = broker.option_buy_funds()
        log(f"Funds for option buying: ₹{funds:,.0f}" if funds is not None else "Couldn't read funds.")
    from .tradetron import TradetronMirror
    mirror = TradetronMirror(cfg, contracts, lambda: quote(cfg["api"]["index_scrip"]), alert, log)
    if (cfg.get("tradetron") or {}).get("enabled") and not mirror.token:
        log("Tradetron is enabled in config.toml but TT_SIGNAL_TOKEN is missing from .env: not sending to Tradetron.")
    elif mirror.on:
        log("Tradetron: every A2 buy/sell is also sent to the Tradetron strategy by webhook.")
    ex = A2Executor(cfg, contracts, quote, alert, log, broker=broker,
                    record=lambda t: append_trade(t, "a2-live" if live else "a2-paper"),
                    state_path=ROOT / f"logs/a2-state-{today:%Y-%m-%d}{'-live' if live else ''}.json", today=today,
                    mirror=mirror if mirror.on else None)
    alert.send(f"✅ A2 bot running ({ex.mode})",
               f"Copies the A2 sim from your INDstocks Chrome tab, {a.get('lots', 1)} lot. Keep Chrome open on the "
               "INDstocks flash page with the Nifty, Call and Put charts.")
    open_t, warn_t = hhmm("09:05"), hhmm("09:17")
    square = hhmm(cfg["timing"]["square_off"])
    last_warn, last_snap_ts, connected = 0.0, None, False
    started, chrome_opened = _time.time(), False
    while True:
        now = datetime.now(IST)
        msg, at, sim_at = inbox.get()
        t = _time.time()
        chart_age = None if at is None else t - at
        sim_age = None if sim_at is None else t - sim_at
        if not connected and not chrome_opened and _time.time() - started > a.get("open_chrome_after_s", 45):
            chrome_opened = True
            open_chrome(a.get("chrome_url", CHROME_URL), log)
        if msg and not connected:
            connected = True
            alert.send("👀 Chrome connected", f"Charts seen: {', '.join(p.get('pane', '?') for p in msg.get('panes') or []) or 'none yet'}.")
        try:
            if ex.guard(now, chart_age, sim_age) == "stop":
                break
            why_done = ex.day_done(msg.get("sim") if msg else None, now)
            if why_done:
                log(f"A2 is done for today: {why_done}. Stopping the bot.")
                break
        except Exception as e:  # noqa: BLE001  (a network hiccup must not stop the safety checks)
            log(f"Safety check problem: {e.__class__.__name__}: {e}")
        if msg and msg.get("sim") and msg["sim"].get("ts") != last_snap_ts:
            last_snap_ts = msg["sim"].get("ts")
            try:
                ex.on_snapshot(msg["sim"], now)
            except Exception as e:  # noqa: BLE001  (never let one bad message stop the bot)
                log(f"Problem handling the sim's message: {e.__class__.__name__}: {e}")
        # ---- warnings: chart missing (e.g. INDstocks asking for MPIN) or the sim not updating
        problem = ""
        if open_t <= now.time() < square:
            if chart_age is None or chart_age > 60:
                problem = ("I can't hear from Chrome. Open indstocks.com/app/flash (enter your MPIN if it asks), "
                           "with the Nifty, Call and Put charts.")
            elif now.time() >= warn_t and (sim_age is None or sim_age > 60):
                problem = "The A2 sim isn't updating. Check that the INDstocks tab shows the Nifty, Call and Put charts and is visible."
        if problem and t - last_warn > 300:
            last_warn = t
            alert.send("⚠️ A2 can't see the chart", problem, speak="Check the INDstocks chart.")
        held = "; ".join(f"holding {contract_label(h.contract)} x{h.qty} @₹{h.entry_price}" for h in ex.s.held.values())
        inbox.status_text = (f"A2 bot {ex.mode} · " + (held or "flat") + f" · day ₹{ex.s.closed_net:,.0f}"
                             + (f" · {ex.s.halted}" if ex.s.halted else ""))
        inbox.status = ex.panel_status()
        _time.sleep(1)
    inbox.status_text = f"A2 bot finished for today ({ex.mode}) · day ₹{ex.s.closed_net:,.0f}"
    inbox.status = ex.panel_status(running=False)
    alert.send("🏁 A2 day over", ex.summary())
    log("Bot stopped for today. It starts again tomorrow at 09:00 (if auto-start is installed).")
