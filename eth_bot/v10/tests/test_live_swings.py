import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from swings import live_swing_points, swing_points, trend_of  # noqa: E402


def df_of(rows):
    idx = pd.date_range("2026-01-01", periods=len(rows), freq="15min", tz="UTC")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx)


def structure(last_high):
    rows = [(100, 103, 101, 102)] * 23
    rows[3] = (100, 110, 100, 105)
    rows[8] = (100, 101, 100, 100)
    rows[13] = (110, 120, 110, 112)
    rows[18] = (100, 101, 95, 97)
    rows[19:22] = [(100, 104, 99, 101), (100, 103, 99, 101), (100, 102, 99, 101)]
    rows[22] = (104, last_high, 104, 106)
    return df_of(rows)


def test_confirmed_swings_see_no_trend_until_last_high_is_confirmed():
    df = structure(last_high=115)
    highs, lows = swing_points(df, 3)
    assert [v for _, v in highs] == [110.0, 120.0]
    assert trend_of(highs, lows) == 0


def test_live_swings_add_provisional_lower_high_on_last_bar():
    df = structure(last_high=115)
    highs, lows = live_swing_points(df, 3)
    assert highs[-1] == (22, 115.0)
    assert trend_of(highs, lows) == -1


def test_live_swings_ignore_last_bar_that_is_not_a_local_high():
    df = structure(last_high=102.5)
    highs, _ = live_swing_points(df, 3)
    assert [v for _, v in highs] == [110.0, 120.0, 104.0]
