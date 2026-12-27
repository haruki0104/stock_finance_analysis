"""Optional SinoPac adapter using the official Shioaji Python SDK."""
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import os

from src.config import SHARE_LOT_SIZE
from src.trading.core import Account, OPEN, Order, OrderDraft, Position, TAIPEI, TradeError, fees, money


STATUS = {
    "PendingSubmit": "pending", "PreSubmitted": "open", "Submitted": "open",
    "PartFilled": "partial", "Filled": "filled", "Cancelled": "cancelled",
    "Failed": "rejected", "Inactive": "rejected",
}


def _enum(value):
    return getattr(value, "value", value)


def _required(name):
    value = os.environ.get(name)
    if not value:
        raise TradeError(f"請在本機設定 {name}")
    return value


class ShioajiBroker:
    def __init__(self, live=False):
        try:
            import shioaji as sdk
        except ImportError:
            raise TradeError("永豐接頭需另行安裝 Shioaji SDK") from None

        self.mode = "live" if live else "sinopac-sim"
        api_key = _required("SHIOAJI_API_KEY")
        secret_key = _required("SHIOAJI_SECRET_KEY")
        account_id = _required("SHIOAJI_ACCOUNT")
        self.sdk = sdk
        try:
            self.api = sdk.Shioaji(simulation=not live)
            accounts = self.api.login(api_key=api_key, secret_key=secret_key)
            self.account = next(
                (account for account in accounts if self._key(account) == account_id
                 and _enum(account.account_type) == "S"),
                None,
            )
        except Exception:
            self.close()
            raise TradeError("永豐登入或合約初始化失敗，請確認本機憑證與權限") from None
        if self.account is None:
            self.close()
            raise TradeError("找不到指定的永豐證券帳戶")
        self.account_label = "****" + str(self.account.account_id)[-4:]
        self.journal_key = sha256(account_id.encode()).hexdigest()[:24]

    @staticmethod
    def _key(account):
        return f"{account.broker_id}-{account.account_id}"

    def close(self):
        if hasattr(self, "api"):
            try:
                self.api.logout()
            except Exception:
                pass

    def _trades(self):
        self.api.update_status(self.account)
        trades = self.api.list_trades()
        if any(item.order.account is None for item in trades):
            raise TradeError("券商委託缺少帳戶資訊，無法核對")
        return [
            item for item in trades if self._key(item.order.account) == self._key(self.account)
        ]

    @staticmethod
    def _unit(trade):
        return SHARE_LOT_SIZE if _enum(trade.order.order_lot) in {"Common", "Fixing"} else 1

    def _normalize(self, trade, draft=None, tag=None):
        order, state = trade.order, trade.status
        unit = self._unit(trade)
        filled = int(state.deal_quantity) * unit
        shares = int(state.order_quantity or order.quantity) * unit
        status = STATUS.get(_enum(state.status), "unknown")
        if draft is None:
            price = state.modified_price or order.price
            draft = OrderDraft(str(trade.contract.code), _enum(order.action).lower(), shares, money(price))
        return Order(str(state.id or ""), tag or str(getattr(order, "custom_field", "") or ""),
                     draft, status, filled)

    def _cash(self):
        if self.mode == "sinopac-sim":
            # The vendor sandbox does not provide bank balance or settlement APIs.
            return money(1_000_000)
        try:
            balance = self.api.account_balance(account=self.account)
            if (balance.errmsg or not balance.date
                    or datetime.fromisoformat(str(balance.date)).date() != datetime.now(TAIPEI).date()):
                return None
            settlements = self.api.settlements(self.account)
            if {row.T for row in settlements} != {0, 1, 2}:
                return None
            # Reserve all unsettled amounts conservatively and never count anticipated proceeds.
            return max(Decimal(0), money(balance.acc_balance) - sum(
                abs(money(row.amount)) for row in settlements
            ))
        except Exception:
            return None

    def snapshot(self):
        try:
            positions = {}
            for row in self.api.list_positions(self.account, unit=self.sdk.Unit.Share):
                if _enum(row.cond) == "Cash" and _enum(row.direction) == "Buy":
                    previous = positions.get(str(row.code), Position(0, 0))
                    sellable = row.quantity if self.mode == "sinopac-sim" else min(row.quantity, row.yd_quantity)
                    positions[str(row.code)] = Position(
                        previous.shares + row.quantity,
                        previous.sellable + max(0, sellable),
                        money(row.last_price) if row.last_price > 0 else None,
                    )
            orders = []
            cash = self._cash()
            for trade in self._trades():
                status = STATUS.get(_enum(trade.status.status), "unknown")
                code = str(trade.contract.code)
                side = _enum(trade.order.action).lower()
                unit = self._unit(trade)
                filled = int(trade.status.deal_quantity) * unit
                # The positions feed can lag deal reports, so also reserve today's sells.
                if side == "sell" and filled and code in positions:
                    p = positions[code]
                    positions[code] = replace(p, sellable=max(0, p.sellable - filled))
                if side == "buy" and filled and cash is not None:
                    deals = trade.status.deals
                    if sum(int(deal.quantity) * unit for deal in deals) != filled:
                        cash = None
                    else:
                        gross = sum(money(deal.price) * int(deal.quantity) * unit for deal in deals)
                        cash -= gross + fees("buy", filled, gross / filled, code)

                try:
                    item = self._normalize(trade)
                except TradeError:
                    if status in OPEN:
                        if side == "buy":
                            cash = None
                        elif side == "sell" and code in positions:
                            p = positions[code]
                            positions[code] = replace(p, sellable=0)
                    continue
                if status in OPEN and side == "buy" and _enum(trade.order.price_type) != "LMT":
                    cash = None
                orders.append(item)
            return Account(cash, positions, orders)
        except Exception:
            raise TradeError("永豐帳務或委託狀態查詢失敗") from None

    def _enable_signing(self):
        if self.mode == "live":
            if os.environ.get("TRADE_LIVE_ENABLED") != "1" or not self.account.signed:
                raise TradeError("正式委託需開通券商權限並在本機啟用 TRADE_LIVE_ENABLED")
            path = _required("SHIOAJI_CA_PATH")
            password = _required("SHIOAJI_CA_PASSWORD")
            try:
                activated = self.api.activate_ca(
                    ca_path=path, ca_passwd=password, person_id=self.account.person_id,
                )
            except Exception:
                activated = False
            if not activated:
                raise TradeError("永豐憑證啟用失敗")

    def prepare(self, draft, tag):
        if self.mode == "sinopac-sim" and draft.shares < SHARE_LOT_SIZE:
            raise TradeError("永豐模擬環境只支援整股委託，零股請用本機模擬")
        if self.mode == "live":
            self._enable_signing()
        try:
            contract = self.api.contracts.get(draft.symbol)
            if _enum(contract.exchange) not in {"TSE", "OTC"}:
                raise ValueError("unsupported exchange")
        except Exception:
            raise TradeError("找不到可交易的上市或上櫃股票合約") from None
        const = self.sdk
        odd = draft.shares < SHARE_LOT_SIZE
        order = self.sdk.StockOrder(
            price=float(draft.price),
            quantity=draft.shares if odd else draft.shares // SHARE_LOT_SIZE,
            action=const.Action.Buy if draft.side == "buy" else const.Action.Sell,
            price_type=const.StockPriceType.LMT,
            order_type=const.OrderType.ROD,
            order_lot=const.StockOrderLot.IntradayOdd if odd else const.StockOrderLot.Common,
            order_cond=const.StockOrderCond.Cash, daytrade_short=False,
            account=self.account, custom_field=tag,
        )
        return contract, order

    def submit(self, draft, tag, prepared=None):
        contract, order = prepared or self.prepare(draft, tag)
        try:
            return self._normalize(self.api.place_order(contract, order), draft, tag)
        except Exception:
            raise TradeError(f"券商委託 {tag} 送出結果未明，請先查詢券商委託紀錄") from None

    def cancel(self, order_id):
        self._enable_signing()
        try:
            trade = next((row for row in self._trades() if row.status.id == order_id), None)
            if trade is None:
                raise TradeError("找不到此帳戶的券商委託")
            order = self._normalize(trade)
            if order.status not in OPEN:
                raise TradeError("券商委託已結束")
            self.api.cancel_order(trade)
            return self._normalize(trade)
        except TradeError:
            raise
        except Exception:
            raise TradeError("撤單結果未明，請查詢券商委託狀態") from None

    def fills(self):
        try:
            return [
                {"order_id": row.status.id, "symbol": row.contract.code,
                 "side": _enum(row.order.action).lower(), "shares": deal.quantity * self._unit(row),
                 "price": deal.price, "filled_at": deal.datetime.isoformat()}
                for row in self._trades() for deal in row.status.deals
            ]
        except Exception:
            raise TradeError("無法取得永豐當日成交回報") from None
