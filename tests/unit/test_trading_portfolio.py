from dataclasses import replace
from datetime import datetime, timedelta
from types import SimpleNamespace
import json

import pandas as pd
import pytest
from click.testing import CliRunner

from src.analysis.performance import summarize
from src.analysis.portfolio import portfolio_signals
from src.backtest.point_in_time import replay
from src.config import SCORE_WEIGHTS
from src.main import cli
from src.trading.core import Account, Order, OrderDraft, Position, TAIPEI, TradeError, TradingService, money
from src.trading.instruments import Instrument, InstrumentError
from src.trading.paper import PaperBroker
from src.trading.shioaji import ShioajiBroker


@pytest.fixture
def instrument_fixture(monkeypatch):
    instruments = {"2330": Instrument("2330", "台積電", "上市")}

    def lookup(symbol):
        if symbol not in instruments:
            raise InstrumentError(f"{symbol} 不在上市櫃名錄")
        return instruments[symbol]

    monkeypatch.setattr("src.trading.core.lookup_instrument", lookup)
    return instruments


def test_paper_cli_partial_fill_cancel_and_cash_only(monkeypatch, tmp_path, instrument_fixture):
    monkeypatch.setattr("src.trading.cli.DATA_DIR", tmp_path)
    runner = CliRunner()
    buy = runner.invoke(cli, ["trade", "order", "buy", "2330", "5", "100"], input="y\n")
    assert buy.exit_code == 0, buy.output
    order = json.loads(runner.invoke(cli, ["trade", "orders"]).output)[0]
    fill = runner.invoke(cli, ["trade", "simulate-fill", order["id"], "3", "99"])
    assert json.loads(fill.output)["status"] == "partial"
    assert runner.invoke(cli, ["trade", "cancel", order["id"]], input="y\n").exit_code == 0

    short = runner.invoke(cli, ["trade", "order", "sell", "2330", "4", "100"], input="y\n")
    assert short.exit_code == 1
    assert "可賣股數不足" in short.output
    sell = runner.invoke(cli, ["trade", "order", "sell", "2330", "3", "100"], input="y\n")
    assert sell.exit_code == 0
    sell_order = json.loads(runner.invoke(cli, ["trade", "orders"]).output)[1]
    assert runner.invoke(cli, ["trade", "simulate-fill", sell_order["id"], "3", "100"]).exit_code == 0
    assert json.loads(runner.invoke(cli, ["trade", "account"]).output)["positions"] == {}


def test_live_timeout_blocks_resend_until_broker_reports_original_order(tmp_path, instrument_fixture):
    draft = OrderDraft("2330", "buy", 1, money(100))
    broker = SimpleNamespace(mode="live", account_label="****1234", reports=[], calls=[])
    broker.snapshot = lambda: Account(money(500), {}, broker.reports)
    broker.prepare = lambda draft, tag: None

    def send(draft, tag, prepared):
        broker.calls.append(tag)
        if len(broker.calls) == 1:
            raise TimeoutError
        return Order(f"broker{len(broker.calls)}", tag, draft, "open")

    broker.submit = send
    service = TradingService(broker, tmp_path / "journal.db", money(250))
    with pytest.raises(TradeError, match="送出結果未明"):
        service.submit(draft)
    with pytest.raises(TradeError, match="尚未對帳"):
        service.submit(draft)
    assert len(broker.calls) == 1
    broker.reports.append(Order("broker1", broker.calls[0], draft, "pending"))
    with pytest.raises(TradeError, match="尚未對帳"):
        service.submit(draft)
    broker.reports[0] = replace(broker.reports[0], status="filled", filled_shares=1)
    accepted = service.submit(draft)
    assert accepted.id == "broker2"
    with pytest.raises(TradeError, match="尚未對帳"):
        service.submit(draft)
    assert len(broker.calls) == 2
    broker.reports.append(replace(accepted, status="filled", filled_shares=1))
    assert service.submit(draft).id == "broker3"
    assert [record["broker_id"] for record in service.unresolved()] == ["broker3"]


