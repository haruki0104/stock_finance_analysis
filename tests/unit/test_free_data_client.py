import json
import pandas as pd
import pytest

from src.data.free_data_client import FreeDataClient


class DummyResponse:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


def test_twse_month_parsing(monkeypatch):
    client = FreeDataClient()

    # 真實 TWSE STOCK_DAY 列：
    # 日期, 成交股數, 成交金額, 開盤價, 最高價, 最低價, 收盤價, 漲跌價差, 成交筆數, 註記
    sample = {
        "stat": "OK",
        "data": [
            ["115/11/02", "41,165,068", "95,950,896,264", "2,310.00", "2,345.00",
             "2,310.00", "2,330.00", "-40.00", "298,087", ""],
        ],
    }

    def fake_get(url, timeout=0):
        return DummyResponse(sample)

    monkeypatch.setattr(client, "_session", type("S", (), {"get": staticmethod(fake_get)})())

    df = client._twse_stock_day("2330", "2026-11-01", "2026-11-30")
    assert isinstance(df, pd.DataFrame)
    assert not df.empty
    assert list(df.columns) >= ["date", "stock_id", "Open", "High", "Low", "Close", "Volume"]
    row = df.iloc[0]
    # 欄位必須對到正確的 TWSE 位置，否則高低收會整組位移
    assert (row["Open"], row["High"], row["Low"], row["Close"]) == (2310.0, 2345.0, 2310.0, 2330.0)
    assert row["Volume"] == 41165068
    assert row["Amount"] == 95950896264.0
    assert row["Change"] == -40.0
    assert row["High"] >= row["Low"]


def test_twse_ex_dividend_row_is_kept(monkeypatch):
    """除權息日的漲跌價差是 'X0.00'，不可讓整個月份被丟棄。"""
    client = FreeDataClient()

    sample = {
        "stat": "OK",
        "data": [
            ["115/03/03", "73,279,419", "74,076,141,634", "1,000.00", "1,020.00",
             "1,000.00", "1,020.00", "X0.00", "208,673", ""],
            ["115/03/04", "70,879,417", "71,031,000,000", "1,025.00", "1,030.00",
             "1,015.00", "1,028.00", "8.00", "150,000", ""],
        ],
    }

    def fake_get(url, timeout=0):
        return DummyResponse(sample)

    monkeypatch.setattr(client, "_session", type("S", (), {"get": staticmethod(fake_get)})())

    df = client._twse_stock_day("2330", "2026-03-01", "2026-03-31")
    assert len(df) == 2
    assert df.iloc[0]["Close"] == 1020.0
    # 'X0.00' 無法解析 → 保留該列但欄位為空，而不是丟掉整個月
    assert pd.isna(df.iloc[0]["Change"])
    assert df.iloc[1]["Change"] == 8.0


def test_twse_json_error(monkeypatch, caplog):
    client = FreeDataClient()

    class BadResp:
        def json(self):
            raise ValueError("invalid json")

    def fake_get(url, timeout=0):
        return BadResp()

    monkeypatch.setattr(client, "_session", type("S", (), {"get": staticmethod(fake_get)})())

    df = client._twse_stock_day("2330", "2023-01-01", "2023-12-31")
    assert isinstance(df, pd.DataFrame)
    assert df.empty
