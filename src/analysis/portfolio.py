from dataclasses import asdict
from datetime import datetime, timedelta
from math import isfinite

import pandas as pd

from src.analysis.etf0050 import get_reasonable_per
from src.analysis.performance import twse_benchmark
from src.config import MAX_POSITION_PCT, SHARE_LOT_SIZE
from src.model.multi_factor import MultiFactorModel
from src.trading.core import OrderDraft, TAIPEI, TradeError, money


def portfolio_signals(client, account, watchlist, allow_drafts=False, now=None, equity_history=None):
    now = now or datetime.now(TAIPEI)
    today = now.date()
    # Use the latest published market close. Before 14:00 ignore today's partial bar.
    cutoff = today if now.hour >= 14 else today - timedelta(days=1)
    try:
        market = twse_benchmark(cutoff - timedelta(days=7), cutoff)
        expected = market.index[-1].date()
        if (cutoff - expected).days > 7:
            expected = None
    except (ValueError, OSError):
        expected = None

    symbols = sorted(set(account.positions) | set(watchlist))
    if not symbols:
        return []
    model = MultiFactorModel(client)
    end = cutoff.isoformat()
    start = (cutoff - timedelta(days=400)).isoformat()
    quotes = {
        symbol: model.score_stock(symbol, start, end)
        for symbol in symbols
    }
    per_table = client.per_pbr_list()
    security_values = {}
    for symbol, position in account.positions.items():
        row = quotes.get(symbol)
        if row and expected is not None and row["price_date"] == expected.isoformat() and row["close_price"] > 0:
            security_values[symbol] = position.shares * money(row["close_price"])
    nav = None
    if equity_history is not None:
        nav = equity_history.get(expected)
    elif account.cash is not None and len(security_values) == len(account.positions):
        nav = account.cash + sum(security_values.values())
    output = []
    for symbol in symbols:
        row = quotes[symbol] or {}
        held = account.positions[symbol].shares if symbol in account.positions else 0
        sellable = account.sellable(symbol)
        weight = float(100 * security_values[symbol] / nav) if nav and symbol in security_values else None
        price = float(row["close_price"]) if row.get("close_price") is not None else None
        if price is not None and (not isfinite(price) or price <= 0):
            price = None
        date = row.get("price_date")
        factor_dates = row.get("factor_dates", {})
        revenue_date = factor_dates.get("revenue")
        institutional_current = factor_dates.get("institutional") == date
        fundamental_current = factor_dates.get("per") == date or (
            expected is not None and date is not None and revenue_date is not None
            and (expected - timedelta(days=62)).isoformat() <= revenue_date <= date
        )
        valuation = None
        if price and {"stock_id", "date", "PER"} <= set(per_table):
            matching = per_table.loc[per_table["stock_id"].astype(str) == symbol]
            matching = matching.loc[pd.to_datetime(matching["date"]).dt.strftime("%Y-%m-%d") == date]
            if len(matching) and pd.notna(matching["PER"].iloc[-1]) and matching["PER"].iloc[-1] > 0:
                low, high = get_reasonable_per(symbol)
                eps = price / matching["PER"].iloc[-1]
                valuation = [round(eps * low, 2), round(eps * high, 2)]
        draft = None
        if expected is None or date != expected.isoformat():
            signal, reason = "WATCH", "股價日期落後或無法確認最近交易日"
        elif not price or not institutional_current or not fundamental_current:
            signal, reason = "WATCH", "股價、基本面或籌碼資料過期或不足"
        elif row["total_score"] < 0.30:
            signal = "EXIT" if held else "AVOID"
            reason = "多因子評分低於 0.30"
        elif held and (weight is not None and weight > MAX_POSITION_PCT):
            signal, reason = "REDUCE", "持倉占比超過設定上限"
        elif held:
            signal = "HOLD"
            reason = ("缺少該收盤日帳戶淨值，無法判斷持倉占比" if weight is None
                      else "已持有且未觸及出場或減碼條件")
        elif (valuation and price <= valuation[1] and row["total_score"] >= 0.45
              and row["technical"] >= 0.6):
            signal, reason = "BUY_CANDIDATE", "多因子與技術面達門檻，收盤價在估值上限內"
        else:
            signal, reason = "WATCH", "等待估值或評分達到買進條件"
        if allow_drafts and signal in {"EXIT", "REDUCE", "BUY_CANDIDATE"}:
            quantity = sellable
            if signal == "REDUCE":
                quantity = min(sellable, max(1, held - int(held * MAX_POSITION_PCT / weight)))
            if signal == "BUY_CANDIDATE":
                quantity = 1
            else:
                desired = quantity
                if quantity >= SHARE_LOT_SIZE:
                    quantity = min(quantity, account.sellable(symbol, quantity))
                    quantity = quantity // SHARE_LOT_SIZE * SHARE_LOT_SIZE
                if quantity < SHARE_LOT_SIZE:
                    quantity = min(desired, SHARE_LOT_SIZE - 1, account.sellable(symbol, 1))
                if 0 < quantity < desired:
                    reason += "，草稿僅涵蓋本筆可賣股數"
            if quantity > 0:
                try:
                    draft = asdict(OrderDraft(symbol, "buy" if signal == "BUY_CANDIDATE" else "sell",
                                              quantity, money(price)))
                except TradeError:
                    reason += "，此商品不在首版委託範圍"
        output.append({
            "symbol": symbol, "signal": signal, "reason": reason,
            "close": price, "price_date": date, "expected_market_close_date": (
                expected.isoformat() if expected else None
            ),
            "valuation_range": valuation, "shares": held, "sellable": sellable,
            "weight_pct_estimate": weight, "total_score": row.get("total_score"),
            "factor_dates": factor_dates,
            "technical": row.get("technical"), "fundamental": row.get("fundamental"),
            "institutional": row.get("institutional"), "draft": draft,
        })
    return output
