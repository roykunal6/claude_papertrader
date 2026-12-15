"""Plan A2 executor: copies the chart sim's A2 book into paper or live trades. Fake market and broker, no network."""
from datetime import date, datetime

import pytest

from bot.a2_exec import A2Executor
from bot.broker import Fill
from bot.instruments import Contract
from bot.strategy import IST

DAY = date(2026, 12, 7)
CE = Contract("NFO_111", "NIFTY08DEC25750CE", 25750.0, "CE", date(2026, 12, 8), 65)
PE = Contract("NFO_222", "NIFTY08DEC25750PE", 25750.0, "PE", date(2026, 12, 8), 65)
PANE_CE, PANE_PE = "NIFTY 08 Dec ₹25750 Call", "NIFTY 08 Dec ₹25750 Put"


def cfg(**a2):
    base = {"mode": "paper", "lots": 1, "first_entry": "09:45", "last_entry": "13:30", "max_buys_per_day": 3,
            "hard_day_loss": 4000, "sim_day_cap": 8000, "stop_extra_pct": 2.0, "broker_stop": True,
            "silent_exit_min": 10, "max_entry_age_s": 120, "check_every_s": 0}
    base.update(a2)
    return {"a2": base, "paper": {"slippage_pct": 0.0}, "timing": {"square_off": "15:15"},
            "charges": {"brokerage_per_order": 0.0, "exchange_txn_pct": 0.0, "sebi_fee_pct": 0.0,
                        "stt_sell_pct": 0.0, "stamp_buy_pct": 0.0, "gst_pct": 0.0}}


def at(hh, mm, ss=0):
    return datetime(2026, 12, 7, hh, mm, ss, tzinfo=IST)


class Alerts:
    def __init__(self):
        self.sent = []

    def send(self, title, body, speak=None):
        self.sent.append(f"{title}: {body}")


class FakeBroker:
    def __init__(self, cancel_ok=True, funds=None):
        self.calls, self.held, self.cancel_ok, self.funds = [], {}, cancel_ok, funds

    def option_buy_funds(self):
        return self.funds

    def buy(self, c, qty, ltp):
        self.calls.append(("buy", c.symbol, qty))
        self.held[c.symbol] = qty
        return Fill(qty, ltp, "B1")

    def sell(self, c, qty, ltp, get_ltp=None):
        self.calls.append(("sell", c.symbol, qty))
        self.held[c.symbol] = self.held.get(c.symbol, 0) - qty
        return Fill(qty, ltp, "S1")

    def place_stop(self, c, qty, trigger):
        self.calls.append(("stop", c.symbol, qty, trigger))
        return "GTT-1", ""

    def cancel_stop(self, oid):
        self.calls.append(("cancel", oid))
        return self.cancel_ok

    def held_qty(self, c):
        return self.held.get(c.symbol)


def snap(open_=(), closed=(), key="ikSim-2026-12-07"):
    return {"key": key, "ts": 1, "a2": {"open": list(open_), "closed": list(closed)}}


def o(pane=PANE_PE, t="09:48", when=None, entry=200.0, qty=195):
    return {"pane": pane, "t": t, "ms": (when or at(9, 48)).timestamp() * 1000, "entry": entry, "qty": qty}


def make(prices=None, broker=None, tmp_path=None, **a2):
    prices = prices if prices is not None else {"NFO_111": 150.0, "NFO_222": 200.0}
    al, trades = Alerts(), []
    ex = A2Executor(cfg(**a2), [CE, PE], lambda s: prices.get(s), al, log=lambda m: None, broker=broker,
                    record=trades.append, state_path=(tmp_path / "s.json") if tmp_path else None, today=DAY)
    return ex, al, trades, prices


def test_paper_copies_buy_then_sell():
    ex, al, trades, prices = make()
    ex.on_snapshot(snap([o()]), at(9, 48, 3))
    assert len(ex.s.held) == 1 and ex.s.buys == 1
    h = next(iter(ex.s.held.values()))
    assert h.contract == PE and h.qty == 65 and h.entry_price == 200.0
    ex.on_snapshot(snap([o()]), at(9, 48, 5))   # same snapshot again: nothing new
    assert ex.s.buys == 1
    prices["NFO_222"] = 230.0
    ex.on_snapshot(snap([], [{"pane": PANE_PE, "inT": "09:48", "why": "Nifty BUY signal", "net": 5000}]), at(10, 30))
    assert not ex.s.held and len(trades) == 1
    assert trades[0].net_pnl == pytest.approx(30 * 65)
    assert "Nifty BUY signal" in trades[0].exit_reason


