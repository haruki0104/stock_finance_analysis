from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from loguru import logger

from src.config import CACHE_EXPIRE_DAYS
from src.data.cache_manager import get_cached, set_cache
from src.data.finmind_client import FinMindClient
from src.data.stock_universe import fallback_stocks as _fallback_stocks


HEADERS = {"User-Agent": "Mozilla/5.0"}
TWSE_BASE = "https://www.twse.com.tw"
TWSE_OPENAPI = "https://openapi.twse.com.tw/v1"


def _number(value):
    """解析 TWSE 數值欄位。

    除權息日的漲跌價差是 'X0.00'，停牌或無成交可能是 '--' 或空字串；
    這些一律回 None，不可讓整批資料因此被丟棄。
    """
    text = str(value).replace(",", "").strip()
    try:
        return float(text)
    except ValueError:
        return None


def _integer(value):
    number = _number(value)
    return int(number) if number is not None else None


class FreeDataClient:
    def __init__(self):
        # Session with retry policy for transient HTTP errors (429/5xx)
        self._session = requests.Session()
        self._session.headers.update(HEADERS)
        retry = Retry(
            total=3,
            backoff_factor=0.5,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET", "POST"),
        )
        adapter = HTTPAdapter(max_retries=retry)
        self._session.mount("https://", adapter)
        self._session.mount("http://", adapter)
        self._fm = FinMindClient()

    def _twse_date(self, dt: datetime) -> str:
        return dt.strftime("%Y%m%d")

    def _parse_twse_date(self, date_str: str) -> str:
        d = date_str.replace("/", "").split()[0]
        y = int(d[:3]) + 1911
        return f"{y:04d}-{d[3:5]}-{d[5:7]}"

    def stock_price(self, stock_id: str, start_date: str, end_date: str) -> pd.DataFrame:
        key = "free_TaiwanStockPrice"
        cache = get_cached(key, stock_id, start_date, end_date, CACHE_EXPIRE_DAYS)
        if cache is not None and not cache.empty:
            return cache

        try:
            df = self._fm.stock_price(stock_id, start_date, end_date)
            if not df.empty:
                set_cache(key, df, stock_id, start_date, end_date)
                return df
        except Exception as e:
            logger.debug(f"FinMind rate-limited or unavailable for {stock_id}: {e}")

        df = self._twse_stock_day(stock_id, start_date, end_date)
        if not df.empty:
            set_cache(key, df, stock_id, start_date, end_date)
        return df

    def _twse_stock_day(self, stock_id: str, start_date: str, end_date: str) -> pd.DataFrame:
        start_dt = datetime.strptime(start_date[:10], "%Y-%m-%d")
        end_dt = datetime.strptime(end_date[:10], "%Y-%m-%d")
        months = []
        current = start_dt.replace(day=1)
        while current <= end_dt:
            months.append(self._twse_date(current))
            if current.month == 12:
                current = current.replace(year=current.year + 1, month=1)
            else:
                current = current.replace(month=current.month + 1)

        def fetch_month(date_str):
            try:
                resp = self._session.get(
                    f"{TWSE_BASE}/exchangeReport/STOCK_DAY?response=json&date={date_str}&stockNo={stock_id}",
                    timeout=15,
                )
                # Defensive JSON decoding (TWSE may return HTML on rate-limit)
                try:
                    data = resp.json()
                except ValueError as e:
                    logger.debug(f"STOCK_DAY JSON decode failed {stock_id} {date_str}: {e}")
                    return []
                if data and isinstance(data, dict) and data.get("stat") == "OK" and data.get("data"):
                    # TWSE STOCK_DAY 欄位順序：
                    # 日期, 成交股數, 成交金額, 開盤價, 最高價, 最低價, 收盤價, 漲跌價差, 成交筆數, 註記
                    rows = []
                    for r in data["data"]:
                        row = {
                            "date": self._parse_twse_date(r[0]),
                            "stock_id": stock_id,
                            "Open": _number(r[3]),
                            "High": _number(r[4]),
                            "Low": _number(r[5]),
                            "Close": _number(r[6]),
                            "Volume": _integer(r[1]),
                            "Amount": _number(r[2]),
                            "Change": _number(r[7]),
                        }
                        if any(row[key] is None for key in ("Open", "High", "Low", "Close")):
                            logger.debug(f"STOCK_DAY unparsable prices {stock_id} {r[0]}: {r}")
                        rows.append(row)
                    return rows
            except Exception as e:
                logger.debug(f"STOCK_DAY fail {stock_id} {date_str}: {e}")
            return []

        records = []
        with ThreadPoolExecutor(max_workers=8) as ex:
            for fut in as_completed({ex.submit(fetch_month, m): m for m in months}):
                records.extend(fut.result())

        df = pd.DataFrame(records)
        if df.empty:
            return df
        df["date"] = pd.to_datetime(df["date"])
        # Keep only rows within the requested [start, end] window
        mask = (df["date"] >= start_dt) & (df["date"] <= end_dt)
        return df[mask].sort_values("date").drop_duplicates(subset=["date"]).reset_index(drop=True)

    def per_pbr_list(self) -> pd.DataFrame:
        key = "free_PER_PBR_dated_list"
        cache = get_cached(key, "", "", "", CACHE_EXPIRE_DAYS)
        if cache is not None and not cache.empty:
            return cache

        try:
            resp = self._session.get(f"{TWSE_OPENAPI}/exchangeReport/BWIBBU_d", timeout=15)
            data = resp.json()
            rows = [
                {
                    # Zero-pad to 4 digits so string comparison works across markets
                    "stock_id": str(item["Code"]).zfill(4),
                    "stock_name": item.get("Name", ""),
                    "date": pd.to_datetime(item.get("Date"), format="%Y%m%d", errors="coerce"),
                    "close_price": float(item.get("ClosePrice", 0) or 0),
                    "dividend_yield": float(item.get("DividendYield", 0) or 0),
                    "PER": float(item.get("PEratio", 0) or 0) if item.get("PEratio", "") else None,
                    "PBR": float(item.get("PBratio", 0) or 0),
                }
                for item in data
            ]
            df = pd.DataFrame(rows)
            set_cache(key, df, "", "", "")
            return df
        except Exception as e:
            logger.warning(f"PER/PBR API failed: {e}")
            return pd.DataFrame()

    def per_pbr(self, stock_id: str, start_date: str = "", end_date: str = "") -> pd.DataFrame:
        all_data = self.per_pbr_list()
        if all_data.empty:
            return pd.DataFrame()
        # stock_id stored as zero-padded string; normalize input the same way
        sid_norm = str(stock_id).zfill(4)
        result = all_data[all_data["stock_id"] == sid_norm].copy()
        if start_date:
            result = result[result["date"] >= pd.Timestamp(start_date)]
        if end_date:
            result = result[result["date"] <= pd.Timestamp(end_date)]
        return result

    def month_revenue(self, stock_id: str, start_date: str, end_date: str) -> pd.DataFrame:
        return self._fm.month_revenue(stock_id, start_date, end_date)

    def institutional_investors(self, stock_id: str, start_date: str, end_date: str) -> pd.DataFrame:
        return self._fm.institutional_investors(stock_id, start_date, end_date)

    def margin_short_sale(self, stock_id: str, start_date: str, end_date: str) -> pd.DataFrame:
        return self._fm.margin_short_sale(stock_id, start_date, end_date)

    def dividend(self, stock_id: str, start_date: str, end_date: str) -> pd.DataFrame:
        return self._fm.dividend(stock_id, start_date, end_date)

    def all_stock_info(self) -> pd.DataFrame:
        key = "free_stock_info"
        cache = get_cached(key, "", "", "", CACHE_EXPIRE_DAYS * 7)
        if cache is not None and not cache.empty:
            return cache
        try:
            df = self._fm.all_stock_info()
            if not df.empty:
                set_cache(key, df, "", "", "")
                return df
        except Exception as e:
            logger.warning(f"Stock info API unavailable: {e}")
        # Defensive fallback so the pipeline never hard-crashes
        return _fallback_stocks()

    def holding_shares(self, stock_id: str, start_date: str, end_date: str) -> pd.DataFrame:
        return self._fm.holding_shares(stock_id, start_date, end_date)

    def warrant_daily(self, stock_id: str, start_date: str, end_date: str) -> pd.DataFrame:
        return self._fm.warrant_daily(stock_id, start_date, end_date)

    def stock_daily_adj(self, stock_id: str, start_date: str, end_date: str) -> pd.DataFrame:
        return self._fm.stock_daily_adj(stock_id, start_date, end_date)