def test_paper_day_order_expiry_and_incremental_commission(tmp_path, monkeypatch):
    monkeypatch.setattr("src.trading.paper.trading_day", lambda: "2026-12-24")
    broker = PaperBroker(tmp_path / "paper.db", initial_cash=220)
    draft = OrderDraft("2330", "buy", 2, money(100))
    first = broker.submit(draft, "first")
    assert broker.fill(first.id, 1, money(100)).status == "partial"
    assert broker.snapshot().available_cash == 0
    assert broker.fill(first.id, 1, money(100)).status == "filled"
    assert [entry["fees"] for entry in broker.fills()] == ["20", "0"]
    sell = broker.submit(OrderDraft("2330", "sell", 2, money(100)), "second")
    monkeypatch.setattr("src.trading.paper.trading_day", lambda: "2026-12-25")
    state = broker.snapshot()
    assert state.orders[-1].status == "expired"
    assert state.sellable("2330") == 2
    with pytest.raises(TradeError, match="已結束"):
        broker.fill(sell.id, 1, money(100))


def test_cancel_validates_trading_date_and_order_content(tmp_path, instrument_fixture):
    broker = SimpleNamespace(mode="live", account_label="test", orders=[])
    draft = OrderDraft("2330", "sell", 2, money(100))
    broker.orders.append(Order("reusable", "original", draft, "open"))
    broker.snapshot = lambda: Account(money(250), {}, broker.orders)
    cancelled = []
    broker.cancel = cancelled.append
    service = TradingService(broker, tmp_path / "journal.db", money(250))
    approval = service.preview_cancel("reusable")

    with pytest.raises(TradeError, match="已過期"):
        service.cancel(replace(approval, reviewed_at=approval.reviewed_at - timedelta(days=1)))
    broker.orders[0] = replace(approval.order, tag="replacement")
    with pytest.raises(TradeError, match="已變更"):
        service.cancel(approval)
    assert cancelled == []


def test_sinopac_share_conversion_and_cash_only_order_parameters():
    broker = ShioajiBroker.__new__(ShioajiBroker)
    broker.mode = "sinopac-sim"
    broker.account = object()
    broker.api = SimpleNamespace(contracts={"2330": SimpleNamespace(exchange="TSE")})
    broker.sdk = SimpleNamespace(
        StockOrder=lambda **params: params,
        Action=SimpleNamespace(Buy="Buy", Sell="Sell"),
        StockPriceType=SimpleNamespace(LMT="LMT"),
        OrderType=SimpleNamespace(ROD="ROD"),
        StockOrderLot=SimpleNamespace(Common="Common", IntradayOdd="IntradayOdd"),
        StockOrderCond=SimpleNamespace(Cash="Cash"),
    )
    draft = OrderDraft("2330", "buy", 2000, money(100))
    _, params = broker.prepare(draft, "a2b3c4")
    assert (params["quantity"], params["order_cond"], params["daytrade_short"]) == (2, "Cash", False)
    trade = SimpleNamespace(
        contract=SimpleNamespace(code="2330"),
        order=SimpleNamespace(order_lot="Common", action="Buy", price=100, quantity=2,
                              custom_field="a2b3c4"),
        status=SimpleNamespace(id="test", status="PartFilled", order_quantity=2, deal_quantity=1,
                               modified_price=0),
    )
    assert broker._normalize(trade).remaining == 1000
    with pytest.raises(TradeError, match="零股"):
        broker.prepare(OrderDraft("2330", "buy", 1, money(100)), "a2b3c4")


def test_performance_removes_deposits_and_uses_compounded_returns():
    days = pd.to_datetime(["2024-12-31", "2025-01-02", "2025-01-03"])
    equity = pd.Series([100, 210, 231], index=days)
    deposits = pd.Series([0, 100, 0], index=days)
    benchmark = pd.Series([100, 100, 110], index=days)
    result = summarize(equity, benchmark, deposits)
    assert result["net_return_pct"] == pytest.approx(21)
    assert result["yearly"][1]["excess_pct"] == pytest.approx(11)
    assert result["annualized_net_pct"] is None


def test_replay_uses_factor_release_and_next_open_with_historical_membership():
    days = pd.bdate_range("2024-01-02", periods=20)
    prices = pd.DataFrame([(day, stock, price, price)
                           for day in days for stock, price in [("2330", 100), ("2317", 90)]],
                          columns=["date", "symbol", "open", "close"])
    factors = pd.DataFrame([
        (days[0], "2330", *([0.6] * 5)),
        (days[3], "2317", *([1.0] * 5)),
        (days[7], "2317", *([1.0] * 5)),
    ], columns=["available_date", "symbol", *SCORE_WEIGHTS])
    membership = pd.DataFrame([(days[0], "2330"), (days[6], "2317")], columns=["date", "symbol"])
    actions = pd.DataFrame([(days[6], "2330", "dividend", 1)], columns=["date", "symbol", "kind", "value"])
    benchmark = pd.Series(100.0, index=days)
    report = replay({"prices": prices, "universe": membership, "factors": factors, "actions": actions},
                    benchmark, days[0], days[-1], days[6], 10_000, 1, 20)
    assert report["trades"][0]["symbol"] == "2330"
    assert report["trades"][0]["date"] == str(days[4].date())
    assert [(t["symbol"], t["side"]) for t in report["trades"][1:3]] == [
        ("2330", "sell"), ("2317", "buy")
    ]
    assert report["trades"][1]["date"] == str(days[9].date())
    assert report["trading_cost_ntd"] > 0


