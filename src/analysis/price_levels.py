"""以價格結構推導買賣價位的引擎。

價位全部由價格序列本身推導，不做預測、不引用外部目標價：

- 支撐／壓力：20／60／252 日高低點，以及 5～200 日均線
- 波動尺度：ATR(14)，決定價位帶的寬度與停損距離
- 分批：支撐帶分三批買進、壓力帶分三批賣出
- 停損：跌破最深買進區間下緣 1 個 ATR，視為結構破壞
- 部位：以「單筆風險預算 ÷ 進場到停損的距離」回推建議部位比重

結構基準用 60 日低點而非 52 週低點：長期上升的標的其 52 週低點可能遠在
現價之下（例如一年內翻倍），拿它當深水區與停損會得出沒有意義的距離。
52 週高低點仍會列出作為背景資訊。

同一套規則同時套用於個股與貴金屬，讓「評估說明」有一致的可比較基準。
輸出是情境規劃，不是保證，也不構成投資建議。
"""
from __future__ import annotations

import pandas as pd

DEFAULT_ATR_PERIOD = 14
DEFAULT_RISK_PCT = 0.01  # 單筆交易可承受的資金損失比例（1%）
TRANCHE_WEIGHTS = (0.30, 0.40, 0.30)  # 三批買進的資金比重


class LevelError(ValueError):
    """價格資料不足或格式不符，無法推導價位。"""


def _normalize(price_df: pd.DataFrame) -> pd.DataFrame:
    """整理成含 date/High/Low/Close 且依日期遞增的資料表。"""
    if price_df is None or price_df.empty:
        raise LevelError("沒有價格資料")

    frame = price_df.copy()
    if "date" not in frame.columns:
        frame = frame.reset_index().rename(columns={frame.index.name or "index": "date"})
        if "date" not in frame.columns:  # 索引無名時 reset_index 會產生 "index"
            frame = frame.rename(columns={frame.columns[0]: "date"})

    if "Close" not in frame.columns:
        raise LevelError("價格資料缺少 Close 欄位")

    for column in ("High", "Low"):
        if column not in frame.columns:
            frame[column] = frame["Close"]

    frame = frame.dropna(subset=["Close"]).sort_values("date").reset_index(drop=True)
    if len(frame) < 20:
        raise LevelError("價格資料少於 20 筆，無法推導可靠價位")
    return frame


def _atr(frame: pd.DataFrame, period: int = DEFAULT_ATR_PERIOD) -> float:
    high, low, close = frame["High"], frame["Low"], frame["Close"]
    previous = close.shift(1)
    true_range = pd.concat(
        [(high - low).abs(), (high - previous).abs(), (low - previous).abs()], axis=1
    ).max(axis=1)
    window = min(period, max(1, len(true_range) - 1))
    value = true_range.tail(window + 1).iloc[1:].mean()
    if pd.isna(value) or value <= 0:
        value = (high - low).tail(window).mean()
    if pd.isna(value) or value <= 0:
        raise LevelError("無法計算 ATR（價格波動為零或資料異常）")
    return float(value)


def _moving_average(close: pd.Series, window: int) -> float | None:
    if len(close) < window:
        return None
    return float(close.rolling(window).mean().iloc[-1])


def _extreme(series: pd.Series, window: int, how: str) -> float:
    window = min(window, len(series))
    return float(series.tail(window).min() if how == "min" else series.tail(window).max())


def _band(low: float, high: float) -> dict:
    low, high = min(low, high), max(low, high)
    return {"low": round(low, 4), "high": round(high, 4), "mid": round((low + high) / 2, 4)}


