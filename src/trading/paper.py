from contextlib import closing, contextmanager
from collections import defaultdict
from datetime import datetime
from uuid import uuid4
import sqlite3

from src.trading.core import Account, OPEN, Order, OrderDraft, Position, TAIPEI, TradeError, fees_for_gross, money


def trading_day():
    return datetime.now(TAIPEI).date().isoformat()


def _reserve(draft, filled, gross, paid):
    remaining = (draft.shares - filled) * draft.price
    return remaining + max(0, fees_for_gross("buy", gross + remaining, draft.symbol) - paid)


class PaperBroker:
    mode = "paper"
    account_label = "本機模擬"

    def __init__(self, path, initial_cash=1_000_000):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self.transaction() as db:
            db.execute("CREATE TABLE IF NOT EXISTS cash (id INTEGER PRIMARY KEY, amount TEXT)")
            db.execute("INSERT OR IGNORE INTO cash VALUES (1, ?)", (str(money(initial_cash)),))
            db.execute(
                "CREATE TABLE IF NOT EXISTS positions "
                "(symbol TEXT PRIMARY KEY, shares INTEGER, mark TEXT)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS orders (id TEXT PRIMARY KEY, tag TEXT, "
                "symbol TEXT, side TEXT, shares INTEGER, price TEXT, status TEXT, filled INTEGER, created_date TEXT)"
            )
            if "created_date" not in {column["name"] for column in db.execute("PRAGMA table_info(orders)")}:
                db.execute("ALTER TABLE orders ADD COLUMN created_date TEXT")
            db.execute(
                "CREATE TABLE IF NOT EXISTS fills (order_id TEXT, symbol TEXT, side TEXT, "
                "shares INTEGER, price TEXT, fees TEXT, filled_at TEXT)"
            )

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            yield db

    @staticmethod
    def _expire(db):
        db.execute("UPDATE orders SET status='expired' WHERE status IN ('open', 'partial') "
                   "AND (created_date IS NULL OR created_date < ?)", (trading_day(),))

    @staticmethod
    def _order(row, execution=None):
        draft = OrderDraft(row["symbol"], row["side"], row["shares"], money(row["price"]))
        reserve = None
        if execution is not None and draft.side == "buy" and row["status"] in OPEN:
            reserve = _reserve(draft, row["filled"], *execution)
        return Order(row["id"], row["tag"], draft, row["status"], row["filled"], reserve)

    def _snapshot(self, db):
        self._expire(db)
        executions = defaultdict(lambda: (money(0), money(0)))
        for row in db.execute(
            "SELECT fills.* FROM fills JOIN orders ON fills.order_id=orders.id "
            "WHERE orders.side='buy' AND orders.status IN ('open', 'partial')"
        ):
            gross, paid = executions[row["order_id"]]
            executions[row["order_id"]] = gross + money(row["price"]) * row["shares"], paid + money(row["fees"])
        return Account(
            money(db.execute("SELECT amount FROM cash WHERE id=1").fetchone()["amount"]),
            {row["symbol"]: Position(row["shares"], row["shares"], money(row["mark"]))
             for row in db.execute("SELECT * FROM positions WHERE shares > 0")},
            [self._order(row, executions[row["id"]]) for row in db.execute("SELECT * FROM orders ORDER BY rowid")],
        )

    def snapshot(self):
        with self.transaction() as db:
            return self._snapshot(db)

    def prepare(self, draft, tag):
        return None

    def submit(self, draft, tag, prepared=None):
        with self.transaction() as db:
            snapshot = self._snapshot(db)
            if draft.side == "buy" and draft.gross + draft.fees > snapshot.available_cash:
                raise TradeError("模擬可用資金不足")
            if draft.side == "sell" and draft.shares > snapshot.sellable(draft.symbol):
                raise TradeError("模擬可賣股數不足")
            order_id = uuid4().hex[:12]
            db.execute("INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, 'open', 0, ?)", (
                order_id, tag, draft.symbol, draft.side, draft.shares, str(draft.price), trading_day(),
            ))
            return Order(order_id, tag, draft, "open")

    def _active_order(self, db, order_id):
        self._expire(db)
        row = db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if row is None:
            raise TradeError("找不到模擬委託")
        order = self._order(row)
        if order.status not in OPEN:
            raise TradeError("委託已結束")
        return order

    def cancel(self, order_id):
        with self.transaction() as db:
            order = self._active_order(db, order_id)
            db.execute("UPDATE orders SET status='cancelled' WHERE id=?", (order_id,))
            return Order(order.id, order.tag, order.draft, "cancelled", order.filled_shares)

    def fill(self, order_id, shares, price):
        """Manually simulate an execution at a limit-compatible price."""
        price = money(price)
        with self.transaction() as db:
            order = self._active_order(db, order_id)
            draft = order.draft
            buy = draft.side == "buy"
            if shares < 1 or shares > order.remaining or price <= 0:
                raise TradeError("模擬成交價格或股數無效")
            if (buy and price > draft.price) or (not buy and price < draft.price):
                raise TradeError("模擬成交價格超出委託限價")
            account = self._snapshot(db)
            held = account.positions.get(draft.symbol, Position(0, 0)).shares
            gross = shares * price
            prior_gross = prior_paid = money(0)
            for fill in db.execute("SELECT shares, price, fees FROM fills WHERE order_id=?", (order_id,)):
                prior_gross += money(fill["price"]) * fill["shares"]
                prior_paid += money(fill["fees"])
            cost = max(0, fees_for_gross(draft.side, prior_gross + gross, draft.symbol) - prior_paid)
            new_cash = account.cash - gross - cost if buy else account.cash + gross - cost
            new_held = held + shares if buy else held - shares
            filled = order.filled_shares + shares
            status = "filled" if filled == draft.shares else "partial"
            new_order = Order(order.id, order.tag, draft, status, filled)
            other_orders = [item for item in account.orders if item.id != order_id]
            updated = Account(new_cash, account.positions, other_orders + [new_order])
            if new_cash < 0 or new_held < 0:
                raise TradeError("模擬成交將導致現金或庫存不足")
            if buy:
                # The cash reservation includes the commission on the outstanding quantity.
                other_cash = Account(account.cash, account.positions, other_orders).available_cash
                remaining_reserve = (
                    _reserve(draft, filled, prior_gross + gross, prior_paid + cost)
                    if new_order.remaining else 0
                )
                if gross + cost + remaining_reserve > other_cash:
                    raise TradeError("模擬成交後的資金不足以保留剩餘委託")
            db.execute("UPDATE cash SET amount=? WHERE id=1", (str(updated.cash),))
            db.execute(
                "INSERT INTO positions VALUES (?, ?, ?) ON CONFLICT(symbol) DO UPDATE SET "
                "shares=excluded.shares, mark=excluded.mark",
                (draft.symbol, new_held, str(price)),
            )
            db.execute("UPDATE orders SET status=?, filled=? WHERE id=?", (status, filled, order.id))
            db.execute("INSERT INTO fills VALUES (?, ?, ?, ?, ?, ?, ?)", (
                order.id, draft.symbol, draft.side, shares, str(price), str(cost),
                datetime.now(TAIPEI).isoformat(),
            ))
            return new_order

    def fills(self):
        with self.transaction() as db:
            return [dict(row) for row in db.execute("SELECT * FROM fills ORDER BY rowid")]
