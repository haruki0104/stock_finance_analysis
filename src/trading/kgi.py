"""KGI SuperPy adapter for Taiwan cash-equity orders."""
from decimal import Decimal
from copy import copy
from hashlib import sha256
import os
from time import monotonic, sleep
from types import SimpleNamespace

from src.config import SHARE_LOT_SIZE
from src.trading.core import Account, OPEN, Order, OrderDraft, Position, TradeError, fees_for_gross, money


KGI_STATUS = {
    "Submitted": "open", "Filled": "filled", "PartFilled": "partial",
    "Cancelled": "cancelled", "PartFilled_Cancelled": "cancelled",
    "Pending": "pending", "Failed": "rejected",
}


def _required(name):
    value = os.environ.get(name)
    if not value:
        raise TradeError(f"請在本機設定 {name}")
    return value


def _amount(value):
    return money(str(value).strip().replace(",", ""))


def _shares(value):
    number = _amount(value)
    if number < 0 or number != int(number):
        raise TradeError("凱基回傳的股數無法核對")
    return int(number)


def _inventory_lot(row, suffix):
    held = max(0, int(_amount(row[f"NETQTY{suffix}"])))
    prior = max(0, int(_amount(row[f"R_QTY{suffix}"]) - _amount(row[f"O_MATQTY{suffix}"])))
    available = max(0, int(min(_amount(row[f"SALEQTY{suffix}"]), _amount(row[f"AORDQTY{suffix}"]))))
    return held, min(held, prior), min(held, prior, available)


def _trade_snapshot(raw):
    # The SDK mutates Trade objects from its callback thread. Capture a single view for the ledger.
    order, status = copy(raw.order), copy(raw.order_status)
    status.deals = tuple(copy(deal) for deal in status.deals)
    operations = tuple(copy(operation) for operation in getattr(raw, "operations", ()))
    return SimpleNamespace(order=order, order_status=status, operations=operations)


