from enum import Enum
from time import monotonic
from types import SimpleNamespace

import pandas as pd
from click.testing import CliRunner
from streamlit.testing.v1 import AppTest

from src.main import cli
from src.trading.core import OrderDraft, money
from src.trading.instruments import Instrument, InstrumentError, _parse_listing
from src.trading.kgi import KGIBroker


def test_official_catalog_rejects_invalid_and_preserves_etf_zeroes():
    page = """<table>
    <tr><td>0050　元大台灣50</td><td></td><td></td><td>上市</td><td></td><td>CEOGEU</td></tr>
    <tr><td>2002　中鋼</td><td></td><td></td><td>上市</td><td></td><td>ESVUFR</td></tr>
    <tr><td>1234　權證</td><td></td><td></td><td>上市</td><td></td><td>RWSCCA</td></tr>
    </table>"""
    items = _parse_listing(page, "上市")
    assert set(items) == {"0050", "2002"}
    assert items["2002"].name == "中鋼"


def _configure_paper(monkeypatch, tmp_path):
    instruments = {"2330": Instrument("2330", "台積電", "上市")}

    def lookup(symbol):
        if symbol not in instruments:
            raise InstrumentError(f"{symbol} 不在上市櫃名錄")
        return instruments[symbol]

    monkeypatch.setattr("src.trading.core.lookup_instrument", lookup)
    monkeypatch.setattr("src.trading.menu.lookup_instrument", lookup)
    monkeypatch.setattr("src.dashboard.trade_view.listed_instruments", lambda: instruments)
    monkeypatch.setattr("src.trading.cli.DATA_DIR", tmp_path)
    monkeypatch.setattr("src.trading.session.DATA_DIR", tmp_path)


def test_cli_rejects_nonexistent_symbol_and_menu_uses_same_inventory(monkeypatch, tmp_path):
    _configure_paper(monkeypatch, tmp_path)
    runner = CliRunner()
    invalid = runner.invoke(cli, ["trade", "order", "buy", "2001", "1", "100", "--preview"])
    assert invalid.exit_code == 1
    assert "2001 不在" in invalid.output
    menu = runner.invoke(cli, ["trade", "menu"], input="2\n2330\n1\n100\ny\n4\n0\n")
    assert menu.exit_code == 0, menu.output
    assert "2330 台積電" in menu.output
    assert "等待成交" in menu.output


def test_dashboard_requires_valid_symbol_and_second_click(monkeypatch, tmp_path):
    _configure_paper(monkeypatch, tmp_path)
    app = AppTest.from_file("src/dashboard/app.py").run()
    assert not app.exception
    app.text_input[0].set_value("2001").run()
    assert "2001 不在" in app.error[0].value
    assert app.button("trade_preview").disabled
    app.text_input[0].set_value("2330").run()
    app.text_input[1].set_value("100").run()
    app.button("trade_preview").click().run()
    assert not app.exception
    assert any(item.value == "確認委託" for item in app.subheader)
    orders = CliRunner().invoke(cli, ["trade", "orders"])
    assert orders.output.strip() == "[]"
    app.button("trade_submit").click().run()
    assert not app.exception
    assert any("等待成交" in box.value for box in app.success)


class Action(Enum):
    Buy = "B"
    Sell = "S"


class OddLot(Enum):
    Common = 0
    Odd = 1


class Status(Enum):
    PartFilled = 2
    Filled = 3
    Submitted = 4


def test_kgi_funds_positions_and_cash_order_translation(monkeypatch):
    inventory = pd.DataFrame([{
        "Account": "0012345", "BrokerID": "9228", "CURRENCY": "TWD", "Symbol": "2330",
        "NETQTY0": "2000", "R_QTY0": "2000", "O_MATQTY0": "0",
        "AORDQTY0": "1000", "SALEQTY0": "1000", "RLPRICE": "100",
        "NETQTY9": "500", "R_QTY9": "300", "O_MATQTY9": "100",
        "AORDQTY9": "100", "SALEQTY9": "100",
    }])
    settlements = pd.DataFrame([{
        "Account": "0012345", "BrokerId": "9228", "CURRENCY": "TWD",
        "CSRPAMT1": "50", "CSRPAMT2": "-100", "CSRPAMT3": "0",
    }])
    raw = SimpleNamespace(
        order=SimpleNamespace(order_id="test", action=Action.Sell, symbol="2330",
                              odd_lot=OddLot.Odd, quantity=220, price=100),
        order_status=SimpleNamespace(status=Status.PartFilled, deals=[SimpleNamespace(quantity=100)],
                                     modified_quantity=120, modified_price=100),
    )
    adapter = KGIBroker.__new__(KGIBroker)
    adapter.mode = "live"
    adapter.branch = "9228"
    adapter.account_id = "12345"
    adapter.settlement_cash = money(1000)
    adapter.cash_entered_at = monotonic()
    adapter.sdk = SimpleNamespace(Action=Action, OddLot=OddLot,
                                  TimeInForce=SimpleNamespace(ROD=0), OrderCond=SimpleNamespace(CASH=0))
    adapter.api = SimpleNamespace(
        Account=SimpleNamespace(InventorySum=lambda unit: inventory,
                                SettleAmt=lambda **kwargs: settlements),
        Order=SimpleNamespace(
            get_trades=lambda all: {"test": raw, "無效單": []},
            contract=lambda fmt: {"2330": SimpleNamespace(bear_limit=90, bull_limit=110)},
        ),
    )
    state = adapter.snapshot()
    assert state.available_cash == 900
    assert state.positions["2330"].shares == 2500
    assert state.sellable("2330") == 1100
    assert state.sellable("2330", 1000) == 1000
    assert state.sellable("2330", 200) == 100
    assert state.orders[0].remaining == 120

    adapter.mode = "kgi-sim"
    odd_order = adapter.prepare(OrderDraft("2330", "sell", 10, money(100)), "alpha")
    regular_order = adapter.prepare(OrderDraft("2330", "buy", 2000, money(100)), "beta")
    assert (odd_order["qty"], odd_order["odd_lot"], odd_order["order_cond"]) == (10, OddLot.Odd, 0)
    assert (regular_order["qty"], regular_order["odd_lot"], regular_order["name"]) == (2, OddLot.Common, "beta")

    # The settlements query can finish before this broker fill is reflected in it.
    filled_buy = SimpleNamespace(
        order=SimpleNamespace(order_id="late-buy", action=Action.Buy, symbol="2330",
                              odd_lot=OddLot.Odd, quantity=8, price=100),
        order_status=SimpleNamespace(status=Status.Filled, deals=[SimpleNamespace(quantity=8, price=100)],
                                     modified_quantity=0, modified_price=100),
    )
    adapter.mode = "live"
    adapter.api.Order.get_trades = lambda all: {"late-buy": filled_buy}
    assert adapter.snapshot().available_cash == 80

    filled_buy.order_status.status = Status.Submitted
    filled_buy.order_status.deals = []
    filled_buy.order_status.modified_quantity = 8
    normalize = adapter._normalize

    def fill_during_snapshot(frozen_trade):
        filled_buy.order_status.deals.append(SimpleNamespace(quantity=8, price=100))
        filled_buy.order_status.modified_quantity = 0
        filled_buy.order_status.status = Status.Filled
        return normalize(frozen_trade)

    monkeypatch.setattr(adapter, "_normalize", fill_during_snapshot)
    in_flight = adapter.snapshot()
    assert in_flight.orders[0].status == "open"
    assert in_flight.available_cash == 80
