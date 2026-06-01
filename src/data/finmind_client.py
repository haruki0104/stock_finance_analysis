from typing import Optional
import os
import pandas as pd
from FinMind.data import DataLoader
from loguru import logger

from src.config import CACHE_EXPIRE_DAYS
from src.data.cache_manager import get_cached, set_cache


FINMIND_TOKEN = os.environ.get("FINMIND_TOKEN", "")


COLUMN_NORMALIZE = {
    "Trading_Volume": "Volume",
    "Trading_money": "Amount",
    "open": "Open",
    "max": "High",
    "min": "Low",
    "close": "Close",
    "spread": "Change",
    "Trading_turnover": "Turnover",
}


def _normalize(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"])
    df = df.rename(columns=COLUMN_NORMALIZE)
    df = df.loc[:, ~df.columns.duplicated()]
    return df


class FinMindClient:
    def __init__(self):
        self.loader = DataLoader()
        if FINMIND_TOKEN:
            self.loader.login_by_token(FINMIND_TOKEN)
            logger.info("FinMind logged in with token")
        else:
            logger.info("FinMind in anonymous mode (300 req/hr)")

    def stock_price(self, stock_id: str, start_date: str, end_date: str) -> pd.DataFrame:
        key = f"finmind_TaiwanStockPrice"
        cached = get_cached(key, stock_id, start_date, end_date, CACHE_EXPIRE_DAYS)
        if cached is not None and not cached.empty:
            return cached
        df = self.loader.taiwan_stock_daily(stock_id=stock_id, start_date=start_date, end_date=end_date)
        if df is None or df.empty:
            return pd.DataFrame()
        df = _normalize(df)
        set_cache(key, df, stock_id, start_date, end_date)
        return df

    def month_revenue(self, stock_id: str, start_date: str, end_date: str) -> pd.DataFrame:
        key = "finmind_TaiwanStockMonthRevenue"
        cached = get_cached(key, stock_id, start_date, end_date, CACHE_EXPIRE_DAYS)
        if cached is not None and not cached.empty:
            return cached
        df = self.loader.taiwan_stock_month_revenue(stock_id=stock_id, start_date=start_date, end_date=end_date)
        if df is None or df.empty:
            return pd.DataFrame()
        set_cache(key, df, stock_id, start_date, end_date)
        return df

    def institutional_investors(self, stock_id: str, start_date: str, end_date: str) -> pd.DataFrame:
        key = "finmind_TaiwanStockInstitutionalInvestors"
        cached = get_cached(key, stock_id, start_date, end_date, CACHE_EXPIRE_DAYS)
        if cached is not None and not cached.empty:
            return cached
        df = self.loader.taiwan_stock_institutional_investors(stock_id=stock_id, start_date=start_date, end_date=end_date)
        if df is None or df.empty:
            return pd.DataFrame()
        set_cache(key, df, stock_id, start_date, end_date)
        return df

    def margin_short_sale(self, stock_id: str, start_date: str, end_date: str) -> pd.DataFrame:
        key = "finmind_TaiwanStockMarginShort"
        cached = get_cached(key, stock_id, start_date, end_date, CACHE_EXPIRE_DAYS)
        if cached is not None and not cached.empty:
            return cached
        df = self.loader.taiwan_stock_margin_purchase_short_sale(stock_id=stock_id, start_date=start_date, end_date=end_date)
        if df is None or df.empty:
            return pd.DataFrame()
        set_cache(key, df, stock_id, start_date, end_date)
        return df

    def per_pbr(self, stock_id: str, start_date: str, end_date: str) -> pd.DataFrame:
        key = "finmind_TaiwanStockPerPbr"
        cached = get_cached(key, stock_id, start_date, end_date, CACHE_EXPIRE_DAYS)
        if cached is not None and not cached.empty:
            return cached
        df = self.loader.taiwan_stock_per_pbr(stock_id=stock_id, start_date=start_date, end_date=end_date)
        if df is None or df.empty:
            return pd.DataFrame()
        set_cache(key, df, stock_id, start_date, end_date)
        return df

    def holding_shares(self, stock_id: str, start_date: str, end_date: str) -> pd.DataFrame:
        key = "finmind_TaiwanStockHoldingShares"
        cached = get_cached(key, stock_id, start_date, end_date, CACHE_EXPIRE_DAYS)
        if cached is not None and not cached.empty:
            return cached
        df = self.loader.taiwan_stock_holding_shares_per(stock_id=stock_id, start_date=start_date, end_date=end_date)
        if df is None or df.empty:
            return pd.DataFrame()
        set_cache(key, df, stock_id, start_date, end_date)
        return df

    def warrant_daily(self, stock_id: str, start_date: str, end_date: str) -> pd.DataFrame:
        key = "finmind_TaiwanStockWarrant"
        cached = get_cached(key, stock_id, start_date, end_date, CACHE_EXPIRE_DAYS)
        if cached is not None and not cached.empty:
            return cached
        df = self.loader.taiwan_stock_warrant_trading_daily_report(stock_id=stock_id, start_date=start_date, end_date=end_date)
        if df is None or df.empty:
            return pd.DataFrame()
        set_cache(key, df, stock_id, start_date, end_date)
        return df

    def dividend(self, stock_id: str, start_date: str, end_date: str) -> pd.DataFrame:
        key = "finmind_TaiwanStockDividend"
        cached = get_cached(key, stock_id, start_date, end_date, CACHE_EXPIRE_DAYS)
        if cached is not None and not cached.empty:
            return cached
        df = self.loader.taiwan_stock_dividend(stock_id=stock_id, start_date=start_date, end_date=end_date)
        if df is None or df.empty:
            return pd.DataFrame()
        set_cache(key, df, stock_id, start_date, end_date)
        return df

    def financial_statement(self, stock_id: str, start_date: str, end_date: str) -> pd.DataFrame:
        key = "finmind_TaiwanStockFinancialStatement"
        cached = get_cached(key, stock_id, start_date, end_date, CACHE_EXPIRE_DAYS)
        if cached is not None and not cached.empty:
            return cached
        df = self.loader.taiwan_stock_financial_statement(stock_id=stock_id, start_date=start_date, end_date=end_date)
        if df is None or df.empty:
            return pd.DataFrame()
        set_cache(key, df, stock_id, start_date, end_date)
        return df

    def all_stock_info(self) -> pd.DataFrame:
        key = "finmind_TaiwanStockInfo"
        cached = get_cached(key, "", "", "", CACHE_EXPIRE_DAYS * 7)
        if cached is not None and not cached.empty:
            return cached
        df = self.loader.taiwan_stock_info()
        if df is None or df.empty:
            df = pd.DataFrame()
        if not df.empty:
            set_cache(key, df, "", "", "")
        return df

    def stock_daily_adj(self, stock_id: str, start_date: str, end_date: str) -> pd.DataFrame:
        key = "finmind_TaiwanStockDailyAdj"
        cached = get_cached(key, stock_id, start_date, end_date, CACHE_EXPIRE_DAYS)
        if cached is not None and not cached.empty:
            return cached
        df = self.loader.taiwan_stock_daily_adj(stock_id=stock_id, start_date=start_date, end_date=end_date)
        if df is None or df.empty:
            return pd.DataFrame()
        df = _normalize(df)
        set_cache(key, df, stock_id, start_date, end_date)
        return df
