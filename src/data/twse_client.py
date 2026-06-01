from typing import Optional
import pandas as pd
import requests
from io import StringIO
from datetime import datetime, timedelta
from loguru import logger


TWSE_URLS = {
    "daily": "https://www.twse.com.tw/exchangeReport/MI_INDEX?response=csv&date={date}&type=ALL",
    "institutional": "https://www.twse.com.tw/fund/MI_QFL?response=csv&date={date}",
    "margin": "https://www.twse.com.tw/exchangeReport/TWT93U?response=csv&date={date}",
}


def _twse_date_str(d: datetime) -> str:
    return d.strftime("%Y%m%d")


def fetch_twse_daily(date: str = "") -> pd.DataFrame:
    if not date:
        date = _twse_date_str(datetime.now() - timedelta(days=1))
    url = TWSE_URLS["daily"].format(date=date)
    try:
        resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
        resp.encoding = "utf-8"
        lines = [l.strip() for l in resp.text.split("\n") if l.strip() and not l.startswith("=")]
        csv_str = "\n".join(lines[1:])
        df = pd.read_csv(StringIO(csv_str), thousands=",")
        return df
    except Exception as e:
        logger.warning(f"TWSE daily fetch failed for {date}: {e}")
        return pd.DataFrame()


def fetch_twse_institutional(date: str = "") -> pd.DataFrame:
    if not date:
        date = _twse_date_str(datetime.now() - timedelta(days=1))
    url = TWSE_URLS["institutional"].format(date=date)
    try:
        resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
        resp.encoding = "utf-8"
        lines = [l.strip() for l in resp.text.split("\n") if l.strip()]
        csv_str = "\n".join(lines)
        df = pd.read_csv(StringIO(csv_str), thousands=",")
        return df
    except Exception as e:
        logger.warning(f"TWSE institutional fetch failed for {date}: {e}")
        return pd.DataFrame()


def fetch_tpex_daily(date: str = "") -> pd.DataFrame:
    from src.config import DATA_DIR
    if not date:
        date = _twse_date_str(datetime.now() - timedelta(days=1))
    url = f"https://www.tpex.org.tw/web/stock/aftertrading/otc_quotes_no1430/stk_wn1430_result.php?l=zh-tw&d={date}&se=AL"
    try:
        resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
        resp.encoding = "utf-8"
        data = resp.json()
        if "aaData" in data:
            return pd.DataFrame(data["aaData"])
        return pd.DataFrame()
    except Exception as e:
        logger.warning(f"TPEx fetch failed for {date}: {e}")
        return pd.DataFrame()
