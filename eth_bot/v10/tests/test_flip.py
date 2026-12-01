import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bot  # noqa: E402
import config as C  # noqa: E402
import storage  # noqa: E402
import strategy as S  # noqa: E402


def df_of(rows):
    idx = pd.date_range("2026-01-01", periods=len(rows), freq="h", tz="UTC")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx).assign(volume=1.0)


def trade(tf="15m", d=-1, entry=100.0, stop=105.0, tp=90.0, tid=7):
    return {"id": tid, "dir": d, "entry": entry, "stop": stop, "tp": tp, "structure": None,
            "tf": tf, "kind": "pin", "created": "2026-01-01T00:00:00+00:00"}


def pin_setup():
    rows = [(110 - k, 111 - k, 109 - k, 109.5 - k) for k in range(10)]
    rows.append((100.2, 100.6, 96.5, 100.4))
    zones = [{"id": 1, "type": "S", "low": 97, "high": 99}, {"id": 2, "type": "R", "low": 120, "high": 121}]
    return df_of(rows), zones


def signal_15m():
    df = pd.read_csv(Path(__file__).parent / "fixtures" / "eth15m_signal.csv")
    df.index = pd.to_datetime(df.pop("time"), utc=True)
    return df


def conflict_state():
    df, zones = pin_setup()
    st = {"pending": [], "active": [trade()], "next_id": 10}
    ev = S.process_1h(df, zones, st)
    return df, st, ev


# --- 15m при открытой 1H ---

def test_15m_signal_is_skipped_when_1h_is_open_either_direction():
    df = signal_15m()
    base = [e for e in S.process_15m(df, {"pending": [], "active": []}) if e.kind == "entry"]
    assert base, "в фикстуре должен быть 15m-вход"
    for d in (1, -1):
        st = {"pending": [], "active": [trade(tf="1h", d=d, entry=2400, stop=2300 if d > 0 else 2500,
                                              tp=2600 if d > 0 else 2200)]}
        ev = S.process_15m(df, st)
        assert [e.kind for e in ev] == ["skip"]
        assert "ВХОД ПРОПУЩЕН" in ev[0].text and "1H" in ev[0].text
        assert len(st["active"]) == 1 and st["pending"] == []


def test_15m_signal_is_skipped_when_1h_order_is_pending():
    df = signal_15m()
    pend = dict(trade(tf="1h", d=1, entry=1000, stop=900, tp=1200), trigger="below", checked_next=True)
    st = {"pending": [pend], "active": []}
    ev = S.process_15m(df, st)
    assert [e.kind for e in ev] == ["skip"] and st["pending"] == [pend]


# --- 1H при открытой 15m ---

def test_1h_same_direction_as_15m_is_skipped():
    df, zones = pin_setup()
    st = {"pending": [], "active": [trade(d=1, entry=100, stop=95, tp=110)]}
    ev = S.process_1h(df, zones, st)
    assert [e.kind for e in ev] == ["skip"] and "ВХОД ПРОПУЩЕН" in ev[0].text
    assert len(st["active"]) == 1


def test_1h_opposite_to_15m_asks_with_three_buttons():
    _, st, ev = conflict_state()
    assert [e.kind for e in ev] == ["conflict"]
    assert "ПРОТИВОПОЛОЖНОЕ НАПРАВЛЕНИЕ" in ev[0].text
    assert [b[0] for b in ev[0].buttons] == ["Закрыть сделку", "Закрыть/открыть", "Пропустить"]
    pid = st["proposals"][0]["pid"]
    assert [b[1] for b in ev[0].buttons] == [f"cf:{pid}:close", f"cf:{pid}:flip", f"cf:{pid}:skip"]
    assert len(st["active"]) == 1 and st["active"][0]["tf"] == "15m"


