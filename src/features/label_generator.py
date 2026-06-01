import pandas as pd
import numpy as np


FORWARD_DAYS = 5


def generate_labels(price_df: pd.DataFrame, forward_days: int = FORWARD_DAYS) -> pd.DataFrame:
    if price_df.empty or len(price_df) < forward_days + 20:
        return pd.DataFrame()

    df = price_df[["date", "Close"]].sort_values("date").copy()
    df["forward_ret"] = df["Close"].shift(-forward_days) / df["Close"] - 1
    df["label_cls"] = np.select(
        [df["forward_ret"] > 0.02, df["forward_ret"] < -0.02],
        [1, -1],
        default=0,
    )
    df = df.dropna(subset=["forward_ret"])
    return df[["date", "forward_ret", "label_cls"]].reset_index(drop=True)
