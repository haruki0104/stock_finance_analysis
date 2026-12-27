"""Weekly long-only replay from dated universes, factor snapshots and raw prices."""
from collections import defaultdict
from math import floor

import numpy as np
import pandas as pd

from src.analysis.performance import summarize
from src.config import SCORE_WEIGHTS, SLIPPAGE, TRADING_FEE_RATE
from src.trading.core import fees, money


INPUTS = {
    "prices": ["date", "symbol", "open", "close"],
    "universe": ["date", "symbol"],
    "factors": ["available_date", "symbol", *SCORE_WEIGHTS],
    "actions": ["date", "symbol", "kind", "value"],
}


def read_inputs(directory):
    result = {}
    for name, fields in INPUTS.items():
        frame = pd.read_csv(directory / f"{name}.csv", dtype={"symbol": str})
        if set(fields) - set(frame):
            raise ValueError(f"{name}.csv 需要欄位 {', '.join(fields)}")
        optional = ["payment_date"] if name == "actions" and "payment_date" in frame else []
        frame = frame[fields + optional]
        date_col = fields[0]
        frame[date_col] = pd.to_datetime(frame[date_col], format="%Y-%m-%d")
        if frame[fields].isna().any().any():
            raise ValueError(f"{name}.csv 有缺漏欄位值")
        if optional:
            frame["payment_date"] = pd.to_datetime(frame["payment_date"], format="%Y-%m-%d")
        if frame.duplicated(fields[:3] if name == "actions" else fields[:2]).any():
            raise ValueError(f"{name}.csv 有重複紀錄")
        result[name] = frame.sort_values([date_col, "symbol"])
    return result


