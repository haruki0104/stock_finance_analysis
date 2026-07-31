import pandas as pd
import numpy as np
from loguru import logger


def calc_fundamental_score(stock_id: str, price_df: pd.DataFrame,
                           revenue_df: pd.DataFrame, per_df: pd.DataFrame,
                           dividend_df: pd.DataFrame) -> float:
    score = 0.0
    n_signals = 0

    rev_score = _revenue_growth_score(revenue_df)
    if rev_score is not None:
        score += rev_score * 0.30
        n_signals += 1

    per_score = _valuation_score(price_df, per_df)
    if per_score is not None:
        score += per_score * 0.25
        n_signals += 1

    # 若 dividend 資料缺失，嘗試從 per_df 的 dividend_yield 估算
    div_score = _dividend_score(dividend_df, per_df)
    if div_score is not None:
        score += div_score * 0.20
        n_signals += 1

    mom_score = _earnings_momentum_score(revenue_df)
    if mom_score is not None:
        score += mom_score * 0.25
        n_signals += 1

    if n_signals == 0:
        return 0.5
    return score


def _revenue_growth_score(revenue_df: pd.DataFrame) -> float | None:
    if revenue_df.empty or "revenue" not in revenue_df.columns:
        return None
    df = revenue_df.sort_values("date").tail(12)
    if len(df) < 4:
        return None
    recent = df["revenue"].iloc[-1]
    prev = df["revenue"].iloc[-13] if len(df) >= 13 else df["revenue"].iloc[0]
    if prev <= 0:
        return 0.5
    yoy_growth = (recent - prev) / prev
    if yoy_growth > 0.3:
        return 1.0
    if yoy_growth > 0.1:
        return 0.8
    if yoy_growth > 0.0:
        return 0.6
    if yoy_growth > -0.1:
        return 0.4
    return 0.2


def _valuation_score(price_df: pd.DataFrame, per_df: pd.DataFrame) -> float | None:
    if per_df.empty or "PER" not in per_df.columns:
        return None
    recent = per_df.dropna(subset=["PER"]).tail(60)
    if len(recent) == 0:
        return None
    current_per = recent["PER"].iloc[-1]
    if current_per <= 0:
        return 0.5

    # 若歷史資料充足，使用 Z-Score
    if len(recent) >= 10:
        mean_per = recent["PER"].mean()
        std_per = recent["PER"].std()
        if std_per > 0:
            z = (current_per - mean_per) / std_per
            if z < -1.5:
                return 0.9
            if z < -0.5:
                return 0.7
            if z < 0.5:
                return 0.5
            if z < 1.5:
                return 0.3
            return 0.1

    # 歷史不足時，使用絕對 PER 區間判斷（台股常見區間）
    if current_per < 12:
        return 0.9
    if current_per < 18:
        return 0.7
    if current_per < 25:
        return 0.5
    if current_per < 35:
        return 0.3
    return 0.1


def _dividend_score(dividend_df: pd.DataFrame, per_df: pd.DataFrame = None) -> float | None:
    # 優先使用歷史股利資料
    if not dividend_df.empty:
        df = dividend_df.sort_values("date").tail(3)
        if not df.empty and "cash_dividend" in df.columns:
            avg_div = df["cash_dividend"].mean()
            if avg_div > 5:
                return 1.0
            if avg_div > 3:
                return 0.8
            if avg_div > 1:
                return 0.6
            if avg_div > 0.5:
                return 0.4
            if avg_div > 0:
                return 0.2
            return 0.0

    # Fallback: 從 TWSE PER/PBR 的 dividend_yield 估算
    if per_df is not None and not per_df.empty and "dividend_yield" in per_df.columns:
        dy = per_df["dividend_yield"].dropna()
        if not dy.empty:
            val = dy.iloc[-1]
            if val > 5:
                return 1.0
            if val > 3:
                return 0.8
            if val > 2:
                return 0.6
            if val > 1:
                return 0.4
            if val > 0:
                return 0.2
            return 0.0

    return None


def _earnings_momentum_score(revenue_df: pd.DataFrame) -> float | None:
    if revenue_df.empty or "revenue" not in revenue_df.columns:
        return None
    df = revenue_df.sort_values("date").tail(6)
    if len(df) < 4:
        return None
    growth_rates = []
    for i in range(1, len(df)):
        prev = df["revenue"].iloc[i - 1]
        if prev > 0:
            growth_rates.append((df["revenue"].iloc[i] - prev) / prev)
    if not growth_rates:
        return 0.5
    recent_3 = np.mean(growth_rates[-3:]) if len(growth_rates) >= 3 else np.mean(growth_rates)
    all_avg = np.mean(growth_rates)
    if recent_3 > all_avg * 1.5:
        return 1.0
    if recent_3 > all_avg:
        return 0.7
    if recent_3 > 0:
        return 0.5
    return 0.2