def test_no_buy_outside_hours_or_when_stale():
    ex, al, trades, _ = make()
    ex.on_snapshot(snap([o(t="09:30", when=at(9, 30))]), at(9, 30, 2))
    assert not ex.s.held and any("outside buying hours" in a for a in al.sent)
    ex2, al2, _, _ = make()
    ex2.on_snapshot(snap([o(when=at(9, 48))]), at(9, 55))   # sim bought 7 min ago
    assert not ex2.s.held and any("missed" in a for a in al2.sent)


def test_other_days_snapshot_ignored():
    ex, _, _, _ = make()
    ex.on_snapshot(snap([o()], key="ikSim-2026-12-04"), at(9, 48, 3))
    assert not ex.s.held


def test_restart_does_not_buy_twice(tmp_path):
    ex, _, _, _ = make(tmp_path=tmp_path)
    ex.on_snapshot(snap([o()]), at(9, 48, 3))
    ex2, _, trades, _ = make(tmp_path=tmp_path)
    assert len(ex2.s.held) == 1 and ex2.s.buys == 1
    ex2.on_snapshot(snap([o()]), at(9, 49))
    assert ex2.s.buys == 1
    ex2.on_snapshot(snap([]), at(10, 30))
    assert not ex2.s.held and len(trades) == 1


def test_max_buys_and_one_at_a_time():
    ex, al, _, _ = make(max_buys_per_day=2)
    ex.on_snapshot(snap([o(t="09:48"), o(pane=PANE_CE, t="09:48")]), at(9, 48, 3))
    assert len(ex.s.held) == 1   # one trade at a time
    ex.on_snapshot(snap([]), at(10, 0))
    ex.on_snapshot(snap([o(t="10:20", when=at(10, 20))]), at(10, 20, 2))
    ex.on_snapshot(snap([]), at(10, 40))
    ex.on_snapshot(snap([o(t="11:00", when=at(11, 0))]), at(11, 0, 2))
    assert not ex.s.held and any("already 2 buys" in a for a in al.sent)


def test_live_places_stop_at_sim_cap_and_cancels_it_on_sell():
    b = FakeBroker()
    ex, al, trades, prices = make(broker=b)
    ex.on_snapshot(snap([o(entry=200.0, qty=195)]), at(9, 48, 3))
    stop = [c for c in b.calls if c[0] == "stop"][0]
    # sim cap ₹8k on 195 qty = 41.03 pts, 2% further = 41.85 below our 200 fill
    assert stop[2] == 65 and stop[3] == pytest.approx(158.15, abs=0.06)
    ex.on_snapshot(snap([]), at(10, 30))
    assert [c[0] for c in b.calls] == ["buy", "stop", "cancel", "sell"]
    assert len(trades) == 1 and not ex.s.held


def test_live_stop_already_filled_means_no_second_sell():
    b = FakeBroker(cancel_ok=False)
    b.exit_fill = lambda c, known, qty: (158.0, qty)
    ex, al, trades, _ = make(broker=b)
    ex.on_snapshot(snap([o()]), at(9, 48, 3))
    b.held[PE.symbol] = 0          # INDstocks stop filled
    ex.guard(at(10, 0), chart_age_s=1, sim_age_s=1)
    assert "sell" not in [c[0] for c in b.calls]
    assert len(trades) == 1 and "closed outside the bot" in trades[0].exit_reason


def test_live_unknown_position_after_failed_cancel_does_not_sell():
    b = FakeBroker(cancel_ok=False)
    b.held_qty = lambda c: None
    ex, al, trades, _ = make(broker=b)
    ex.on_snapshot(snap([o()]), at(9, 48, 3))
    ex.on_snapshot(snap([]), at(10, 30))
    assert "sell" not in [c[0] for c in b.calls]
    assert ex.s.halted and any("Check INDstocks" in a for a in al.sent)


def test_square_off_hard_loss_and_quiet_chart():
    ex, _, trades, prices = make()
    ex.on_snapshot(snap([o()]), at(9, 48, 3))
    assert ex.guard(at(15, 15), 1, 1) == "stop" and not ex.s.held and "3:15" in trades[-1].exit_reason

    ex, _, trades, prices = make(hard_day_loss=2500)
    ex.on_snapshot(snap([o()]), at(9, 48, 3))
    prices["NFO_222"] = 160.0      # 40 pts x 65 = -2,600 (still above the 158 safety stop)
    ex.guard(at(10, 0), 1, 1)
    assert not ex.s.held and ex.s.halted and "hard day-loss" in trades[-1].exit_reason

    ex, _, trades, _ = make()
    ex.on_snapshot(snap([o()]), at(9, 48, 3))
    ex.guard(at(10, 0), chart_age_s=5, sim_age_s=9 * 60)
    assert ex.s.held
    ex.guard(at(10, 2), chart_age_s=5, sim_age_s=11 * 60)
    assert not ex.s.held and "quiet" in trades[-1].exit_reason


