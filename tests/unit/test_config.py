"""Unit tests for src/config.py constants and helpers."""
from src.config import (
    SCORE_WEIGHTS, TOP_N_STOCKS, TRADING_FEE_RATE, TAX_RATE, SLIPPAGE,
    ETF0050_COMPONENTS, INDUSTRY_PER_BANDS, INDUSTRY_PER_DEFAULT,
    REBALANCE_WEEKDAY, SHARE_LOT_SIZE, REBALANCE_MIN_DIFF_SHARES,
    _ensure_dirs, DATA_DIR, REPORT_DIR,
)


def test_score_weights_sum_to_one():
    assert abs(sum(SCORE_WEIGHTS.values()) - 1.0) < 1e-9


def test_score_weights_keys():
    expected = {"fundamental", "institutional", "technical", "warrant", "sentiment"}
    assert set(SCORE_WEIGHTS.keys()) == expected


def test_etf0050_components_has_50():
    assert len(ETF0050_COMPONENTS) == 50
    assert all(isinstance(s, str) and len(s) == 4 for s in ETF0050_COMPONENTS)
    assert len(set(ETF0050_COMPONENTS)) == 50  # no duplicates


def test_industry_per_bands_values_are_valid():
    for sid, (lo, hi) in INDUSTRY_PER_BANDS.items():
        assert 0 < lo < hi <= 100, f"bad band for {sid}: ({lo},{hi})"


def test_industry_per_default_is_valid():
    lo, hi = INDUSTRY_PER_DEFAULT
    assert 0 < lo < hi <= 100


def test_fee_constants_positive():
    assert 0 < TRADING_FEE_RATE < 0.01
    assert 0 < TAX_RATE < 0.01
    assert 0 < SLIPPAGE < 0.01


def test_rebalance_weekday_is_friday():
    assert REBALANCE_WEEKDAY == 4  # Friday


def test_share_lot_size_taiwan():
    assert SHARE_LOT_SIZE == 1000


def test_min_diff_shares_positive():
    assert REBALANCE_MIN_DIFF_SHARES > 0


def test_ensure_dirs_idempotent():
    _ensure_dirs()
    _ensure_dirs()
    assert DATA_DIR.exists()
    assert REPORT_DIR.exists()