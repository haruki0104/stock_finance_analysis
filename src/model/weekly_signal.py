import pandas as pd
import numpy as np
from loguru import logger
from concurrent.futures import ThreadPoolExecutor, as_completed
from tqdm import tqdm

from src.config import (
    TOP_N_WEEKLY,
    STOP_LOSS_PCT,
    TAKE_PROFIT_PCT,
    MAX_POSITION_PCT,
)
from src.features.short_term import compute_short_term_features, FEATURE_COLUMNS
from src.model.short_term_model import ShortTermModel


def compute_stock_features(
    client, stock_id: str, lookback_days: int = 60
) -> pd.DataFrame | None:
    from datetime import datetime, timedelta

    end = datetime.now()
    start = end - timedelta(days=lookback_days * 2)
    price = client.stock_price(
        stock_id, start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")
    )
    if price.empty or len(price) < 30:
        return None

    try:
        inst = client.institutional_investors(
            stock_id, start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")
        )
    except Exception as e:
        logger.debug(f"Institutional data unavailable for {stock_id}: {e}")
        inst = None

    feats = compute_short_term_features(price, inst)
    if feats.empty:
        return None
    feats["stock_id"] = stock_id
    return feats


def generate_weekly_signals(
    client,
    model: ShortTermModel,
    stock_ids: list[str],
    lookback_days: int = 60,
    top_n: int = TOP_N_WEEKLY,
    max_workers: int = 10,
) -> pd.DataFrame:
    all_feats = []
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        fut_map = {
            ex.submit(compute_stock_features, client, sid, lookback_days): sid
            for sid in stock_ids
        }
        for fut in tqdm(
            as_completed(fut_map), total=len(fut_map), desc="Computing features"
        ):
            try:
                result = fut.result()
                if result is not None and not result.empty:
                    all_feats.append(result)
            except Exception as e:
                logger.debug(f"Feature computation failed: {e}")
                continue

    if not all_feats:
        logger.error("No features computed")
        return pd.DataFrame()

    all_feats = pd.concat(all_feats, ignore_index=True)

    predictions = model.predict(all_feats)
    if predictions.empty:
        return pd.DataFrame()

    agg = (
        predictions.groupby("stock_id")
        .last()
        .reset_index()
        .sort_values("p_up", ascending=False)
    )
    agg["rank"] = range(1, len(agg) + 1)

    agg["signal"] = "HOLD"
    agg.loc[agg["rank"] <= top_n, "signal"] = "BUY"

    sell_threshold = len(agg) - max(3, int(len(agg) * 0.05))
    agg.loc[agg["rank"] >= sell_threshold, "signal"] = "SELL"

    agg["suggested_position_pct"] = 0.0
    n_buy = (agg["signal"] == "BUY").sum()
    if n_buy > 0:
        position_per = min(MAX_POSITION_PCT, 100.0 / n_buy)
        agg.loc[agg["signal"] == "BUY", "suggested_position_pct"] = round(
            position_per, 1
        )

    agg["stop_loss_pct"] = STOP_LOSS_PCT * 100
    agg["take_profit_pct"] = TAKE_PROFIT_PCT * 100
    agg["confidence"] = pd.cut(
        agg["p_up"],
        bins=[0, 0.3, 0.45, 0.55, 0.7, 1.0],
        labels=["very_low", "low", "medium", "high", "very_high"],
    )

    cols = [
        "rank",
        "stock_id",
        "p_up",
        "expected_return",
        "signal",
        "suggested_position_pct",
        "stop_loss_pct",
        "take_profit_pct",
        "confidence",
    ]
    return agg[cols].round({"p_up": 4, "expected_return": 4})