def test_decision_close_closes_15m_and_does_not_open_1h():
    df, st, _ = conflict_state()
    pid = st["proposals"][0]["pid"]
    now = df.index[-1] + pd.Timedelta(minutes=70)
    answer, ev = S.resolve_flip(st, pid, "close", 99.0, now)
    assert [e.kind for e in ev] == ["decision", "exit"]
    assert "ЗАКРЫТЬ СДЕЛКУ" in ev[0].text and "1H не открыт" in ev[0].text
    assert "+0.2R" in ev[1].text and ev[1].key
    assert st["active"] == [] and st["pending"] == [] and st["proposals"] == []


def test_decision_flip_closes_15m_and_opens_1h():
    df, st, _ = conflict_state()
    pr = st["proposals"][0]
    now = df.index[-1] + pd.Timedelta(minutes=70, seconds=20)
    answer, ev = S.resolve_flip(st, pr["pid"], "flip", 101.0, now)
    assert [e.kind for e in ev] == ["decision", "exit", "entry"]
    assert "ЗАКРЫТЬ/ОТКРЫТЬ" in ev[0].text
    if pr["entry_type"] == "close":
        [a] = st["active"]
        assert a["tf"] == "1h" and a["dir"] == 1 and a["entry"] == 101.0
        assert pd.Timestamp(a["armed"]) == now.ceil("1min")
        assert pd.Timestamp(a["created"]) == now.floor("1h")
    else:
        [o] = st["pending"]
        assert o["tf"] == "1h" and o["dir"] == 1 and st["active"] == []


def test_decision_flip_does_not_open_when_price_is_beyond_stop():
    df, st, _ = conflict_state()
    pr = st["proposals"][0]
    answer, ev = S.resolve_flip(st, pr["pid"], "flip", pr["stop"] - 1, df.index[-1] + pd.Timedelta(minutes=70))
    assert [e.kind for e in ev] == ["decision", "exit"]
    assert "НЕ" in ev[0].text and st["active"] == [] and st["pending"] == []


def test_decision_skip_keeps_15m():
    df, st, _ = conflict_state()
    pid = st["proposals"][0]["pid"]
    answer, ev = S.resolve_flip(st, pid, "skip", None, df.index[-1] + pd.Timedelta(minutes=70))
    assert [e.kind for e in ev] == ["decision"] and "ПРОПУСТИТЬ" in ev[0].text
    assert len(st["active"]) == 1 and st["active"][0]["tf"] == "15m" and st["proposals"] == []


def test_second_press_and_unknown_proposal_do_nothing():
    df, st, _ = conflict_state()
    pid = st["proposals"][0]["pid"]
    now = df.index[-1] + pd.Timedelta(minutes=70)
    S.resolve_flip(st, pid, "skip", None, now)
    answer, ev = S.resolve_flip(st, pid, "close", 99.0, now)
    assert ev == [] and "устарело" in answer and len(st["active"]) == 1


def test_late_press_after_expiry_changes_nothing():
    df, st, _ = conflict_state()
    pid = st["proposals"][0]["pid"]
    late = df.index[-1] + (2 + C.FLIP_DECISION_CANDLES_1H) * pd.Timedelta(hours=1)
    answer, ev = S.resolve_flip(st, pid, "flip", 101.0, late)
    assert "истекло" in answer and [e.kind for e in ev] == ["decision"]
    assert len(st["active"]) == 1 and st["active"][0]["tf"] == "15m"


def test_proposal_expires_at_next_1h_close_with_notice():
    df, st, _ = conflict_state()
    nxt = pd.concat([df, df_of([(100.4, 100.8, 100.0, 100.5)]).set_axis([df.index[-1] + pd.Timedelta(hours=1)])])
    ev = S.process_1h(nxt, [], st)
    assert "ВРЕМЯ НА РЕШЕНИЕ ВЫШЛО" in ev[0].text and st["proposals"] == []
    assert len(st["active"]) == 1


