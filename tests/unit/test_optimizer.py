"""Unit tests for src/backtest/optimizer.py Rank IC and weight optimization logic."""
import pandas as pd
import numpy as np
import pytest

from src.backtest.optimizer import calculate_rank_ic, optimize_weights_from_ic
from src.config import SCORE_WEIGHTS


# ── optimize_weights_from_ic ─────────────────────────────────────

def test_optimize_weights_all_zero_ic_keeps_original():
    factor_ic = {f: {"mean_ic": 0.0, "count": 5} for f in
                 ["fundamental", "institutional", "technical", "warrant", "sentiment"]}
    out = optimize_weights_from_ic(factor_ic, SCORE_WEIGHTS)
    assert out == SCORE_WEIGHTS  # unchanged


def test_optimize_weights_negative_ic_keeps_original():
    factor_ic = {f: {"mean_ic": -0.3, "count": 5} for f in
                 ["fundamental", "institutional", "technical", "warrant", "sentiment"]}
    out = optimize_weights_from_ic(factor_ic, SCORE_WEIGHTS)
    assert out == SCORE_WEIGHTS


def test_optimize_weights_positive_ic_adjusts():
    factor_ic = {
        "fundamental": {"mean_ic": 0.20, "count": 5},
        "institutional": {"mean_ic": 0.10, "count": 5},
        "technical": {"mean_ic": 0.05, "count": 5},
        "warrant": {"mean_ic": 0.0, "count": 5},
        "sentiment": {"mean_ic": -0.10, "count": 5},
    }
    out = optimize_weights_from_ic(factor_ic, SCORE_WEIGHTS)
    # Sum to 1
    assert abs(sum(out.values()) - 1.0) < 1e-6
    # All keys present
    assert set(out.keys()) == set(SCORE_WEIGHTS.keys())
    # Fundamental (highest IC) should get more weight than warrant (zero IC)
    assert out["fundamental"] > out["warrant"]


def test_optimize_weights_low_count_ignored():
    """count < 2 should be treated as no predictive power."""
    factor_ic = {
        "fundamental": {"mean_ic": 0.99, "count": 1},  # too few samples
        "institutional": {"mean_ic": 0.0, "count": 0},
        "technical": {"mean_ic": 0.0, "count": 0},
        "warrant": {"mean_ic": 0.0, "count": 0},
        "sentiment": {"mean_ic": 0.0, "count": 0},
    }
    out = optimize_weights_from_ic(factor_ic, SCORE_WEIGHTS)
    assert out == SCORE_WEIGHTS  # unchanged because no factor qualified


# ── calculate_rank_ic ─────────────────────────────────────────────

def _make_price_data(start="2026-01-01", days=10, start_price=100.0):
    """Returns dict {sid: df} with date column and Close."""
    dates = pd.date_range(start, periods=days, freq="B")
    return {
        "2330": pd.DataFrame({"date": dates, "Close": np.linspace(start_price, start_price*1.1, days)}),
        "2317": pd.DataFrame({"date": dates, "Close": np.linspace(start_price, start_price*0.9, days)}),
    }


def test_calculate_rank_ic_empty_log():
    out = calculate_rank_ic([], {}, days=5)
    expected = ["fundamental", "institutional", "technical", "warrant", "sentiment", "total_score"]
    assert set(out.keys()) == set(expected)
    for v in out.values():
        assert v["mean_ic"] == 0.0
        assert v["count"] == 0


def test_calculate_rank_ic_too_few_valid_returns_skipped():
    """A rebalance entry with < 5 valid future returns should be skipped."""
    price_data = _make_price_data()
    # Only 3 stocks have scores, but only 2 have price data
    rebalance_log = [{
        "date": "2026-01-01",
        "scores": [
            {"stock_id": "2330", "fundamental": 0.8, "total_score": 0.8},
            {"stock_id": "2317", "fundamental": 0.3, "total_score": 0.3},
            {"stock_id": "9999", "fundamental": 0.5, "total_score": 0.5},
        ],
    }]
    out = calculate_rank_ic(rebalance_log, price_data, days=5)
    # Only 2 stocks had price data, which is < 5 → all counts should be 0
    for v in out.values():
        assert v["count"] == 0


def test_calculate_rank_ic_returns_dict_shape():
    """Smoke test that the function returns the expected dict shape even when valid."""
    dates = pd.date_range("2026-01-01", periods=15, freq="B")
    price_data = {}
    for i, sid in enumerate([f"{2330+j:04d}" for j in range(6)]):
        price_data[sid] = pd.DataFrame({"date": dates, "Close": np.linspace(100+i, 110+i, 15)})

    rebalance_log = [{
        "date": "2026-01-01",
        "scores": [
            {"stock_id": sid, "fundamental": 0.5 - j*0.05,
             "institutional": 0.5, "technical": 0.5, "warrant": 0.5,
             "sentiment": 0.5, "total_score": 0.5 - j*0.05}
            for j, sid in enumerate(price_data.keys())
        ],
    }]
    out = calculate_rank_ic(rebalance_log, price_data, days=3)
    assert set(out.keys()) == {"fundamental", "institutional", "technical",
                                "warrant", "sentiment", "total_score"}
    for f, v in out.items():
        assert "mean_ic" in v
        assert "count" in v
        assert -1.0 <= v["mean_ic"] <= 1.0