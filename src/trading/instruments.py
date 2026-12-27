"""TWSE and TPEx instrument reference data for order entry."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import re

from lxml import etree, html
import pandas as pd
import requests

from src.config import _ensure_dirs
from src.data.cache_manager import get_cached, set_cache


SYMBOL_FORMAT = re.compile(r"(?:[1-9]\d{3}|00\d{2,4})", flags=re.ASCII)
SOURCE = "https://isin.twse.com.tw/isin/C_public.jsp"
CACHE_KEY = "trading_isin_stock_etf"


class InstrumentError(ValueError):
    pass


@dataclass(frozen=True)
class Instrument:
    symbol: str
    name: str
    market: str


def _parse_listing(content, market):
    page = html.fromstring(content)
    items = {}
    for row in page.xpath("//tr[td]"):
        cells = row.xpath("./td")
        if len(cells) < 6:
            continue
        identifying = cells[0].text_content().split(maxsplit=1)
        if len(identifying) != 2 or cells[3].text_content().strip() != market:
            continue
        symbol, name = identifying
        cfi = cells[5].text_content().strip()
        if not SYMBOL_FORMAT.fullmatch(symbol):
            continue
        if (symbol.startswith("00") and cfi.startswith("CE")) or (
            not symbol.startswith("00") and cfi.startswith("ES")
        ):
            items[symbol] = Instrument(symbol, name, market)
    return items


def _read_market(mode_market):
    mode, market = mode_market
    response = requests.get(SOURCE, params={"strMode": mode}, timeout=20)
    response.raise_for_status()
    items = _parse_listing(response.content.decode("cp950"), market)
    if len(items) < 100:
        raise InstrumentError(f"{market}證券名錄內容不完整，請稍後重試")
    return items


def listed_instruments():
    _ensure_dirs()
    cached = get_cached(CACHE_KEY, max_age_days=1 / 48)
    if cached is not None and not cached.empty:
        return {
            row.stock_id: Instrument(row.stock_id, row.name, row.market)
            for row in cached.itertuples(index=False)
        }
    try:
        with ThreadPoolExecutor(max_workers=2) as workers:
            listed, otc = workers.map(_read_market, ((2, "上市"), (4, "上櫃")))
    except InstrumentError:
        raise
    except (requests.RequestException, ValueError, etree.LxmlError):
        raise InstrumentError("目前無法核對官方上市櫃名錄，請稍後重試") from None
    result = listed | otc
    set_cache(CACHE_KEY, pd.DataFrame(
        [{"stock_id": item.symbol, "name": item.name, "market": item.market} for item in result.values()]
    ))
    return result


def lookup_instrument(symbol):
    item = listed_instruments().get(symbol)
    if item is None:
        raise InstrumentError(f"{symbol} 不在支援的上市櫃股票或 ETF 名錄中，請核對代號")
    return item
