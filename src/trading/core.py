from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from decimal import Decimal, ROUND_UP
from datetime import datetime
import fcntl
import sqlite3
from typing import Protocol
from uuid import uuid4
from zoneinfo import ZoneInfo

from src.config import SHARE_LOT_SIZE, TAX_RATE, TRADING_FEE_RATE
from src.trading.instruments import InstrumentError, SYMBOL_FORMAT, lookup_instrument


TAIPEI = ZoneInfo("Asia/Taipei")
OPEN = {"pending", "open", "partial", "unknown"}


class TradeError(ValueError):
    """A user-facing failure with no credential or account details."""


def money(value):
    try:
        amount = Decimal(str(value))
        if amount.is_finite():
            return amount
    except ArithmeticError:
        pass
    raise TradeError("金額必須是有限數字")


def fees(side, shares, price, symbol):
    gross = shares * price
    commission = (gross * money(TRADING_FEE_RATE)).to_integral_value(rounding=ROUND_UP)
    tax_rate = Decimal("0.001") if symbol.startswith("00") else money(TAX_RATE)
    tax = (gross * tax_rate).to_integral_value(rounding=ROUND_UP) if side == "sell" else 0
    # Use a conservative minimum for available-cash calculations.
    return max(Decimal(20), commission) + tax


@dataclass(frozen=True)
class OrderDraft:
    symbol: str
    side: str
    shares: int
    price: Decimal

    def __post_init__(self):
        if not SYMBOL_FORMAT.fullmatch(self.symbol):
            raise TradeError("首版僅支援台股四碼普通股與純數字 00 開頭的 ETF")
        if self.side not in {"buy", "sell"} or type(self.shares) is not int or self.shares < 1:
            raise TradeError("請指定買進或賣出及正整數股數")
        if self.shares >= SHARE_LOT_SIZE and self.shares % SHARE_LOT_SIZE:
            raise TradeError("請將整張與零股拆成兩筆委託")
        price = money(self.price)
        if price <= 0 or price > 100_000 or price != price.quantize(Decimal("0.01")):
            raise TradeError("請輸入大於 0 且最多兩位小數的限價")
        object.__setattr__(self, "price", price)

    @property
    def gross(self):
        return self.shares * self.price

    @property
    def fees(self):
        return fees(self.side, self.shares, self.price, self.symbol)


@dataclass(frozen=True)
class Position:
    shares: int
    sellable: int
    mark: Decimal | None = None
    broker_sell_limit: int | None = None
    broker_odd_sell_limit: int | None = None
    broker_round_sell_limit: int | None = None


@dataclass(frozen=True)
class Order:
    id: str
    tag: str
    draft: OrderDraft
    status: str
    filled_shares: int = 0

    @property
    def remaining(self):
        return self.draft.shares - self.filled_shares


@dataclass(frozen=True)
class Account:
    cash: Decimal | None
    positions: dict[str, Position]
    orders: list[Order]

    @property
    def available_cash(self):
        if self.cash is None:
            return None
        reserve = sum(
            item.remaining * item.draft.price
            + fees("buy", item.remaining, item.draft.price, item.draft.symbol)
            for item in self.orders
            if item.status in OPEN and item.draft.side == "buy" and item.remaining > 0
        )
        return max(Decimal(0), self.cash - reserve)

    def sellable(self, symbol, order_shares=None):
        position = self.positions.get(symbol, Position(0, 0))
        reserved = sum(
            item.remaining for item in self.orders
            if item.status in OPEN and item.draft.side == "sell" and item.draft.symbol == symbol
        )
        sellable = max(0, position.sellable - reserved)
        if position.broker_sell_limit is not None:
            sellable = min(sellable, position.broker_sell_limit)
        if order_shares is not None:
            lot_limit = (position.broker_odd_sell_limit if order_shares < SHARE_LOT_SIZE
                         else position.broker_round_sell_limit)
            if lot_limit is not None:
                sellable = min(sellable, lot_limit)
        return sellable


class Broker(Protocol):
    mode: str
    account_label: str

    def snapshot(self) -> Account: ...
    def prepare(self, draft: OrderDraft, tag: str): ...
    def submit(self, draft: OrderDraft, tag: str, prepared=None) -> Order: ...
    def cancel(self, order_id: str) -> Order: ...
    def fills(self) -> list[dict]: ...


