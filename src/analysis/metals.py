"""貴金屬（黃金／白銀）與台灣掛牌相關 ETF 的價位評估。

價位本身由 src.analysis.price_levels 依價格結構推導；本模組只負責
挑選標的、抓價、加上金銀比與「機構情境參考」。

情境參考（CONSENSUS）是人工維護的靜態資料，有明確的 as_of 日期，
不會自動更新；它只作為價位規劃的背景，不參與價位計算。
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd
import yfinance as yf
from loguru import logger

from src.analysis.price_levels import LevelError, evaluate_levels, render_levels
from src.data.cache_manager import get_cached, set_cache
from src.config import CACHE_EXPIRE_DAYS

METALS = {
    "GC=F": {"name": "黃金（COMEX 期貨）", "unit": "美元／盎司", "kind": "metal"},
    "SI=F": {"name": "白銀（COMEX 期貨）", "unit": "美元／盎司", "kind": "metal"},
    "00635U.TW": {"name": "元大 S&P 黃金", "unit": "台幣", "kind": "etf", "leverage": 1},
    "00708L.TW": {"name": "元大 S&P 黃金正 2", "unit": "台幣", "kind": "etf", "leverage": 2},
    "00738U.TW": {"name": "元大道瓊白銀", "unit": "台幣", "kind": "etf", "leverage": 1},
}
METAL_SYMBOLS = ("GC=F", "SI=F")

# 機構對 2027 年的看法。人工整理，需自行更新；不參與價位計算。
CONSENSUS_AS_OF = "2026-12-24"
CONSENSUS = {
    "GC=F": {
        "summary": "多數機構：上半年打底／承壓（1 月可能再升息），下半年隨 Fed 轉降息轉強。",
        "forecasts": [
            {"source": "ING", "horizon": "2027 均價", "value": "$4,200",
             "note": "上半年均價約 $4,000、Q4 約 $4,500"},
            {"source": "Morningstar", "horizon": "2027 均價", "value": "$4,290", "note": ""},
            {"source": "State Street", "horizon": "2027 年底", "value": "$4,000–4,750",
             "note": "基準情境 65%；空頭 $3,250–4,000（25%）"},
            {"source": "Citi", "horizon": "6–12 個月", "value": "$4,200",
             "note": "3 個月目標 $3,700"},
            {"source": "Capital Economics", "horizon": "2027 上半年", "value": "下探 $3,000",
             "note": "明顯低於共識"},
            {"source": "Goldman / UBS", "horizon": "2027 年底", "value": "$4,650 / $5,000",
             "note": "偏多"},
        ],
    },
    "SI=F": {
        "summary": "離散度極大：供給赤字收窄、太陽能用銀減薄是壓力，投資需求回流才是推升關鍵。",
        "forecasts": [
            {"source": "ING", "horizon": "2027 均價", "value": "$49", "note": "Q4 約 $54"},
            {"source": "Commerzbank", "horizon": "2027 年底", "value": "$50", "note": ""},
            {"source": "World Bank", "horizon": "2027 均價", "value": "$62", "note": ""},
            {"source": "UBS", "horizon": "2027 年中／年底", "value": "$60 / $65", "note": ""},
            {"source": "Metals Focus", "horizon": "2027 均價", "value": "$84.40",
             "note": "Q4 突破 $90，須靠 ETF 資金回流"},
            {"source": "Heraeus", "horizon": "2027 區間", "value": "$35–75", "note": "波動最大"},
        ],
    },
}

MACRO_WATCH = [
    "1 月 FOMC：只升 1 碼後轉觀望＝符合基準情境；暗示更多次升息＝黃金下探 52 週低點",
    "美國 CPI 與 10 年期實質利率：實質利率續升對金銀不利",
    "DXY：站上 107–108 不利；跌破 103 為轉多訊號",
    "央行買盤與黃金 ETF 資金流（北美已見流出）",
    "白銀：太陽能用銀量、白銀 ETF 是否回流",
]


def fetch_series(symbol: str, years: int = 2) -> pd.DataFrame:
    """抓取日線（含快取）。回傳欄位 date/Open/High/Low/Close/Volume。"""
    end = datetime.now().date()
    start = end - timedelta(days=int(years * 365) + 10)
    start_str, end_str = start.isoformat(), end.isoformat()

    cached = get_cached("metals_yf", symbol, start_str, end_str, CACHE_EXPIRE_DAYS)
    if cached is not None and not cached.empty:
        return cached

    frame = yf.Ticker(symbol).history(start=start_str, end=end_str, interval="1d",
                                      auto_adjust=False)
    if frame is None or frame.empty:
        raise LevelError(f"yfinance 取不到 {symbol} 的價格資料")

    frame = frame.reset_index()
    frame.columns = [str(c).capitalize() for c in frame.columns]
    frame = frame.rename(columns={"Date": "date"})
    keep = [c for c in ("date", "Open", "High", "Low", "Close", "Volume") if c in frame.columns]
    frame = frame[keep].dropna(subset=["Close"])
    if frame.empty:
        raise LevelError(f"{symbol} 的價格資料為空")

    set_cache("metals_yf", frame, symbol, start_str, end_str)
    return frame


def gold_silver_ratio(years: int = 1) -> dict | None:
    """金銀比＝黃金價 ÷ 白銀價，數值偏高代表白銀相對便宜。"""
    try:
        gold = fetch_series("GC=F", years=years)["Close"]
        silver = fetch_series("SI=F", years=years)["Close"]
    except Exception as error:  # 網路或資料問題不應讓整頁失敗
        logger.warning(f"Gold/silver ratio unavailable: {error}")
        return None
    if gold.empty or silver.empty:
        return None
    latest = float(gold.iloc[-1]) / float(silver.iloc[-1])
    history = (gold / silver).dropna()
    window = history.tail(min(len(history), 252))
    return {
        "current": round(latest, 2),
        "mean_1y": round(float(window.mean()), 2),
        "min_1y": round(float(window.min()), 2),
        "max_1y": round(float(window.max()), 2),
    }


def evaluate_metal(symbol: str, *, price_df: pd.DataFrame | None = None) -> dict:
    """回傳單一貴金屬／ETF 的價位評估。price_df 可注入以利測試。"""
    if symbol not in METALS:
        raise LevelError(f"{symbol} 不在貴金屬清單中")
    frame = fetch_series(symbol) if price_df is None else price_df
    levels = evaluate_levels(frame)
    return {"symbol": symbol, **METALS[symbol], "levels": levels,
            "consensus": CONSENSUS.get(symbol)}


def evaluate_all(*, symbols: tuple[str, ...] = tuple(METALS)) -> list[dict]:
    results = []
    for symbol in symbols:
        try:
            results.append(evaluate_metal(symbol))
        except Exception as error:
            logger.warning(f"Metal evaluation failed for {symbol}: {error}")
            results.append({"symbol": symbol, **METALS[symbol], "error": str(error)})
    return results


def render_metal(result: dict) -> list[str]:
    """把單一貴金屬的評估轉成可讀文字。"""
    if "error" in result:
        return [f"{result['symbol']} {result['name']}：{result['error']}"]
    lines = render_levels(result["levels"], label=f"{result['symbol']} {result['name']}")
    consensus = result.get("consensus")
    if consensus:
        lines.append(f"機構情境參考（{CONSENSUS_AS_OF}，人工維護）：{consensus['summary']}")
        for item in consensus["forecasts"]:
            note = f"（{item['note']}）" if item["note"] else ""
            lines.append(f"  - {item['source']}｜{item['horizon']}｜{item['value']}{note}")
    return lines