def test_paper_safety_stop_at_sim_cap_level():
    ex, _, trades, prices = make(hard_day_loss=99999)
    ex.on_snapshot(snap([o(entry=200.0, qty=195)]), at(9, 48, 3))
    prices["NFO_222"] = 160.0
    ex.guard(at(10, 0), 1, 1)
    assert ex.s.held
    prices["NFO_222"] = 158.0
    ex.guard(at(10, 1), 1, 1)
    assert not ex.s.held and "safety stop" in trades[-1].exit_reason


def test_day_done_after_trade_without_reentry_and_summary():
    ex, _, trades, prices = make()
    s = snap([o()]); s["watch"] = False
    ex.on_snapshot(s, at(9, 48, 3))
    assert ex.day_done(s, at(9, 50)) == ""          # holding
    prices["NFO_222"] = 210.0
    s = snap([], [{"pane": PANE_PE, "inT": "09:48", "why": "x", "net": 1}]); s["watch"] = True
    ex.on_snapshot(s, at(10, 30))
    assert ex.day_done(s, at(10, 30)) == ""          # profit lock: sim watching for re-entry
    s["watch"] = False
    assert "done" in ex.day_done(s, at(10, 40))
    assert "1 trade(s)" in ex.summary() and "650" in ex.summary()


def test_day_done_cutoffs():
    ex, _, _, _ = make()
    assert ex.day_done(snap([]), at(10, 0)) == ""      # nothing yet, still in hours
    assert "past 13:30" in ex.day_done(None, at(13, 33))
    s = snap([]); s["capHit"] = True
    assert "cap" in ex.day_done(s, at(10, 0))
    old = snap([], [{"pane": PANE_PE, "inT": "09:48"}])   # old extension: no 'watch' field -> wait for 13:30
    assert ex.day_done(old, at(11, 0)) == ""


def test_live_skips_buy_when_funds_short():
    b = FakeBroker(funds=5000.0)
    ex, al, _, _ = make(broker=b, mode="live")
    ex.on_snapshot(snap([o()]), at(9, 48, 3))
    assert not ex.s.held and not b.calls
    assert any("not enough funds" in a for a in al.sent)
    b2 = FakeBroker(funds=50000.0)
    ex2, _, _, _ = make(broker=b2, mode="live")
    ex2.on_snapshot(snap([o()]), at(9, 48, 3))
    assert ex2.s.held and b2.calls[0][0] == "buy"


def test_held_qty_ignores_users_own_margin_row():
    from bot.broker import LiveBroker, security_id

    class C:
        def __init__(self, rows):
            self.rows = rows

        def positions(self):
            return self.rows
    sid = security_id(PE.scrip)
    b = LiveBroker.__new__(LiveBroker)
    b.log = lambda m: None
    b.c = C([{"security_id": sid, "product": "MARGIN", "net_qty": 0},
             {"security_id": sid, "product": "INTRADAY", "net_qty": 65}])
    assert b.held_qty(PE) == 65
    b.c = C([{"security_id": sid, "product": "MARGIN", "net_qty": 0}])
    assert b.held_qty(PE) is None          # only the user's own row: unknown, never "sold"
    b.c = C([{"security_id": sid, "product": "INTRADAY", "net_qty": 0}])
    assert b.held_qty(PE) == 0


def test_no_stop_filled_reading_right_after_buy():
    class B(FakeBroker):
        def held_qty(self, c):
            return 0                         # positions not updated yet
    b = B()
    ex, al, trades, _ = make(broker=b)
    ex.on_snapshot(snap([o()]), at(9, 48, 3))
    ex.guard(at(9, 48, 5), 1, 1)
    assert ex.s.held and not trades and ("cancel", "GTT-1") not in b.calls


def test_open_chrome_only_on_mac(monkeypatch):
    import platform
    import subprocess
    from bot.a2_exec import open_chrome
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append(a[0]))
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    assert open_chrome("https://x", lambda m: None) is False and not calls
    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    assert open_chrome("https://x", lambda m: None) is True
    assert calls == [["open", "-a", "Google Chrome", "https://x"]]


