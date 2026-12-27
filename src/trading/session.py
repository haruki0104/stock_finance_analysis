"""Create the same broker session for the desktop dashboard and terminal."""
from contextlib import contextmanager, nullcontext
import os
from threading import RLock

from src.config import DATA_DIR
from src.trading.core import TradeError, TradingService, money
from src.trading.paper import PaperBroker


ENVIRONMENTS = {
    "paper": "本機模擬",
    "kgi-sim": "凱基測試",
    "kgi-live": "凱基正式",
    "sinopac-sim": "永豐模擬",
    "live": "永豐正式",
}
DIRECTIONS = {"buy": "買進", "sell": "賣出"}
ORDER_LABELS = {
    "open": "等待成交", "partial": "部分成交", "pending": "券商處理中",
    "filled": "全部成交", "cancelled": "已撤銷", "expired": "當日到期",
    "rejected": "已拒絕", "unknown": "待對帳",
}
_KGI_SESSION = RLock()


@contextmanager
def open_trading(environment="paper", settlement_cash=None, data_dir=None):
    data_dir = DATA_DIR if data_dir is None else data_dir
    if environment not in ENVIRONMENTS:
        raise TradeError("找不到指定的交易環境")
    if settlement_cash is not None:
        settlement_cash = money(settlement_cash)
        if settlement_cash < 0:
            raise TradeError("交割銀行餘額須大於或等於零")

    with _KGI_SESSION if environment.startswith("kgi-") else nullcontext():
        if environment == "paper":
            adapter = PaperBroker(data_dir / "paper_trading.db")
            key = environment
        elif environment.startswith("kgi-"):
            from src.trading.kgi import KGIBroker

            adapter = KGIBroker(live=environment == "kgi-live", settlement_cash=settlement_cash)
            key = f"{environment}-{adapter.journal_key}"
        else:
            from src.trading.shioaji import ShioajiBroker

            adapter = ShioajiBroker(live=environment == "live")
            key = f"{environment}-{adapter.journal_key}"
        try:
            cap = os.environ.get("TRADE_MAX_NOTIONAL") if adapter.mode == "live" else None
            yield TradingService(adapter, data_dir / f"trading-{key}.db",
                                 max_notional=money(cap) if cap else None)
        finally:
            if environment != "paper":
                adapter.close()
