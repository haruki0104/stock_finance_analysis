"""Interactive terminal menu backed by the same service as the dashboard."""
import sqlite3

import click

from src.trading.core import OPEN, OrderDraft, TradeError, money
from src.trading.instruments import InstrumentError, lookup_instrument
from src.trading.paper import PaperBroker
from src.trading.session import DIRECTIONS, ENVIRONMENTS, ORDER_LABELS, open_trading


def _list_orders(orders):
    for order in orders:
        draft = order.draft
        ref = order.id or order.tag
        label = ORDER_LABELS.get(order.status, order.status)
        click.echo(f"{ref}  {draft.symbol}  {DIRECTIONS[draft.side]} "
                   f"{draft.shares:,} 股 @ {draft.price} 元  已成交 {order.filled_shares:,} 股  {label}")
    if not orders:
        click.echo("沒有符合的委託。")


def _order_form(side, environment):
    symbol = click.prompt("股票代號", type=str).strip()
    item = lookup_instrument(symbol)
    click.echo(f"{item.symbol} {item.name} · {item.market}")
    shares = click.prompt("股數（1 張為 1,000 股）", type=click.IntRange(min=1))
    limit = click.prompt("每股限價（元）", type=str)
    cash = None
    if side == "buy" and environment == "kgi-live":
        cash = click.prompt("中國信託交割戶目前台幣餘額", type=str)
    return OrderDraft(symbol, side, shares, money(limit)), cash


def run_trade_menu(data_dir=None, environment="paper"):
    choices = {"1": "帳戶與庫存", "2": "買進", "3": "賣出", "4": "委託", "5": "成交",
               "6": "撤單", "7": "模擬成交", "8": "切換交易環境", "0": "返回"}
    while True:
        click.echo(f"\n台股現股交易 · {ENVIRONMENTS[environment]} · 凱基／中國信託")
        click.echo("  ".join(f"[{code}] {label}" for code, label in choices.items()
                             if code != "7" or environment == "paper"))
        choice = click.prompt("選擇操作", type=str, default="1").strip()
        if choice == "0":
            return
        if choice == "8":
            env_choices = {"1": "paper", "2": "kgi-sim", "3": "kgi-live"}
            click.echo("[1] 本機模擬  [2] 凱基測試  [3] 凱基正式")
            environment = env_choices[click.prompt("選擇交易環境", type=click.Choice(list(env_choices)))]
            continue
        if choice not in choices or (choice == "7" and environment != "paper"):
            click.echo("請輸入畫面中的選項編號。")
            continue
        try:
            draft, cash = None, None
            if choice in {"2", "3"}:
                draft, cash = _order_form("buy" if choice == "2" else "sell", environment)
            with open_trading(environment, settlement_cash=cash, data_dir=data_dir) as service:
                broker = service.broker
                if draft is not None:
                    details = service.preview(draft)
                    click.echo(f"{ENVIRONMENTS[environment]} · {details['account']}")
                    click.echo(f"{DIRECTIONS[draft.side]} {draft.symbol} {details['name']} "
                               f"（{details['market']}）{draft.shares:,} 股 @ {draft.price} 元")
                    click.echo(f"委託金額 {draft.gross:,.2f} 元 · 預估費用 {draft.fees:,.2f} 元")
                    if click.confirm("確認送出這筆委託？"):
                        _list_orders([service.submit(draft)])
                    continue
                if choice == "5":
                    fills = broker.fills()
                    for entry in fills:
                        click.echo(f"{entry['filled_at']}  {entry['order_id']}  {entry['symbol']}  "
                                   f"{DIRECTIONS[entry['side']]} {entry['shares']:,} 股 @ {entry['price']} 元")
                    if not fills:
                        click.echo("目前沒有成交。")
                    continue
                account = broker.snapshot()
                if choice == "1":
                    cash = account.available_cash
                    available = f"{cash:,.2f} 元" if cash is not None else "未取得"
                    click.echo(f"{broker.account_label} · 估計可用資金 {available}")
                    for symbol, position in sorted(account.positions.items()):
                        click.echo(f"{symbol}  持有 {position.shares:,} 股  可賣 {account.sellable(symbol):,} 股")
                    if not account.positions:
                        click.echo("目前沒有持股。")
                elif choice == "4":
                    _list_orders(account.orders)
                else:
                    pending = {row.id: row for row in account.orders if row.id and row.status in OPEN}
                    _list_orders(list(pending.values()))
                    if not pending:
                        continue
                    order_id = click.prompt("委託單號", type=click.Choice(list(pending)))
                    if choice == "6":
                        cancellation = service.preview_cancel(order_id, expected=pending[order_id])
                        if click.confirm("確認撤銷這筆委託？"):
                            _list_orders([service.cancel(cancellation)])
                    if choice == "7" and isinstance(broker, PaperBroker):
                        order = pending[order_id]
                        shares = click.prompt("模擬成交股數", type=click.IntRange(min=1, max=order.remaining))
                        price = money(click.prompt("模擬成交價", type=str, default=str(order.draft.price)))
                        _list_orders([broker.fill(order_id, shares, price)])
        except (TradeError, InstrumentError, OSError, sqlite3.Error) as error:
            message = str(error) if isinstance(error, (TradeError, InstrumentError)) else "本機交易資料讀取失敗"
            click.echo(f"無法執行 · {message}", err=True)