@pytest.mark.parametrize("kind,value", [("split", 2), ("exit", 0)])
def test_replay_updates_pending_orders_on_corporate_actions(kind, value):
    days = pd.bdate_range("2024-01-01", periods=14)
    prices = pd.DataFrame([
        (day, stock, close, close)
        for day in days for stock, close in
        (("2330", 50 if kind == "split" and day >= days[5] else 100), ("2317", 100))
    ], columns=["date", "symbol", "open", "close"])
    factors = pd.DataFrame([
        (days[3], "2330", *([0.9] * 5)),
        (days[7], "2317", *([0.6] * 5)),
    ], columns=["available_date", "symbol", *SCORE_WEIGHTS])
    membership = pd.DataFrame([(days[0], "2330"), (days[0], "2317")], columns=["date", "symbol"])
    actions = pd.DataFrame([(days[5], "2330", kind, value)], columns=["date", "symbol", "kind", "value"])
    inputs = {"prices": prices, "universe": membership, "factors": factors, "actions": actions}
    end = days[8] if kind == "split" else days[-1]
    report = replay(inputs, pd.Series(100.0, index=days), days[0], end, days[6], 10_000, 1, 20)
    if kind == "split":
        assert report["trades"][0]["shares"] > 190
        assert report["out_of_sample"]["monthly"][0]["turnover_pct"] == 0
    else:
        assert all(trade["symbol"] != "2330" for trade in report["trades"])


def test_portfolio_unheld_sell_signal_cannot_create_draft(monkeypatch):
    day = pd.Timestamp("2025-01-03")
    monkeypatch.setattr("src.analysis.portfolio.twse_benchmark",
                        lambda *args: pd.Series([100], index=[day]))
    monkeypatch.setattr("src.analysis.portfolio.MultiFactorModel.score_stock",
                        lambda *args: dict(close_price=100, price_date="2025-01-03", total_score=0.1,
                                           factor_dates={"per": "2025-01-03", "institutional": "2025-01-03"}))
    client = SimpleNamespace(per_pbr_list=pd.DataFrame)
    result = portfolio_signals(client, Account(money(1000), {}, []), ["2330"], True,
                               now=datetime(2025, 1, 3, 19, tzinfo=TAIPEI))
    assert result[0]["signal"] == "AVOID"
    assert result[0]["draft"] is None


def test_portfolio_requires_current_factors_and_can_use_verified_equity(monkeypatch):
    day = pd.Timestamp("2025-01-03")
    monkeypatch.setattr("src.analysis.portfolio.twse_benchmark",
                        lambda *args: pd.Series([100], index=[day]))
    dates = {"revenue": "2024-12-01", "institutional": "2024-11-15"}
    monkeypatch.setattr("src.analysis.portfolio.MultiFactorModel.score_stock",
                        lambda *args: dict(close_price=100, price_date="2025-01-03",
                                           total_score=0.5, factor_dates=dates))
    client = SimpleNamespace(per_pbr_list=pd.DataFrame)
    holdings = Account(None, {"2330": Position(10, 10)}, [])
    now = datetime(2025, 1, 3, 19, tzinfo=TAIPEI)
    equity = {day.date(): money(2000)}
    assert portfolio_signals(client, holdings, [], True, now, equity)[0]["signal"] == "WATCH"
    dates["institutional"] = "2025-01-03"
    current = portfolio_signals(client, holdings, [], True, now, equity)[0]
    assert current["signal"] == "REDUCE"
    assert current["weight_pct_estimate"] == 50
    assert current["draft"]["shares"] == 6

    lot_limits = Position(1600, 1600, broker_sell_limit=1600,
                          broker_odd_sell_limit=600, broker_round_sell_limit=1000)
    holdings = Account(None, {"2330": lot_limits}, [])
    adjusted = portfolio_signals(client, holdings, [], True, now, {day.date(): money(400_000)})[0]
    assert adjusted["signal"] == "REDUCE"
    assert adjusted["draft"]["shares"] == 600