class KGIBroker:
    def __init__(self, live=False, settlement_cash=None):
        self.mode = "live" if live else "kgi-sim"
        self.settlement_cash = settlement_cash
        self.cash_entered_at = monotonic()
        account = _required("KGI_ACCOUNT")
        person = _required("KGI_PERSON_ID")
        password = _required("KGI_PASSWORD")
        try:
            import kgisuperpy as sdk
        except ImportError:
            raise TradeError("凱基接頭需要安裝 kgisuperpy") from None
        except OSError as error:
            if "libCGCrypt.so" in str(error):
                raise TradeError("凱基 SuperPy 缺少 Linux 憑證元件 libCGCrypt.so，請依官方指引安裝") from None
            raise TradeError("凱基接頭需要安裝 SuperPy 和凱基憑證元件") from None

        self.sdk = sdk
        try:
            self.api = sdk.login(person, password, not live)
            self.api.set_Account(account)
            selected = self.api.login_info()["證券"]
            if str(selected["account"]).lstrip("0") != account.lstrip("0"):
                raise ValueError("account mismatch")
            self.account_id = str(selected["account"]).lstrip("0")
            self.branch = str(selected["broker_id"]).lstrip("0")
        except Exception:
            self.close()
            raise TradeError("凱基登入或證券帳戶驗證失敗，請確認憑證、環境與權限") from None
        self.account_label = "凱基 ****" + self.account_id[-4:]
        self.journal_key = sha256(f"{self.branch}-{self.account_id}".encode()).hexdigest()[:24]

    def close(self):
        if hasattr(self, "api") and self.api is not None:
            try:
                self.api.logout()
            except Exception:
                pass

    def _check_row(self, row, branch_field):
        if (str(row["Account"]).lstrip("0") != self.account_id
                or str(row[branch_field]).lstrip("0") != self.branch):
            raise TradeError("凱基帳務資料的帳戶或分公司無法核對")

    def _positions(self):
        table = self.api.Account.InventorySum("B")
        if table is None or not hasattr(table, "to_dict"):
            raise TradeError("無法確認凱基現股庫存")
        positions = {}
        for row in table.to_dict("records"):
            self._check_row(row, "BrokerID")
            if row["CURRENCY"] != "TWD":
                continue
            regular, regular_prior, regular_limit = _inventory_lot(row, "0")
            odd, odd_prior, odd_limit = _inventory_lot(row, "9")
            held = regular + odd
            if held == 0:
                continue
            symbol = str(row["Symbol"]).strip()
            if symbol in positions:
                raise TradeError("凱基回傳重複的庫存資料")
            price = _amount(row["RLPRICE"])
            positions[symbol] = Position(
                held, regular_prior + odd_prior, price if price > 0 else None,
                regular_limit + odd_limit, odd_limit, regular_limit,
            )
        return positions

    def _cash(self):
        if self.mode == "kgi-sim":
            return money(1_000_000)
        if self.settlement_cash is None:
            return None
        if monotonic() - self.cash_entered_at > 120:
            raise TradeError("中國信託餘額已超過兩分鐘，請重新核對後預覽")
        table = self.api.Account.SettleAmt(FType="SS")
        required = {"Account", "BrokerId", "CURRENCY", "CSRPAMT1", "CSRPAMT2", "CSRPAMT3"}
        if table is None or not required.issubset(table.columns):
            raise TradeError("凱基未提供可核對的台幣交割資料")
        if table.empty:
            return self.settlement_cash
        rows = [row for row in table.to_dict("records") if row["CURRENCY"] == "TWD"]
        if len(rows) != 1:
            raise TradeError("凱基未提供可核對的台幣交割資料")
        row = rows[0]
        self._check_row(row, "BrokerId")
        # The SDK reports payables as negative. Do not credit expected proceeds.
        payable_reserve = sum(max(Decimal(0), -_amount(row[f"CSRPAMT{i}"])) for i in range(1, 4))
        return max(Decimal(0), self.settlement_cash - payable_reserve)

    def _trades(self):
        data = self.api.Order.get_trades(True)
        if not isinstance(data, dict):
            raise TradeError("凱基未回傳可核對的委託紀錄")
        return {key: raw for key, raw in data.copy().items() if key != "無效單"}

    @staticmethod
    def _lot(order):
        return SHARE_LOT_SIZE if order.odd_lot.name in {"Common", "Fixing"} else 1

    @classmethod
    def _normalize(cls, trade, draft=None, tag=None):
        info, status = trade.order, trade.order_status
        quantity = _shares(info.quantity) * cls._lot(info)
        filled = sum(_shares(deal.quantity) * cls._lot(info) for deal in status.deals)
        status_name = getattr(status.status, "name", "")
        state = KGI_STATUS.get(status_name, "unknown")
        if not status_name:
            operation = next((op for op in reversed(trade.operations) if op.task.name == "NewOrder"), None)
            if operation is not None:
                state = KGI_STATUS.get(operation.status.name, "pending")
        if draft is None:
            action = {"Buy": "buy", "Sell": "sell"}.get(info.action.name)
            modified = status.modified_price
            price = modified if isinstance(modified, (int, float)) and modified > 0 else info.price
            shares = quantity
            if state in {"open", "partial"} and status.modified_quantity is not None:
                shares = _shares(status.modified_quantity) * cls._lot(info) + filled
            draft = OrderDraft(str(info.symbol), action, shares, money(price))
        if state == "filled":
            filled = draft.shares
        order_id = str(info.order_id or "")
        return Order(order_id if order_id != "0000" else "", tag or str(getattr(info, "name", "") or ""),
                     draft, state, min(draft.shares, filled))

    def snapshot(self):
        try:
            positions = self._positions()
            cash = self._cash()
            orders = []
            for live_trade in self._trades().values():
                raw = _trade_snapshot(live_trade)
                buy_shares = 0
                if raw.order.action.name == "Buy" and cash is not None:
                    deals = raw.order_status.deals
                    if getattr(raw.order_status.status, "name", "") in {"Filled", "PartFilled"} and not deals:
                        cash = None
                    elif deals:
                        buy_shares = sum(_shares(deal.quantity) * self._lot(raw.order) for deal in deals)
                        gross = sum(_shares(deal.quantity) * self._lot(raw.order) * _amount(deal.price)
                                    for deal in deals)
                        # Settlement data may predate these executions. Reserve them even if counted there.
                        cash -= gross + fees_for_gross("buy", gross, str(raw.order.symbol))
                try:
                    order = self._normalize(raw)
                except TradeError:
                    state = KGI_STATUS.get(getattr(raw.order_status.status, "name", ""), "unknown")
                    if state in OPEN:
                        if raw.order.action.name == "Buy":
                            cash = None
                        elif raw.order.symbol in positions:
                            position = positions[raw.order.symbol]
                            positions[raw.order.symbol] = Position(position.shares, 0, position.mark)
                    continue
                if order.draft.side == "buy" and order.filled_shares > buy_shares:
                    cash = None
                orders.append(order)
            return Account(cash, positions, orders)
        except TradeError:
            raise
        except Exception:
            raise TradeError("凱基庫存、交割或委託資料讀取失敗") from None

    def _check_live_enabled(self):
        if self.mode == "live" and os.environ.get("KGI_LIVE_ENABLED") != "1":
            raise TradeError("正式送單或撤單前，請先完成凱基測試並設定 KGI_LIVE_ENABLED")

    def prepare(self, draft, tag):
        self._check_live_enabled()
        try:
            contract = self.api.Order.contract("dic").get(draft.symbol)
        except Exception:
            raise TradeError("目前無法查詢凱基商品檔") from None
        if contract is None:
            raise TradeError("凱基商品檔查無此代號")
        floor, ceiling = _amount(contract.bear_limit), _amount(contract.bull_limit)
        if 0 < floor <= ceiling and not floor <= draft.price <= ceiling:
            raise TradeError(f"限價超過凱基商品檔當日範圍（{floor}～{ceiling} 元）")
        sdk = self.sdk
        odd = draft.shares < SHARE_LOT_SIZE
        return {
            "action": sdk.Action.Buy if draft.side == "buy" else sdk.Action.Sell,
            "symbol": draft.symbol,
            "qty": draft.shares if odd else draft.shares // SHARE_LOT_SIZE,
            "price": float(draft.price),
            "time_in_force": sdk.TimeInForce.ROD,
            "order_cond": sdk.OrderCond.CASH,
            "odd_lot": sdk.OddLot.Odd if odd else sdk.OddLot.Common,
            "name": tag,
        }

    def submit(self, draft, tag, prepared=None):
        params = prepared or self.prepare(draft, tag)
        try:
            raw = self.api.Order.create_order(**params)
            deadline = monotonic() + 2
            result = self._normalize(raw, draft, tag)
            while result.status in {"pending", "unknown"} and monotonic() < deadline:
                sleep(0.1)
                result = self._normalize(raw, draft, tag)
                if result.status in {"pending", "unknown"}:
                    matches = [item for item in self._trades().values()
                               if getattr(item.order, "name", "") == tag]
                    if len(matches) == 1:
                        result = self._normalize(matches[0], draft, tag)
            return result
        except Exception:
            raise TradeError(f"凱基委託 {tag} 結果未明，請先查單，避免重送") from None

    def cancel(self, order_id):
        self._check_live_enabled()
        try:
            raw = self._trades().get(order_id)
            if raw is None or self._normalize(raw).status not in OPEN:
                raise TradeError("找不到可撤銷的凱基委託")
            return self._normalize(self.api.Order.cancel_order(order_id))
        except TradeError:
            raise
        except Exception:
            raise TradeError("凱基撤單結果未明，請先查單") from None

    def fills(self):
        try:
            return [
                {"order_id": order_id, "symbol": raw.order.symbol,
                 "side": "buy" if raw.order.action.name == "Buy" else "sell",
                 "shares": _shares(deal.quantity) * self._lot(raw.order),
                 "price": deal.price, "filled_at": str(deal.ts)}
                for order_id, raw in self._trades().items() for deal in raw.order_status.deals
            ]
        except Exception:
            raise TradeError("無法取得凱基成交回報") from None
