"""Unit tests for src/backtest/strategies.py sizing helper and engine commission."""
import pandas as pd
import numpy as np
import pytest

from src.config import TRADING_FEE_RATE, TAX_RATE, SHARE_LOT_SIZE
from src.backtest.engine import TaiwanCommission, BacktestEngine
from src.backtest.strategies import _rebalance_equal_weight


# ── TaiwanCommission (含 sell-side tax) ───────────────────────────

def _make_commission():
    import backtrader as bt
    return TaiwanCommission()


def test_commission_buy_only_fee():
    c = _make_commission()
    # Buy 1000 shares at 100. Note: backtrader's COMM_PERC stores commission as
    # a percentage and divides by 100 internally, so the effective rate is
    # TRADING_FEE_RATE/100. This is an existing quirk preserved by the refactor
    # (changing it would alter historical backtest numbers); the sell-side tax
    # added in refactor target B is applied raw via self.p.tax_rate.
    effective_rate = TRADING_FEE_RATE / 100
    fee = c._getcommission(size=1000, price=100.0, pseudoexec=True)
    expected = 1000 * 100.0 * effective_rate
    assert abs(fee - expected) < 1e-6
    # No tax on buy
    assert fee < 1000 * 100.0 * (effective_rate + TAX_RATE)


def test_commission_sell_includes_tax():
    c = _make_commission()
    # Sell 1000 shares at 100 → effective fee + raw tax
    effective_rate = TRADING_FEE_RATE / 100
    fee = c._getcommission(size=-1000, price=100.0, pseudoexec=True)
    expected = 1000 * 100.0 * (effective_rate + TAX_RATE)
    assert abs(fee - expected) < 1e-6


def test_commission_sell_higher_than_buy():
    c = _make_commission()
    buy_fee = c._getcommission(size=1000, price=50.0, pseudoexec=True)
    sell_fee = c._getcommission(size=-1000, price=50.0, pseudoexec=True)
    assert sell_fee > buy_fee
    # Difference should equal the raw tax (not scaled)
    assert abs((sell_fee - buy_fee) - (1000 * 50.0 * TAX_RATE)) < 1e-6


# ── _rebalance_equal_weight sizing logic ──────────────────────────

class _FakeBroker:
    def __init__(self, value=1_000_000):
        self._value = value
        self.orders = []

    def getvalue(self):
        return self._value


class _FakeData:
    def __init__(self, name, close):
        self._name = name
        self.close = [close]


class _FakePosition:
    def __init__(self, size):
        self.size = size


class _FakeStrategy:
    """Minimal stub exposing the interface _rebalance_equal_weight needs."""
    def __init__(self, datas, positions, portfolio_value=1_000_000):
        self.datas = datas
        self.broker = _FakeBroker(portfolio_value)
        self._positions = {d._name: _FakePosition(s) for d, s in zip(datas, positions)}

    def getposition(self, data):
        return self._positions[data._name]

    def buy(self, data, size):
        self.broker.orders.append(("BUY", data._name, size))

    def sell(self, data, size):
        self.broker.orders.append(("SELL", data._name, size))


def test_rebalance_equal_weight_open_new_position():
    # 2 stocks, both in top, 1M portfolio, price 100 & 200
    d1 = _FakeData("2330", 100.0)
    d2 = _FakeData("2317", 200.0)
    strat = _FakeStrategy([d1, d2], positions=[0, 0], portfolio_value=1_000_000)
    # target per = 500_000; round down to SHARE_LOT_SIZE (1000) multiples
    # 2330: 500_000/100 = 5000 shares → 5000
    # 2317: 500_000/200 = 2500 → int(2500/1000)*1000 = 2000 (rounded down to lot)
    _rebalance_equal_weight(strat, ["2330", "2317"])
    assert ("BUY", "2330", 5000) in strat.broker.orders
    assert ("BUY", "2317", 2000) in strat.broker.orders


def test_rebalance_equal_weight_closes_dropped_position():
    # Hold 2330 & 2317; now only 2330 in top → 2317 should be closed
    d1 = _FakeData("2330", 100.0)
    d2 = _FakeData("2317", 200.0)
    strat = _FakeStrategy([d1, d2], positions=[5000, 2500], portfolio_value=1_000_000)
    _rebalance_equal_weight(strat, ["2330"])
    # 2317 dropped → SELL all 2500
    assert ("SELL", "2317", 2500) in strat.broker.orders


def test_rebalance_equal_weight_skips_small_diff():
    # Already at target; diff below threshold → no order
    d1 = _FakeData("2330", 100.0)
    strat = _FakeStrategy([d1], positions=[10000], portfolio_value=1_000_000)
    # target = 1_000_000/100 = 10000 shares, diff = 0 → no order
    _rebalance_equal_weight(strat, ["2330"])
    assert strat.broker.orders == []


def test_rebalance_equal_weight_rounds_to_lot():
    # Price that doesn't divide evenly → rounds down to SHARE_LOT_SIZE multiple
    d1 = _FakeData("2330", 333.0)
    strat = _FakeStrategy([d1], positions=[0], portfolio_value=1_000_000)
    _rebalance_equal_weight(strat, ["2330"])
    # target = 1_000_000/333 = 3003 → round lot = 3000
    assert ("BUY", "2330", 3000) in strat.broker.orders


def test_rebalance_equal_weight_empty_top_closes_all():
    d1 = _FakeData("2330", 100.0)
    d2 = _FakeData("2317", 200.0)
    strat = _FakeStrategy([d1, d2], positions=[5000, 2500], portfolio_value=1_000_000)
    _rebalance_equal_weight(strat, [])
    assert ("SELL", "2330", 5000) in strat.broker.orders
    assert ("SELL", "2317", 2500) in strat.broker.orders


# ── BacktestEngine smoke ──────────────────────────────────────────

def _make_price_df(days=30):
    dates = pd.date_range("2026-01-01", periods=days, freq="B")
    return pd.DataFrame({
        "date": dates,
        "Open": np.linspace(100, 110, days),
        "High": np.linspace(105, 115, days),
        "Low": np.linspace(95, 105, days),
        "Close": np.linspace(100, 110, days),
        "Volume": np.full(days, 10000),
    })


def test_backtest_engine_add_data_skips_missing_columns():
    eng = BacktestEngine(cash=1_000_000)
    df = _make_price_df(30).drop(columns=["Volume"])
    eng.add_data(df, "2330")
    # No data added (missing Volume) → start_date stays None
    assert eng.start_date is None


def test_backtest_engine_add_data_accepts_valid():
    eng = BacktestEngine(cash=1_000_000)
    df = _make_price_df(30)
    eng.add_data(df, "2330")
    assert eng.start_date is not None
    assert eng.end_date is not None