"""Unit tests for src/data/stock_universe.py helpers."""
import pandas as pd
import pytest

from src.data.stock_universe import get_all_stocks, fallback_stocks, filter_tradable


def test_fallback_stocks_shape():
    df = fallback_stocks()
    assert list(df.columns) == ["stock_id", "stock_name", "industry_category"]
    assert len(df) == 10
    # All 4-digit string IDs
    assert all(isinstance(s, str) and len(s) == 4 for s in df["stock_id"])


def test_fallback_stocks_idempotent():
    df1 = fallback_stocks()
    df2 = fallback_stocks()
    pd.testing.assert_frame_equal(df1, df2)


# ── get_all_stocks with a mocked client ──────────────────────────

class _FakeEmptyClient:
    def all_stock_info(self):
        return pd.DataFrame()


class _FakeRichClient:
    def all_stock_info(self):
        return pd.DataFrame({
            "stock_id": ["2330", "2317", "2454", "ABC", "12345"],
            "stock_name": ["台積電", "鴻海", "聯發科", "X", "Y"],
            "industry_category": ["半導體", "其他電子", "半導體", "", "X"],
            "type": ["twse", "twse", "tpex", "twse", "twse"],
        })


def test_get_all_stocks_empty_client_falls_back():
    df = get_all_stocks(_FakeEmptyClient())
    assert len(df) == 10  # fallback list
    assert set(df.columns) >= {"stock_id", "stock_name", "industry_category"}


def test_get_all_stocks_rich_client_filters_4digit():
    df = get_all_stocks(_FakeRichClient())
    # Should keep only 4-digit IDs → ABC and 12345 dropped
    assert set(df["stock_id"]) == {"2330", "2317", "2454"}
    # Empty industry → filtered out (the X row)
    assert "X" not in df["industry_category"].values


# ── filter_tradable ───────────────────────────────────────────────

def test_filter_tradable_basic():
    stocks = pd.DataFrame({"stock_id": ["2330", "2317", "2454"]})
    prices = pd.DataFrame({
        "stock_id": ["2330", "2330", "2317", "2317", "2454", "2454"],
        "Close": [800, 800, 150, 150, 2, 2],            # 2454 price 2 < 5 → filtered out
        "Volume": [1_000_000, 1_000_000, 600_000, 600_000, 1_000_000, 1_000_000],
    })
    out = filter_tradable(stocks, prices)
    assert "2454" not in out["stock_id"].values  # price too low
    assert "2317" in out["stock_id"].values


def test_filter_tradable_low_volume_filtered():
    stocks = pd.DataFrame({"stock_id": ["2330"]})
    prices = pd.DataFrame({
        "stock_id": ["2330", "2330"],
        "Close": [100, 100],
        "Volume": [100, 100],  # 100 < 500_000 → filtered out
    })
    out = filter_tradable(stocks, prices)
    assert out.empty