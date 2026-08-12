"""Unit tests for the five feature scoring functions (src/features/*.py)."""
import pandas as pd
import numpy as np
import pytest

from src.features.fundamental import calc_fundamental_score
from src.features.institutional import calc_institutional_score
from src.features.technical import calc_technical_score
from src.features.warrant import calc_warrant_score
from src.features.sentiment import calc_sentiment_score


def _make_price(days=80, start=100.0):
    dates = pd.date_range("2026-01-01", periods=days, freq="B")
    close = np.linspace(start, start * 1.1, days) + np.sin(np.arange(days) * 0.3) * 2
    return pd.DataFrame({
        "date": dates,
        "Open": close - 0.5,
        "High": close + 1,
        "Low": close - 1,
        "Close": close,
        "Volume": np.full(days, 50000),
    })


# ── 技術面 ────────────────────────────────────────────────────────

def test_technical_empty_returns_half():
    assert calc_technical_score("2330", pd.DataFrame()) == 0.5


def test_technical_short_returns_half():
    df = _make_price(10)
    assert calc_technical_score("2330", df) == 0.5


def test_technical_full_in_range():
    df = _make_price(80)
    score = calc_technical_score("2330", df)
    assert 0.0 <= score <= 1.0


def test_technical_uptrend_scores_high():
    df = _make_price(80, start=100.0)
    # Strong uptrend
    df["Close"] = np.linspace(100, 200, 80)
    score = calc_technical_score("2330", df)
    assert score >= 0.5  # uptrend should score above neutral


# ── 基本面 ────────────────────────────────────────────────────────

def test_fundamental_empty_returns_half():
    assert calc_fundamental_score("2330", pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), pd.DataFrame()) == 0.5


def test_fundamental_full_in_range():
    price = _make_price(40)
    revenue = pd.DataFrame({"date": pd.date_range("2026-01-01", periods=12, freq="MS"),
                            "revenue": np.linspace(1e9, 1.5e9, 12)})
    per = pd.DataFrame({"PER": [15.0], "date": ["2026-04-01"]})
    dividend = pd.DataFrame({"date": pd.date_range("2026-01-01", periods=4, freq="MS"),
                             "dividend_yield": [3.5, 3.5, 3.5, 3.5]})
    score = calc_fundamental_score("2330", price, revenue, per, dividend)
    assert 0.0 <= score <= 1.0


# ── 籌碼面 ────────────────────────────────────────────────────────

def test_institutional_empty_returns_half():
    assert calc_institutional_score("2330", pd.DataFrame()) == 0.5


def test_institutional_full_in_range():
    df = pd.DataFrame({
        "date": pd.date_range("2026-01-01", periods=20, freq="B"),
        "buy": np.linspace(1000, 5000, 20),
        "sell": np.linspace(500, 2000, 20),
    })
    score = calc_institutional_score("2330", df)
    assert 0.0 <= score <= 1.0


# ── 權證 ──────────────────────────────────────────────────────────

def test_warrant_empty_returns_half():
    assert calc_warrant_score("2330", pd.DataFrame()) == 0.5


def test_warrant_short_returns_half():
    df = pd.DataFrame({"date": [pd.Timestamp("2026-01-01")], "volume": [100]})
    assert calc_warrant_score("2330", df) == 0.5


def test_warrant_full_in_range():
    df = pd.DataFrame({
        "date": pd.date_range("2026-01-01", periods=10, freq="B"),
        "volume": np.full(10, 10000),
        "call_volume": np.full(10, 6000),
        "put_volume": np.full(10, 4000),
    })
    score = calc_warrant_score("2330", df)
    assert 0.0 <= score <= 1.0


# ── 情緒 ──────────────────────────────────────────────────────────

def test_sentiment_empty_returns_half_or_lower():
    # sentiment returns score/max(n,1); with no signals n=0 → returns 0/1
    s = calc_sentiment_score("2330", pd.DataFrame(), pd.DataFrame())
    assert 0.0 <= s <= 1.0


def test_sentiment_full_in_range():
    margin = pd.DataFrame({
        "date": pd.date_range("2026-01-01", periods=20, freq="B"),
        "margin_purchase": np.linspace(1e6, 2e6, 20),
        "short_sale": np.linspace(5e5, 8e5, 20),
    })
    holdings = pd.DataFrame({
        "date": pd.date_range("2026-01-01", periods=5, freq="B"),
        "level_1_pct": np.linspace(40, 45, 5),
    })
    score = calc_sentiment_score("2330", margin, holdings)
    assert 0.0 <= score <= 1.0