def replay(inputs, benchmark, start, end, out_of_sample, capital, top_n, max_drawdown):
    prices, universe, factors, actions = (inputs[name].copy() for name in INPUTS)
    if not (start < out_of_sample < end):
        raise ValueError("開始、樣本外起日及結束日期須依序排列")
    if not (np.isfinite(capital) and capital > 0 and top_n > 0 and 0 < max_drawdown <= 100):
        raise ValueError("請設定有效的本金、持股數及最大回撤門檻")
    if not np.isfinite(prices[["open", "close"]]).all().all() or (prices[["open", "close"]] <= 0).any().any():
        raise ValueError("開收盤價須為有限正數")
    if not factors[list(SCORE_WEIGHTS)].apply(lambda s: s.between(0, 1)).all().all():
        raise ValueError("因子分數須在 0 到 1")
    if not actions["kind"].isin(["dividend", "split", "exit"]).all():
        raise ValueError("公司行動種類須為 dividend、split 或 exit")
    if len(actions) and (not np.isfinite(actions["value"]).all() or (actions["value"] < 0).any()
                         or (actions.loc[actions["kind"] == "split", "value"] <= 0).any()):
        raise ValueError("公司行動數值無效")

    dates = benchmark.loc[start:end].index
    if len(dates) < 2 or not len(dates[dates < out_of_sample]) or len(dates[dates >= out_of_sample]) < 2:
        raise ValueError("基準資料未涵蓋樣本內及樣本外區間")
    if (dates[0] - start).days > 7 or (end - dates[-1]).days > 7:
        raise ValueError("基準資料未涵蓋完整回測區間")
    if not actions.loc[actions["date"].between(dates[0], dates[-1]), "date"].isin(dates).all():
        raise ValueError("請將公司行動放在基準交易日入帳")
    if "payment_date" not in actions:
        actions["payment_date"] = pd.NaT
    scheduled_payments = actions["payment_date"].notna()
    if ((scheduled_payments & (actions["payment_date"] < actions["date"])).any()
            or (scheduled_payments & (actions["kind"] != "dividend")).any()):
        raise ValueError("股利入帳日須等於或晚於除息日")

    sessions = {day: table.set_index("symbol") for day, table in prices.groupby("date")}
    memberships = {day: set(group["symbol"]) for day, group in universe.groupby("date")}
    membership_dates = pd.DatetimeIndex(sorted(memberships))
    if not len(membership_dates) or membership_dates[0] > dates[0]:
        raise ValueError("缺少回測起日當時的股票池")
    factor_days = {day: table for day, table in factors.groupby("available_date")}
    pending_factors = iter(sorted(factor_days.items()))
    available = next(pending_factors, None)
    latest = {}
    action_days = {day: table for day, table in actions.groupby("date")}
    cash = money(capital)
    shares = defaultdict(int)
    closing_marks = {}
    exited = set()
    values, turnover, trades = {}, {}, []
    pending_targets = None
    total_cost = 0.0
    daily_costs = defaultdict(float)
    missing_open = 0
    last_week = None
    receivables = defaultdict(lambda: money(0))

    for day in dates:
        bar = sessions.get(day)
        if bar is None:
            raise ValueError(f"{day.date()} 缺少全部股票的價格")
        plan = pending_targets
        pending_targets = None
        traded = money(0)
        for payment in [due for due in receivables if due <= day]:
            cash += receivables.pop(payment)
        events = action_days.get(day)
        if events is not None:
            for kind in ("dividend", "split", "exit"):
                for event in events[events["kind"] == kind].itertuples(index=False):
                    quantity = shares[event.symbol]
                    value = money(event.value)
                    if kind == "exit":
                        exited.add(event.symbol)
                        if plan is not None:
                            plan.pop(event.symbol, None)
                    if kind == "split" and plan is not None and event.symbol in plan:
                        plan[event.symbol] = floor(plan[event.symbol] * value)
                    if not quantity:
                        continue
                    if kind == "dividend" and pd.notna(event.payment_date) and event.payment_date > day:
                        receivables[event.payment_date] += quantity * value
                    elif kind in {"dividend", "exit"}:
                        cash += quantity * value
                    if kind == "exit":
                        shares[event.symbol] = 0
                    elif kind == "split":
                        new_quantity = quantity * value
                        if new_quantity != int(new_quantity):
                            raise ValueError("拆併股產生不足一股，請提供經調整的公司行動資料")
                        shares[event.symbol] = int(new_quantity)
                        closing_marks[event.symbol] /= value

        if plan is not None:
            symbols = {symbol for symbol, quantity in shares.items() if quantity} | set(plan)
            targets = [(symbol, plan.get(symbol, 0) - shares[symbol]) for symbol in sorted(symbols)]
            for symbol, change in sorted(targets, key=lambda pair: (pair[1] > 0, pair[0])):
                if not change:
                    continue
                if symbol not in bar.index:
                    missing_open += 1
                    continue
                side = "buy" if change > 0 else "sell"
                opening = money(bar.at[symbol, "open"])
                fill = opening * (1 + money(SLIPPAGE) * (1 if side == "buy" else -1))
                quantity = abs(change)
                if side == "buy":
                    quantity = min(quantity, floor(max(0, cash - 20) / (fill * (1 + money(TRADING_FEE_RATE)))))
                    while quantity and quantity * fill + fees(side, quantity, fill, symbol) > cash:
                        quantity -= 1
                if not quantity:
                    continue
                gross = quantity * fill
                cost = fees(side, quantity, fill, symbol)
                cash += -gross - cost if side == "buy" else gross - cost
                shares[symbol] += quantity if side == "buy" else -quantity
                traded += gross
                execution_cost = float(cost + abs(fill - opening) * quantity)
                total_cost += execution_cost
                daily_costs[day] += execution_cost
                trades.append({"date": str(day.date()), "symbol": symbol, "side": side,
                               "shares": quantity, "fill": float(fill), "fees": float(cost)})

        closing_marks.update({symbol: money(price) for symbol, price in bar["close"].items()})
        equity = cash + sum(receivables.values()) + sum(shares[s] * closing_marks[s] for s in shares if shares[s])
        values[day] = float(equity)
        turnover[day] = float(traded / equity)
        week = day.to_period("W-FRI")
        next_index = dates.get_loc(day) + 1
        next_week = dates[next_index].to_period("W-FRI") if next_index < len(dates) else week
        if week == next_week or week == last_week:
            continue
        last_week = week

        while available is not None and available[0] <= day:
            when, rows = available
            for row in rows.to_dict("records"):
                latest[row["symbol"]] = (when, sum(row[key] * weight for key, weight in SCORE_WEIGHTS.items()))
            available = next(pending_factors, None)
        membership = memberships[membership_dates[membership_dates.searchsorted(day, side="right") - 1]]
        selected = sorted(
            (symbol for symbol in membership.intersection(bar.index) - exited
             if symbol in latest and (day - latest[symbol][0]).days <= 7),
            key=lambda symbol: (-latest[symbol][1], symbol),
        )[:top_n]
        # Require a complete selection before rebalancing, including when inputs are stale.
        if len(selected) == top_n:
            target = equity / top_n
            pending_targets = {symbol: floor(target / closing_marks[symbol]) for symbol in selected}

    if not trades:
        raise ValueError("資料期間內沒有可驗證的交易，請檢查股池與因子快照")
    equity = pd.Series(values)
    turnover_series = pd.Series(turnover)
    test_equity = equity.loc[equity.index >= out_of_sample]
    # Anchor the test segment to the immediately preceding close.
    baseline = equity.loc[equity.index < out_of_sample].iloc[[-1]]
    test = summarize(pd.concat([baseline, test_equity]), benchmark,
                     turnover=turnover_series.loc[test_equity.index])
    overall = summarize(equity, benchmark, turnover=turnover_series)
    monthly_costs = defaultdict(float)
    for day, cost in daily_costs.items():
        monthly_costs[str(day.to_period("M"))] += cost
    for row in overall["monthly"]:
        row["trading_cost_ntd"] = monthly_costs[row["period"]]
    return {
        "overall": overall, "out_of_sample": test, "out_of_sample_start": str(out_of_sample.date()),
        "sample_in": summarize(equity.loc[:baseline.index[-1]], benchmark,
                               turnover=turnover_series) if len(equity.loc[:baseline.index[-1]]) > 1 else None,
        "trading_cost_ntd": total_cost, "missing_open_orders": missing_open,
        "risk_threshold_pct": max_drawdown,
        "passes_oos_drawdown": test["max_drawdown_pct"] <= max_drawdown,
        "trades": trades,
    }