def test_15m_pending_order_is_cancelled_by_close_decision():
    df, zones = pin_setup()
    pend = dict(trade(), trigger="above", checked_next=True)
    st = {"pending": [pend], "active": [], "next_id": 10}
    ev = S.process_1h(df, zones, st)
    assert [e.kind for e in ev] == ["conflict"]
    answer, ev = S.resolve_flip(st, st["proposals"][0]["pid"], "close", 99.0, df.index[-1] + pd.Timedelta(minutes=70))
    assert [e.kind for e in ev] == ["decision", "cancel"] and st["pending"] == []


def test_flip_order_is_not_filled_by_prices_before_the_press():
    df = df_of([(100, 101, 99, 100)] * 3)
    it = {"tf": "1h", "kind": "pin", "dir": 1, "entry": 99.5, "stop": 95.0, "tp": 110.0, "structure": None,
          "trigger": "below", "created": df.index[1].isoformat(), "checked_next": True,
          "armed": (df.index[2] + pd.Timedelta(minutes=30)).isoformat()}
    st = {"pending": [it], "active": []}
    assert S.follow_pending(df, st, "1h") == [] and st["pending"] == [it]


# --- Telegram ---

class FakeBot:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text, **kw):
        self.sent.append((text, kw))


def test_buttons_are_attached_to_the_message(monkeypatch):
    monkeypatch.setattr(C, "CHAT_ID", 1)
    ctx = SimpleNamespace(bot=FakeBot())
    ev = S.Event("conflict", "1h", "текст", chart=False, buttons=[("Пропустить", "cf:1:skip")])
    assert asyncio.run(bot._send(ctx, ev))
    markup = ctx.bot.sent[0][1]["reply_markup"]
    assert markup.inline_keyboard[0][0].callback_data == "cf:1:skip"


def test_queued_event_keeps_buttons(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(C, "CHAT_ID", 1)
    ev = S.Event("conflict", "1h", "текст", chart=False, buttons=[("Пропустить", "cf:1:skip")])
    asyncio.run(bot._enqueue(ev))
    ctx = SimpleNamespace(bot=FakeBot())
    asyncio.run(bot.flush_queue(ctx))
    assert ctx.bot.sent[0][1]["reply_markup"].inline_keyboard[0][0].text == "Пропустить"


class FakeQuery:
    def __init__(self, data):
        self.data = data
        self.answers, self.markup_removed = [], False

    async def answer(self, text=None, show_alert=False):
        self.answers.append(text)

    async def edit_message_reply_markup(self, reply_markup=None):
        self.markup_removed = True


def test_button_press_runs_decision_and_notifies(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(bot.results, "record", lambda events: None)
    monkeypatch.setattr(C, "CHAT_ID", 1)
    df, st, _ = conflict_state()
    st.update(last={}, queue=[])
    st["proposals"][0]["expires"] = (pd.Timestamp.now(tz="UTC") + pd.Timedelta(hours=1)).isoformat()
    storage.save_state(st)
    pid = st["proposals"][0]["pid"]
    m1 = pd.DataFrame({"open": [99.0], "high": [99.0], "low": [99.0], "close": [99.0]},
                      index=[pd.Timestamp.now(tz="UTC").floor("1min")])
    monkeypatch.setattr(bot.bingx, "candles", lambda *a, **k: m1)
    q = FakeQuery(f"cf:{pid}:close")
    upd = SimpleNamespace(callback_query=q, effective_chat=SimpleNamespace(id=1))
    ctx = SimpleNamespace(bot=FakeBot())
    asyncio.run(bot.on_decision(upd, ctx))
    assert q.markup_removed and q.answers == ["Сделка 15m закрыта"]
    assert storage.load_state()["active"] == []
    assert "РЕШЕНИЕ: ЗАКРЫТЬ СДЕЛКУ" in ctx.bot.sent[0][0]


def test_button_from_other_chat_is_ignored(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(C, "CHAT_ID", 1)
    q = FakeQuery("cf:1:close")
    asyncio.run(bot.on_decision(SimpleNamespace(callback_query=q, effective_chat=SimpleNamespace(id=2)),
                                SimpleNamespace(bot=FakeBot())))
    assert q.answers == [None] and not q.markup_removed
