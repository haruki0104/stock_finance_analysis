from datetime import timedelta

import numpy as np
import pandas as pd
import requests


def twse_benchmark(start, end, get=requests.get):
    """Daily TAIEX total-return index, including the preceding month for alignment."""
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    months = pd.period_range(start.to_period("M") - 1, end.to_period("M"), freq="M")
    points = {}
    for month in months:
        response = get(
            "https://www.twse.com.tw/rwd/zh/TAIEX/MFI94U",
            params={"date": month.start_time.strftime("%Y%m%d"), "response": "json"},
            timeout=15,
        )
        response.raise_for_status()
        data = response.json()
        if data.get("stat") != "OK" or not data.get("data"):
            raise ValueError(f"缺少 {month} 的證交所含息指數")
        for roc_date, value, *_ in data["data"]:
            year, mm, dd = map(int, roc_date.split("/"))
            points[pd.Timestamp(year + 1911, mm, dd)] = float(value.replace(",", ""))
    series = pd.Series(points, dtype=float).sort_index().loc[:end]
    if series.empty or not np.isfinite(series).all() or (series <= 0).any():
        raise ValueError("證交所含息指數資料無效")
    return series


def aligned_benchmark(levels, dates):
    """Build index levels on account dates and anchor to a matching initial valuation."""
    dates = pd.DatetimeIndex(dates)
    if levels.empty or not levels.index.is_unique or not levels.index.is_monotonic_increasing:
        raise ValueError("基準日期須唯一且依時間排序")
    if not np.isfinite(levels).all() or (levels <= 0).any():
        raise ValueError("基準收盤值須為正數")
    if (dates[-1] - levels.index[-1]).days > 7:
        raise ValueError("基準資料未涵蓋績效區間")
    prior = levels.loc[:dates[0]]
    matched = levels.reindex(dates, method="ffill", tolerance=timedelta(days=7))
    if prior.empty or matched.isna().any() or (dates[0] - prior.index[-1]).days > 7:
        raise ValueError("基準資料缺少可比較的起始日或交易日期")
    return matched / prior.iloc[-1]


def summarize(values, benchmark, cash_flows=None, turnover=None):
    """End-of-day valuations with external cash flow applied after each day's return."""
    values = values.sort_index()
    if not values.index.is_unique or len(values) < 2:
        raise ValueError("至少需兩筆不同日期的帳戶淨值")
    if not np.isfinite(values).all() or (values <= 0).any():
        raise ValueError("帳戶淨值須為正數")
    flows = cash_flows.reindex(values.index, fill_value=0) if cash_flows is not None else values * 0
    if not np.isfinite(flows).all() or ((values - flows).iloc[1:] <= 0).any():
        raise ValueError("外部現金流扣除後的帳戶淨值須為正數")
    daily = ((values - flows) / values.shift(1)).fillna(1.0)
    growth = daily.cumprod()
    relative = aligned_benchmark(benchmark, values.index)
    drawdown = (growth / growth.cummax() - 1).min()
    duration = (values.index[-1] - values.index[0]).days
    annualized = float(growth.iloc[-1] ** (365.25 / duration) - 1) if duration >= 365 else None
    annualized_pct = annualized * 100 if annualized is not None else None

    def periods(frequency):
        rows = []
        for period, part in daily.groupby(daily.index.to_period(frequency)):
            when = part.index[-1]
            first = values.index.get_loc(part.index[0])
            baseline = relative.iloc[max(0, first - 1)]
            strategy = float(part.prod() - 1)
            market = float(relative.loc[when] / baseline - 1)
            row = {"period": str(period), "net_return_pct": strategy * 100,
                   "benchmark_return_pct": market * 100, "excess_pct": (strategy - market) * 100}
            if turnover is not None:
                row["turnover_pct"] = float(turnover.reindex(part.index, fill_value=0).sum() * 100)
            rows.append(row)
        return rows

    strategy = float(growth.iloc[-1] - 1)
    market = float(relative.iloc[-1] - 1)
    return {
        "start": str(values.index[0].date()), "end": str(values.index[-1].date()),
        "net_return_pct": strategy * 100,
        "benchmark_return_pct": market * 100,
        "excess_pct": (strategy - market) * 100,
        "annualized_net_pct": annualized_pct,
        "annualized_target_pct": [10, 20],
        "reaches_annualized_target_minimum": annualized_pct >= 10 if annualized_pct is not None else None,
        "max_drawdown_pct": float(-drawdown * 100),
        "yearly": periods("Y"), "monthly": periods("M"),
    }
