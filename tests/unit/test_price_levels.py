"""Unit tests for src/analysis/price_levels.py."""
import pandas as pd
import pytest

from src.analysis.price_levels import LevelError, evaluate_levels, format_levels, render_levels


def _frame(closes, spread=1.0):
    close = pd.Series([float(c) for c in closes])
    return pd.DataFrame({
        "date": pd.date_range("2025-01-01", periods=len(close), freq="D"),
        "High": close + spread,
        "Low": close - spread,
        "Close": close,
    })


def _downtrend(n=260, top=200.0, step=0.4):
    return [top - i * step for i in range(n)]


def _uptrend(n=260, base=100.0, step=0.4):
    return [base + i * step for i in range(n)]


def test_downtrend_levels_are_ordered_and_bracket_price():
    levels = evaluate_levels(_frame(_downtrend(), spread=2.0))
    current = levels["current"]
    zones = levels["buy_zones"]
    targets = levels["sell_targets"]

    assert len(zones) == 3
    assert zones[0]["low"] >= zones[1]["low"] >= zones[2]["low"]
    assert zones[0]["weight"] + zones[1]["weight"] + zones[2]["weight"] == pytest.approx(1.0)
    # 停損必須在所有買進區間之下
    assert levels["stop_loss"] < zones[-1]["low"]
    # 賣出價位必須在現價之上且由近到遠
    assert targets, "下跌趨勢仍有反彈壓力可賣"
    assert all(t["high"] > current for t in targets)
    assert [t["low"] for t in targets] == sorted(t["low"] for t in targets)


def test_uptrend_targets_remain_above_price():
    levels = evaluate_levels(_frame(_uptrend(), spread=2.0))
    current = levels["current"]
    assert 1 <= len(levels["sell_targets"]) <= 3
    assert all(t["high"] > current for t in levels["sell_targets"])
    assert levels["regime"]["label"].startswith("多頭")


def test_missing_high_low_falls_back_to_close():
    frame = _frame(_downtrend())[["date", "Close"]]
    levels = evaluate_levels(frame)
    assert levels["atr14"] > 0
    assert levels["buy_zones"]


def test_short_history_raises_level_error():
    with pytest.raises(LevelError):
        evaluate_levels(_frame([1, 2, 3, 4, 5]))
    with pytest.raises(LevelError):
        evaluate_levels(pd.DataFrame())


def test_position_sizing_scales_with_stop_distance():
    levels = evaluate_levels(_frame(_downtrend(), spread=2.0))
    risk = levels["risk"]
    assert risk["stop"] < risk["entry"]
    assert risk["risk_pct_from_entry"] > 0
    assert 0 < risk["suggested_position_pct"] <= 100


def test_render_levels_is_human_readable():
    levels = evaluate_levels(_frame(_downtrend(), spread=2.0))
    text = format_levels(levels, label="TEST")
    assert "買進區間" in text
    assert "賣出價位" in text
    assert "停損" in text
    assert len(render_levels(levels)) >= 6