class TradingService:
    def __init__(self, broker: Broker, journal_path, max_notional=None, instrument_lookup=None):
        self.broker = broker
        self.journal_path = journal_path
        self.max_notional = max_notional
        self.instrument_lookup = instrument_lookup or lookup_instrument

    def preview(self, draft):
        try:
            instrument = self.instrument_lookup(draft.symbol)
        except InstrumentError as error:
            raise TradeError(str(error)) from None
        if self.broker.mode == "live":
            if self.max_notional is None or self.max_notional <= 0:
                raise TradeError("正式下單需先設定正數 TRADE_MAX_NOTIONAL")
            if draft.gross + draft.fees > self.max_notional:
                raise TradeError("委託金額含預估費用超過單筆上限")
        snapshot = self.broker.snapshot()
        sellable = snapshot.sellable(draft.symbol, draft.shares)
        if draft.side == "sell" and draft.shares > sellable:
            raise TradeError(f"可賣股數不足（此委託可賣 {sellable:,} 股）")
        available = snapshot.available_cash
        if draft.side == "buy" and (available is None or draft.gross + draft.fees > available):
            raise TradeError("無法確認有足夠可用資金")
        return {
            "environment": self.broker.mode, "account": self.broker.account_label,
            "name": instrument.name, "market": instrument.market,
            **asdict(draft), "notional": draft.gross, "estimated_fees": draft.fees,
            "available_cash": available, "sellable_shares": sellable,
        }

    @contextmanager
    def locked(self):
        self.journal_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self.journal_path.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    @contextmanager
    def journal(self):
        with closing(sqlite3.connect(self.journal_path)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS submissions ("
                "tag TEXT PRIMARY KEY, trade_date TEXT, symbol TEXT, side TEXT, "
                "shares INTEGER, price TEXT, broker_id TEXT)"
            )
            yield db

    def submit(self, draft):
        with self.locked():
            if self.broker.mode != "live":
                self.preview(draft)
                return self.broker.submit(draft, uuid4().hex[:6])
            account = self.broker.snapshot()
            day = datetime.now(TAIPEI).date().isoformat()
            tag = uuid4().hex[:6]
            with self.journal() as db:
                for old_tag, trade_date, symbol, side, shares, price in db.execute(
                    "SELECT tag, trade_date, symbol, side, shares, price FROM submissions "
                    "WHERE broker_id IS NULL"
                ).fetchall():
                    expected = OrderDraft(symbol, side, shares, money(price))
                    matches = [
                        item for item in account.orders
                        if item.tag == old_tag and item.draft == expected
                        and item.id and item.status != "unknown"
                    ]
                    if day != trade_date or len(matches) != 1:
                        raise TradeError(f"委託 {old_tag} 尚未對帳，已暫停新增實單，請向券商確認")
                    db.execute("UPDATE submissions SET broker_id=? WHERE tag=?", (matches[0].id, old_tag))
                self.preview(draft)
                prepared = self.broker.prepare(draft, tag)
                db.execute(
                    "INSERT INTO submissions VALUES (?, ?, ?, ?, ?, ?, NULL)",
                    (tag, day, draft.symbol, draft.side, draft.shares, str(draft.price)),
                )
            # Commit the intent before making the remote call. Never retry an ambiguous send.
            try:
                order = self.broker.submit(draft, tag, prepared)
            except Exception:
                raise TradeError(f"委託 {tag} 送出結果未明，請先查詢券商委託紀錄") from None
            if order.status == "rejected":
                with self.journal() as db:
                    db.execute("UPDATE submissions SET broker_id=? WHERE tag=?",
                               (order.id or f"rejected:{tag}", tag))
            elif order.id and order.status not in {"pending", "unknown"}:
                with self.journal() as db:
                    db.execute("UPDATE submissions SET broker_id=? WHERE tag=?", (order.id, tag))
            return order

    def cancel(self, order_id):
        with self.locked():
            return self.broker.cancel(order_id)

    def unresolved(self):
        with self.locked(), self.journal() as db:
            rows = db.execute(
                "SELECT tag, trade_date, symbol, side, shares, price FROM submissions WHERE broker_id IS NULL"
            )
            return [dict(zip(("tag", "date", "symbol", "side", "shares", "price"), row)) for row in rows]

    def resolve(self, tag, reference):
        if self.broker.mode != "live" or not reference.strip():
            raise TradeError("此操作需使用正式帳戶並保留券商查證結果")
        with self.locked(), self.journal() as db:
            result = db.execute(
                "UPDATE submissions SET broker_id=? WHERE tag=? AND broker_id IS NULL",
                (f"verified:{reference.strip()}", tag),
            )
            if result.rowcount != 1:
                raise TradeError("找不到待查證委託")