def _build_buy_zones(frame: pd.DataFrame, atr: float) -> list[dict]:
    low_20 = _extreme(frame["Low"], 20, "min")
    low_60 = _extreme(frame["Low"], 60, "min")

    raw = [
        (low_20, low_20 + atr * 1.00, "20 日低點（近端支撐）+1 ATR", TRANCHE_WEIGHTS[0]),
        (low_60, min(low_60 + atr * 0.75, low_20), "60 日低點（中期支撐）+0.75 ATR", TRANCHE_WEIGHTS[1]),
        (low_60 - atr * 1.50, low_60 - atr * 0.50, "跌破 60 日低點（空頭情境）", TRANCHE_WEIGHTS[2]),
    ]

    zones = []
    for index, (low, high, basis, weight) in enumerate(raw, start=1):
        if high <= low:  # 價位帶被壓縮到反轉，改用最小寬度
            high = low + atr * 0.25
        zones.append({**_band(low, high), "tranche": index, "basis": basis, "weight": weight})
    zones.sort(key=lambda z: z["low"], reverse=True)
    for index, zone in enumerate(zones, start=1):
        zone["tranche"] = index
    return zones


def _build_sell_targets(frame: pd.DataFrame, atr: float, current: float,
                        moving_averages: dict) -> list[dict]:
    """把現價之上的結構壓力聚成最多三個賣出價位帶。"""
    candidates = [
        (_extreme(frame["High"], 20, "max"), "20 日高點"),
        (moving_averages.get("ma50"), "MA50"),
        (moving_averages.get("ma100"), "MA100"),
        (_extreme(frame["High"], 60, "max"), "60 日高點"),
        (moving_averages.get("ma200"), "MA200"),
        (_extreme(frame["High"], 252, "max"), "52 週高點"),
    ]
    levels = sorted((value, name) for value, name in candidates
                    if value is not None and value > current)
    if not levels:
        return []

    # 相距不到半個 ATR 的壓力視為同一帶
    clusters: list[dict] = []
    for value, name in levels:
        if clusters and value - clusters[-1]["max"] <= atr * 0.5:
            clusters[-1]["max"] = value
            clusters[-1]["names"].append(name)
        else:
            clusters.append({"min": value, "max": value, "names": [name]})

    targets = []
    for cluster in clusters[:3]:
        band = _band(cluster["min"] - atr * 0.25, cluster["max"] + atr * 0.50)
        targets.append({**band, "basis": "／".join(cluster["names"])})
    for index, target in enumerate(targets, start=1):
        target["tranche"] = index
        target["weight"] = round(1 / len(targets), 4)
    return targets


def _regime(frame: pd.DataFrame, current: float, moving_averages: dict) -> dict:
    ma20, ma50, ma200 = (moving_averages.get(k) for k in ("ma20", "ma50", "ma200"))
    above_20 = ma20 is not None and current > ma20
    above_50 = ma50 is not None and current > ma50
    above_200 = ma200 is not None and current > ma200

    if above_20 and above_50 and above_200:
        label = "多頭排列（站上主要均線）"
    elif not above_20 and not above_50 and (ma200 is None or not above_200):
        label = "空頭排列（跌破主要均線）"
    else:
        label = "均線糾結／盤整"
    return {"label": label, "above_ma20": above_20, "above_ma50": above_50,
            "above_ma200": above_200}


