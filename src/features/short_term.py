import pandas as pd
import numpy as np


FEATURE_COLUMNS = [
    "ret_1", "ret_3", "ret_5", "ret_10", "ret_20",
    "rsi_6", "rsi_14",
    "atr_14",
    "vol_ratio_5_20",
    "ma_dev_5", "ma_dev_10", "ma_dev_20",
    "macd", "macd_signal", "macd_diff",
    "bb_pos",
]


def _rsi(series: pd.Series, period: int) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = (-delta).clip(lower=0)
    avg_g = gain.rolling(period, min_periods=period).mean()
    avg_l = loss.rolling(period, min_periods=period).mean()
    rs = avg_g / avg_l.replace(0, np.nan)
    rsi = 100 - (100 / (1 + rs))
    return rsi


def _atr(df: pd.DataFrame, period: int) -> pd.Series:
    high = df["High"]
    low = df["Low"]
    close = df["Close"]
    tr = pd.concat([
        high - low,
        (high - close.shift()).abs(),
        (low - close.shift()).abs(),
    ], axis=1).max(axis=1)
    return tr.rolling(period, min_periods=period).mean()


def _vwap(df: pd.DataFrame, period: int) -> pd.Series:
    tp = (df["High"] + df["Low"] + df["Close"]) / 3
    v = df["Volume"].replace(0, np.nan)
    vwap = (tp * v).rolling(period).sum() / v.rolling(period).sum()
    return vwap


def compute_short_term_features(
    price_df: pd.DataFrame,
    inst_df: pd.DataFrame | None = None,
) -> pd.DataFrame:
    if price_df.empty or len(price_df) < 30:
        return pd.DataFrame()

    df = price_df.sort_values("date").copy()
    close = df["Close"]
    volume = df["Volume"].replace(0, np.nan)
    n = len(df)

    features = pd.DataFrame(index=df.index)
    features["date"] = df["date"]

    features["ret_1"] = close.pct_change(1)
    features["ret_3"] = close.pct_change(3)
    features["ret_5"] = close.pct_change(5)
    features["ret_10"] = close.pct_change(10)
    features["ret_20"] = close.pct_change(20)

    features["rsi_6"] = _rsi(close, 6)
    features["rsi_14"] = _rsi(close, 14)

    atr = _atr(df, 14)
    features["atr_14"] = atr / close.replace(0, np.nan)

    vol_5 = volume.rolling(5, min_periods=5).mean()
    vol_20 = volume.rolling(20, min_periods=20).mean()
    features["vol_ratio_5_20"] = vol_5 / vol_20.replace(0, np.nan)

    ma5 = close.rolling(5, min_periods=5).mean()
    ma10 = close.rolling(10, min_periods=10).mean()
    ma20 = close.rolling(20, min_periods=20).mean()
    features["ma_dev_5"] = (close - ma5) / ma5.replace(0, np.nan)
    features["ma_dev_10"] = (close - ma10) / ma10.replace(0, np.nan)
    features["ma_dev_20"] = (close - ma20) / ma20.replace(0, np.nan)

    ema12 = close.ewm(span=12).mean()
    ema26 = close.ewm(span=26).mean()
    macd_line = ema12 - ema26
    macd_signal = macd_line.ewm(span=9).mean()
    features["macd"] = macd_line
    features["macd_signal"] = macd_signal
    features["macd_diff"] = macd_line - macd_signal

    bb_mid = close.rolling(20, min_periods=20).mean()
    bb_std = close.rolling(20, min_periods=20).std()
    bb_upper = bb_mid + 2 * bb_std
    bb_lower = bb_mid - 2 * bb_std
    features["bb_pos"] = np.where(
        (bb_upper - bb_lower) != 0,
        (close - bb_lower) / (bb_upper - bb_lower),
        0.5,
    )

    if inst_df is not None and not inst_df.empty:
        inst = inst_df.sort_values("date").copy()
        if "date" in inst.columns:
            inst["date"] = pd.to_datetime(inst["date"])
            inst_grouped = inst.groupby("date").agg(
                inst_net=("buy", lambda x: x.sum() - inst.loc[x.index, "sell"].sum()
                          if "sell" in inst.columns else 0)
            ).reset_index()
            features = features.merge(
                inst_grouped[["date", "inst_net"]], on="date", how="left"
            )
            features["inst_net_3d"] = (
                features["inst_net"].fillna(0).rolling(3, min_periods=1).sum()
            )
            features = features.drop(columns=["inst_net"])
        else:
            features["inst_net_3d"] = 0.0
    else:
        features["inst_net_3d"] = 0.0

    features = features.dropna()
    return features.reset_index(drop=True)
