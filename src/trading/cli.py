"""Manual order entry, account queries and paper fill controls."""
from dataclasses import asdict
import json
import sqlite3

import click

from src.config import DATA_DIR
from src.trading.core import OrderDraft, TradeError, money
from src.trading.paper import PaperBroker
from src.trading.session import ENVIRONMENTS, open_trading


def emit(value):
    click.echo(json.dumps(value, ensure_ascii=False, indent=2, default=str, allow_nan=False))


def trading_service(ctx):
    return ctx.find_root().obj["trading"]


def trade_failure(error):
    message = str(error) if isinstance(error, TradeError) else "交易資料庫讀寫失敗，請先查詢委託狀態"
    return click.ClickException(message)


@click.group()
@click.option("--broker", type=click.Choice(list(ENVIRONMENTS)), default="paper",
              help="交易環境，預設本機模擬")
@click.option("--settlement-cash", help="凱基正式買進用，手動確認的中國信託交割戶台幣餘額")
@click.pass_context
def trade(ctx, broker, settlement_cash):
    """查詢帳戶或送出須手動確認的現股限價委託。"""
    if ctx.find_root().obj["market"] != "TW":
        raise click.ClickException("交易接頭僅支援台股")
    if ctx.invoked_subcommand == "menu":
        ctx.meta["trade_menu_broker"] = broker
        return
    try:
        ctx.find_root().obj["trading"] = ctx.with_resource(
            open_trading(broker, settlement_cash, data_dir=DATA_DIR)
        )
    except (TradeError, sqlite3.Error, OSError) as error:
        raise trade_failure(error) from None


@trade.command("menu")
@click.pass_context
def menu(ctx):
    """開啟中文買賣與帳務指令選單。"""
    from src.trading.menu import run_trade_menu

    run_trade_menu(data_dir=DATA_DIR, environment=ctx.meta["trade_menu_broker"])


@trade.command()
@click.pass_context
def account(ctx):
    """查詢現股庫存、估計可用資金與可賣股數。"""
    service = trading_service(ctx)
    try:
        state = service.broker.snapshot()
        emit({
            "environment": service.broker.mode, "account": service.broker.account_label,
            "available_cash": state.available_cash,
            "positions": {symbol: {**asdict(value), "available_to_sell": state.sellable(symbol)}
                          for symbol, value in state.positions.items()},
        })
    except (TradeError, sqlite3.Error, OSError) as error:
        raise trade_failure(error) from None


@trade.command()
@click.pass_context
def orders(ctx):
    """查詢委託與部分成交狀態。"""
    service = trading_service(ctx)
    try:
        emit([asdict(item) for item in service.broker.snapshot().orders])
    except (TradeError, sqlite3.Error, OSError) as error:
        raise trade_failure(error) from None


@trade.command()
@click.pass_context
def fills(ctx):
    """查詢成交，券商接頭提供當日成交。"""
    try:
        emit(trading_service(ctx).broker.fills())
    except (TradeError, sqlite3.Error, OSError) as error:
        raise trade_failure(error) from None


@trade.command()
@click.argument("side", type=click.Choice(["buy", "sell"]))
@click.argument("symbol")
@click.argument("shares", type=click.IntRange(min=1))
@click.argument("price")
@click.option("--preview", is_flag=True, help="只檢查並顯示委託草稿")
@click.pass_context
def order(ctx, side, symbol, shares, price, preview):
    """輸入方向、股票代號、股數及限價。"""
    service = trading_service(ctx)
    try:
        draft = OrderDraft(symbol, side, shares, money(price))
        emit(service.preview(draft))
        if preview:
            return
        click.confirm("確認送出這一筆委託？", abort=True)
        emit(asdict(service.submit(draft)))
    except (TradeError, sqlite3.Error, OSError) as error:
        raise trade_failure(error) from None


@trade.command()
@click.argument("order_id")
@click.pass_context
def cancel(ctx, order_id):
    """確認後取消指定委託。"""
    service = trading_service(ctx)
    try:
        item = next((row for row in service.broker.snapshot().orders if row.id == order_id), None)
        if item is None:
            raise TradeError("找不到此帳戶的委託")
        emit({"environment": service.broker.mode, "account": service.broker.account_label,
              **asdict(item)})
        click.confirm("確認取消這筆委託？", abort=True)
        emit(asdict(service.cancel(order_id)))
    except (TradeError, sqlite3.Error, OSError) as error:
        raise trade_failure(error) from None


@trade.command()
@click.argument("order_id")
@click.argument("shares", type=click.IntRange(min=1))
@click.argument("price")
@click.pass_context
def simulate_fill(ctx, order_id, shares, price):
    """指定成交股數與價格，測試本機模擬帳戶。"""
    service = trading_service(ctx)
    try:
        if not isinstance(service.broker, PaperBroker):
            raise TradeError("模擬成交僅供本機 paper 帳戶使用")
        emit(asdict(service.broker.fill(order_id, shares, price)))
    except (TradeError, sqlite3.Error, OSError) as error:
        raise trade_failure(error) from None


@trade.command()
@click.argument("tag", required=False)
@click.option("--reference", help="完成券商查證後記錄委託編號或券商回覆編號")
@click.pass_context
def reconcile(ctx, tag, reference):
    """查看待對帳委託，或在向券商查證後解除個別鎖定。"""
    service = trading_service(ctx)
    try:
        if service.broker.mode != "live":
            raise TradeError("正式委託對帳僅適用 live 帳戶")
        records = service.unresolved()
        if tag is None and reference is None:
            emit(records)
            return
        match = next((row for row in records if row["tag"] == tag), None)
        if match is None or not reference or not reference.strip():
            raise TradeError("請指定待查證代碼與券商查證結果")
        emit(match)
        click.confirm("你已向券商查證這筆委託並核對資金及庫存？", abort=True)
        service.resolve(tag, reference)
        click.echo("查證結果已登錄")
    except (TradeError, sqlite3.Error, OSError) as error:
        raise trade_failure(error) from None