def evaluate_levels(price_df: pd.DataFrame, *, risk_pct: float = DEFAULT_RISK_PCT,
                    atr_period: int = DEFAULT_ATR_PERIOD) -> dict:
    """由價格序列推導買進區間、賣出價位、停損與部位建議。"""
    frame = _normalize(price_df)
    close = frame["Close"]
    current = float(close.iloc[-1])
    atr = _atr(frame, atr_period)

    moving_averages = {
        f"ma{window}": _moving_average(close, window) for window in (5, 10, 20, 50, 100, 200)
    }
    moving_averages = {k: (round(v, 4) if v is not None else None)
                       for k, v in moving_averages.items()}

    buy_zones = _build_buy_zones(frame, atr)
    sell_targets = _build_sell_targets(frame, atr, current, moving_averages)

    low_252 = _extreme(frame["Low"], 252, "min")
    # 停損放在最深買進區間下緣再 1 個 ATR：跌破代表整個支撐結構失效
    stop_loss = round(buy_zones[-1]["low"] - atr * 1.0, 4)

    entry = buy_zones[0]["mid"]
    risk_per_share = entry - stop_loss
    reward_risk = [round((target["mid"] - entry) / risk_per_share, 2)
                   for target in sell_targets] if risk_per_share > 0 else []
    position_pct = round(min(1.0, risk_pct * entry / risk_per_share) * 100, 2) if risk_per_share > 0 else None

    return {
        "as_of": str(frame["date"].iloc[-1])[:10],
        "current": round(current, 4),
        "atr14": round(atr, 4),
        "atr_pct": round(atr / current * 100, 2),
        "moving_averages": moving_averages,
        "range": {
            "low_20": round(_extreme(frame["Low"], 20, "min"), 4),
            "high_20": round(_extreme(frame["High"], 20, "max"), 4),
            "low_60": round(_extreme(frame["Low"], 60, "min"), 4),
            "high_60": round(_extreme(frame["High"], 60, "max"), 4),
            "low_252": round(low_252, 4),
            "high_252": round(_extreme(frame["High"], 252, "max"), 4),
        },
        "regime": _regime(frame, current, moving_averages),
        "buy_zones": buy_zones,
        "sell_targets": sell_targets,
        "stop_loss": stop_loss,
        "risk": {
            "entry": round(entry, 4),
            "stop": stop_loss,
            "risk_pct_from_entry": round((entry - stop_loss) / entry * 100, 2),
            "reward_risk": reward_risk,
            "risk_budget_pct": round(risk_pct * 100, 2),
            "suggested_position_pct": position_pct,
        },
        "samples": len(frame),
    }


def render_levels(levels: dict, label: str = "") -> list[str]:
    """把 evaluate_levels 的結果轉成可讀的「評估說明」文字。"""
    def money(value):
        return f"{value:,.2f}"

    head = f"{label} " if label else ""
    lines = [
        f"{head}資料截止 {levels['as_of']}　現價 {money(levels['current'])}　"
        f"ATR14 {money(levels['atr14'])}（{levels['atr_pct']:.2f}%）",
        f"結構：{levels['regime']['label']}　"
        f"20 日區間 {money(levels['range']['low_20'])}–{money(levels['range']['high_20'])}　"
        f"52 週區間 {money(levels['range']['low_252'])}–{money(levels['range']['high_252'])}",
        "買進區間（分三批）：",
    ]
    for zone in levels["buy_zones"]:
        lines.append(f"  第 {zone['tranche']} 批 {money(zone['low'])}–{money(zone['high'])}"
                     f"（資金 {zone['weight'] * 100:.0f}%）— {zone['basis']}")
    lines.append("賣出價位（分三批）：")
    for target in levels["sell_targets"]:
        lines.append(f"  第 {target['tranche']} 批 {money(target['low'])}–{money(target['high'])}"
                     f"（減碼 {target['weight'] * 100:.0f}%）— {target['basis']}")
    if not levels["sell_targets"]:
        lines.append("  現價已高於所有結構壓力，改用移動停利（跌破 20 日均線出場）")
    risk = levels["risk"]
    lines.append(f"停損 {money(risk['stop'])}（跌破最深買進區間下緣 1 ATR，視為結構破壞）")
    if risk["reward_risk"]:
        lines.append("報酬風險比（以第 1 批進場價計）："
                     + "、".join(f"第 {i} 目標 {r:.2f}" for i, r in enumerate(risk["reward_risk"], 1)))
    if risk["suggested_position_pct"] is not None:
        lines.append(f"部位建議：單筆風險預算 {risk['risk_budget_pct']:.1f}% 資金、"
                     f"停損距離 {risk['risk_pct_from_entry']:.1f}% → 約可投入 "
                     f"{risk['suggested_position_pct']:.1f}% 資金")
    return lines


def format_levels(levels: dict, label: str = "") -> str:
    return "\n".join(render_levels(levels, label))
