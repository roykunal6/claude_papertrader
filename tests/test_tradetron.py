"""A2 bot -> Tradetron webhook mirror. No network: the post function is faked."""
from datetime import date

from bot.instruments import Contract
from bot.tradetron import TradetronMirror, strike_offset, variable_for
from tests.test_a2_exec import CE, PE, PANE_CE, PANE_PE, Alerts, at, cfg, o, snap
from bot.a2_exec import A2Executor

DAY = date(2026, 12, 7)
NEXT_CE = Contract("NFO_333", "NIFTY15DEC25750CE", 25750.0, "CE", date(2026, 12, 15), 65)


def mirror(spot=25790.0, contracts=(CE, PE, NEXT_CE), enabled=True, token="tok"):
    sent, al = [], Alerts()
    m = TradetronMirror({"tradetron": {"enabled": enabled}}, list(contracts), lambda: spot, al,
                        log=lambda m: None, token=token, post=lambda b: sent.append(b) or "ok", background=False)
    return m, sent, al


def test_offsets_and_names():
    assert strike_offset(25700, 25790) == -2
    assert strike_offset(25850, 25810) == 1
    assert variable_for("CE", -2) == "NIFTY50_CE_ATMM2"
    assert variable_for("PE", 0) == "NIFTY50_PE_ATM"
    assert variable_for("PE", 1) == "NIFTY50_PE_ATMP1"


def test_buy_sends_qty_then_signal_and_exit():
    m, sent, _ = mirror(spot=25790.0)
    assert m.on_buy(CE, 2, DAY) == "NIFTY50_CE_ATMM1"
    assert sent[0] == {"auth-token": "tok", "key": "NIFTY50_CE_ATMM1_qm", "value": "1",
                       "key1": "NIFTY50_CE_ATMM1_qty", "value1": "130", "key2": "NIFTY50_CE_ATMM1", "value2": "BUY"}
    m.on_sell("NIFTY50_CE_ATMM1")
    assert sent[1] == {"auth-token": "tok", "key": "NIFTY50_CE_ATMM1", "value": "BUY EXIT"}


def test_skips_far_strike_next_week_or_off():
    m, sent, al = mirror(spot=26000.0)
    assert m.on_buy(CE, 1, DAY) == "" and not sent and "only has ATM±2" in al.sent[-1]
    m, sent, al = mirror()
    assert m.on_buy(NEXT_CE, 1, DAY) == "" and not sent and "current-week" in al.sent[-1]
    m, sent, _ = mirror(token="")
    assert not m.on and m.on_buy(CE, 1, DAY) == ""


def test_failed_post_alerts():
    al = Alerts()

    def boom(b):
        raise OSError("down")
    m = TradetronMirror({"tradetron": {"enabled": True}}, [CE], lambda: 25750.0, al, log=lambda m: None,
                        token="t", post=boom, background=False)
    m.on_buy(CE, 1, DAY)
    assert "Tradetron signal failed" in al.sent[-1]


def test_a2_bot_mirrors_buy_and_sell(tmp_path):
    m, sent, _ = mirror(spot=25750.0)
    al = Alerts()
    prices = {"NFO_111": 150.0, "NFO_222": 200.0}
    ex = A2Executor(cfg(), [CE, PE], lambda s: prices.get(s), al, log=lambda m: None, record=lambda t: None,
                    state_path=tmp_path / "s.json", today=DAY, mirror=m)
    ex.on_snapshot(snap([o()]), at(9, 48, 5))
    assert sent[-1]["value2"] == "BUY" and sent[-1]["key2"] == "NIFTY50_PE_ATM"
    # restart keeps the variable, so the exit still reaches Tradetron
    ex2 = A2Executor(cfg(), [CE, PE], lambda s: prices.get(s), al, log=lambda m: None, record=lambda t: None,
                     state_path=tmp_path / "s.json", today=DAY, mirror=m)
    ex2.on_snapshot(snap([], [{"pane": PANE_PE, "inT": "09:48", "why": "opposite signal"}]), at(10, 30))
    assert sent[-1] == {"auth-token": "tok", "key": "NIFTY50_PE_ATM", "value": "BUY EXIT"}
    assert not ex2.s.tt_vars
