import pandas as pd
import numpy as np
from loguru import logger
from concurrent.futures import ThreadPoolExecutor, as_completed
from tqdm import tqdm

from src.config import SCORE_WEIGHTS
from src.features.fundamental import calc_fundamental_score
from src.features.institutional import calc_institutional_score
from src.features.technical import calc_technical_score
from src.features.warrant import calc_warrant_score
from src.features.sentiment import calc_sentiment_score


def safe_fetch(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception as e:
        logger.debug(f"Data fetch failed ({fn.__name__}): {e}")
        return pd.DataFrame()


def latest_data_date(frame, end_date):
    if "date" not in frame:
        return None
    dates = pd.to_datetime(frame["date"], errors="coerce")
    latest = dates[dates <= pd.Timestamp(end_date)].max()
    return latest.date().isoformat() if pd.notna(latest) else None


class MultiFactorModel:
    def __init__(self, client, weights=None):
        self.client = client
        self.weights = weights or SCORE_WEIGHTS.copy()

    def score_stock(self, stock_id: str, start_date: str, end_date: str) -> dict | None:
        try:
            # We assume clients support stock_price; for others, we might need a unified interface
            price = safe_fetch(self.client.stock_price, stock_id, start_date, end_date)
            if price.empty or len(price) < 20:
                return None
            
            # For non-TW markets, some metrics might be unavailable, we handle this gracefully
            fundamental = 0.5
            institutional = 0.5
            warrant_s = 0.5
            sentiment = 0.5
            factor_dates = {}
            
            # Only compute if supported by client (TaiwanMarketClient)
            if hasattr(self.client, 'month_revenue'):
                revenue = safe_fetch(self.client.month_revenue, stock_id, start_date, end_date)
                per = safe_fetch(self.client.per_pbr, stock_id, start_date, end_date)
                dividend = safe_fetch(self.client.dividend, stock_id, start_date, end_date)
                fundamental = calc_fundamental_score(stock_id, price, revenue, per, dividend)
                factor_dates["revenue"] = latest_data_date(revenue, end_date)
                factor_dates["per"] = latest_data_date(per, end_date)
                
            if hasattr(self.client, 'institutional_investors'):
                inst = safe_fetch(self.client.institutional_investors, stock_id, start_date, end_date)
                institutional = calc_institutional_score(stock_id, inst)
                factor_dates["institutional"] = latest_data_date(inst, end_date)
                
            technical = calc_technical_score(stock_id, price)
            
            if hasattr(self.client, 'warrant_daily'):
                warrant = safe_fetch(self.client.warrant_daily, stock_id, start_date, end_date)
                warrant_s = calc_warrant_score(stock_id, warrant)

            if hasattr(self.client, 'margin_short_sale'):
                margin = safe_fetch(self.client.margin_short_sale, stock_id, start_date, end_date)
                holdings = safe_fetch(self.client.holding_shares, stock_id, start_date, end_date)
                sentiment = calc_sentiment_score(stock_id, margin, holdings)

            total = (
                fundamental * self.weights["fundamental"]
                + institutional * self.weights["institutional"]
                + technical * self.weights["technical"]
                + warrant_s * self.weights["warrant"]
                + sentiment * self.weights["sentiment"]
            )

            return {
                "stock_id": stock_id,
                "total_score": round(total, 4),
                "fundamental": round(fundamental, 4),
                "institutional": round(institutional, 4),
                "technical": round(technical, 4),
                "warrant": round(warrant_s, 4),
                "sentiment": round(sentiment, 4),
                "close_price": round(price["Close"].iloc[-1], 2) if "Close" in price.columns else 0,
                "price_date": pd.Timestamp(
                    price["date"].iloc[-1] if "date" in price else price.index[-1]
                ).date().isoformat(),
                "factor_dates": factor_dates,
            }
        except Exception as e:
            logger.debug(f"Failed to score {stock_id}: {e}")
            return None

    def score_universe(self, stock_ids: list, start_date: str,
                       end_date: str, max_workers: int = 5) -> pd.DataFrame:
        results = []
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            fut_map = {
                executor.submit(self.score_stock, sid, start_date, end_date): sid
                for sid in stock_ids
            }
            for fut in tqdm(as_completed(fut_map), total=len(fut_map), desc="Scoring stocks"):
                result = fut.result()
                if result:
                    results.append(result)

        df = pd.DataFrame(results)
        if not df.empty:
            df = df.sort_values("total_score", ascending=False).reset_index(drop=True)
            df["rank"] = range(1, len(df) + 1)
        return df