def test_max_lots_from_funds():
    b = FakeBroker(funds=33000.0)
    ex, al, _, _ = make(broker=b, lots="max")     # PE at ₹200, 65/lot -> 13,390 per lot with buffer
    ex.on_snapshot(snap([o()]), at(9, 48, 3))
    h = next(iter(ex.s.held.values()))
    assert h.qty == 130 and ex.s.max_lots == 2    # (33,000 - 5,000) // 13,390 = 2
    b2 = FakeBroker(funds=15000.0)
    ex2, al2, _, _ = make(broker=b2, lots="max")
    ex2.on_snapshot(snap([o()]), at(9, 48, 3))
    assert not ex2.s.held and any("not enough funds" in a for a in al2.sent)
    b3 = FakeBroker(funds=10_000_000.0)
    ex3, _, _, _ = make(broker=b3, lots="max")
    ex3.on_snapshot(snap([o()]), at(9, 48, 3))
    assert next(iter(ex3.s.held.values())).qty == 5 * 65   # max_lots cap


def test_paper_max_is_one_lot():
    ex, _, _, _ = make(lots="max")
    ex.on_snapshot(snap([o()]), at(9, 48, 3))
    assert next(iter(ex.s.held.values())).qty == 65


def test_live_closed_outside_bot_uses_real_fill_price_not_stop():
    # 15 Dec: the bot's lot was sold by hand at ~₹204; the bot booked the stop trigger ₹162 instead
    b = FakeBroker(cancel_ok=False)
    b.sell_order_ids = lambda c: ["OLD1"]
    seen = {}
    def exit_fill(c, known, qty):
        seen["known"], seen["qty"] = known, qty
        return 204.12, qty
    b.exit_fill = exit_fill
    ex, al, trades, _ = make(broker=b)
    ex.on_snapshot(snap([o()]), at(9, 48, 3))
    b.held[PE.symbol] = 0
    ex.guard(at(10, 0), chart_age_s=1, sim_age_s=1)
    assert "sell" not in [c[0] for c in b.calls]
    assert seen == {"known": ["OLD1"], "qty": 65}
    assert trades[0].exit_price == 204.12 and "₹204.12" in trades[0].exit_reason


def test_broker_exit_fill_counts_only_new_sell_fills():
    from bot.broker import LiveBroker
    class C:
        def order_book(self):
            # real INDstocks shape (15 Dec): id, txn_type, status SUCCESS, traded_price as a string
            return [{"id": "OLD1", "security_id": "222", "txn_type": "SELL", "status": "SUCCESS", "traded_qty": 65, "traded_price": "226.35"},
                    {"id": "B2", "security_id": "222", "txn_type": "BUY", "status": "SUCCESS", "traded_qty": 195, "traded_price": "203.93"},
                    {"id": "GTT-1", "security_id": "222", "txn_type": "SELL", "status": "PENDING", "traded_qty": 0, "traded_price": ""},
                    {"id": "H1", "security_id": "222", "txn_type": "SELL", "status": "SUCCESS", "traded_qty": 130, "traded_price": "204.0"},
                    {"id": "H2", "security_id": "222", "txn_type": "SELL", "status": "SUCCESS", "traded_qty": 65, "traded_price": "204.5"},
                    {"id": "X", "security_id": "999", "txn_type": "SELL", "status": "SUCCESS", "traded_qty": 65, "traded_price": "1.0"}]
    b = LiveBroker(C(), {"live": {}}, log=lambda m: None, sleep=lambda s: None)
    assert b.sell_order_ids(PE) == ["OLD1", "GTT-1", "H1", "H2"]
    px, q = b.exit_fill(PE, ["OLD1"], 195)
    assert q == 195 and px == pytest.approx((130 * 204.0 + 65 * 204.5) / 195, abs=0.01)
    assert b.exit_fill(PE, None, 195) == (0.0, 0)


def test_live_zero_position_without_sell_fill_keeps_watching():
    # positions say 0 but the order book shows no new SELL: don't drop the lot, warn once
    b = FakeBroker(cancel_ok=False)
    b.exit_fill = lambda c, known, qty: (0.0, 0)
    ex, al, trades, _ = make(broker=b)
    ex.on_snapshot(snap([o()]), at(9, 48, 3))
    b.held[PE.symbol] = 0
    ex.guard(at(10, 0), chart_age_s=1, sim_age_s=1)
    ex._last_check = -99
    ex.guard(at(10, 1), chart_age_s=1, sim_age_s=1)
    assert not trades and ex.s.held
    assert sum("no sell" in a for a in al.sent) == 1
