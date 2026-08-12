"""0050 ETF 成份股分析、回測與預測紀錄產出。

從 src/main.py 抽出，保持 main.py 為純 CLI 入口。
"""
import json
from datetime import datetime, timedelta

import click
import pandas as pd
from loguru import logger

from src.config import (
    REPORT_DIR, SCORE_WEIGHTS, TOP_N_STOCKS,
    ETF0050_COMPONENTS, INDUSTRY_PER_BANDS, INDUSTRY_PER_DEFAULT,
)


def get_reasonable_per(stock_id: str) -> tuple[float, float]:
    """根據產業別給出合理 PER 區間（查 INDUSTRY_PER_BANDS，fallback 預設值）。"""
    return INDUSTRY_PER_BANDS.get(stock_id, INDUSTRY_PER_DEFAULT)


def analyze_etf(client, model, days=90, top_n=10, workers=10, output=""):
    """分析 0050 成份股並產出多因子報表。

    Returns True on success, False on failure.
    """
    end = datetime.now().strftime("%Y-%m-%d")
    start_dt = datetime.strptime(end, "%Y-%m-%d") - timedelta(days=days)
    start = start_dt.strftime("%Y-%m-%d")

    click.echo(f"\n{'='*65}")
    click.echo("  0050 成份股多因子分析報告")
    click.echo(f"  評估期間: {start} ~ {end}")
    click.echo(f"{'='*65}")

    per_all = client.per_pbr_list()

    valid_ids = []
    for sid in ETF0050_COMPONENTS:
        df = client.stock_price(sid, start, end)
        if not df.empty and len(df) >= 20:
            valid_ids.append(sid)

    click.echo(f"有效資料: {len(valid_ids)} / {len(ETF0050_COMPONENTS)} 檔")

    click.echo("\n[1/2] 執行多因子評分...")
    scores = model.score_universe(valid_ids, start, end, max_workers=workers)
    if scores.empty:
        click.echo("評分失敗，無法產出報表")
        click.echo(f"{'='*65}")
        return False

    enriched = []
    for _, row in scores.iterrows():
        sid = str(row["stock_id"])
        # per_all["stock_id"] is zero-padded string (see FreeDataClient.per_pbr_list)
        per_row = per_all[per_all["stock_id"] == sid] if not per_all.empty else None
        per = float(per_row["PER"].values[0]) if per_row is not None and not per_row.empty else None
        dy = float(per_row["dividend_yield"].values[0]) if per_row is not None and not per_row.empty else None
        name = str(per_row["stock_name"].values[0]) if per_row is not None and not per_row.empty else sid

        eps = row["close_price"] / per if per else None
        per_low, per_high = get_reasonable_per(sid)
        buy_low = round(eps * per_low, 1) if eps else None
        buy_high = round(eps * per_high, 1) if eps else None

        total = row["total_score"]
        tech = row["technical"]
        fund = row["fundamental"]

        if total >= 0.5 and tech >= 0.6 and fund >= 0.4:
            signal = "BUY"
        elif total <= 0.35 or (fund <= 0.1 and per and per > per_high * 1.3):
            signal = "SELL"
        else:
            signal = "HOLD"

        enriched.append({
            "stock_id": sid,
            "stock_name": name,
            "total_score": round(total, 4),
            "fundamental": round(fund, 4),
            "institutional": round(row["institutional"], 4),
            "technical": round(tech, 4),
            "warrant": round(row["warrant"], 4),
            "sentiment": round(row["sentiment"], 4),
            "close_price": row["close_price"],
            "per": round(per, 2) if per else None,
            "pbr": round(float(per_row["PBR"].values[0]), 2) if per_row is not None and not per_row.empty else None,
            "dividend_yield": round(dy, 2) if dy else None,
            "reasonable_per": [per_low, per_high],
            "suggested_buy_low": buy_low,
            "suggested_buy_high": buy_high,
            "signal": signal,
        })

    report_df = pd.DataFrame(enriched)
    report_df = report_df.sort_values("total_score", ascending=False).reset_index(drop=True)
    report_df["rank"] = range(1, len(report_df) + 1)

    click.echo(f"\n[2/2] 分析完成，共 {len(report_df)} 檔\n")
    display_cols = [
        "rank", "stock_id", "stock_name", "total_score", "fundamental",
        "technical", "close_price", "per", "dividend_yield", "signal",
        "suggested_buy_high",
    ]
    click.echo(report_df[display_cols].head(top_n).to_string(index=False))

    buys = report_df[report_df["signal"] == "BUY"]
    sells = report_df[report_df["signal"] == "SELL"]
    click.echo(f"\n  買進建議: {len(buys)} 檔")
    if not buys.empty:
        for _, r in buys.iterrows():
            click.echo(f"    {r['stock_id']} {r['stock_name']} | 現價 {r['close_price']} | 建議買點 ≤ {r['suggested_buy_high']}")
    click.echo(f"  賣出建議: {len(sells)} 檔")
    if not sells.empty:
        for _, r in sells.iterrows():
            click.echo(f"    {r['stock_id']} {r['stock_name']} | 現價 {r['close_price']} | PER {r['per']}x")

    report_path = REPORT_DIR / "etf0050_analysis.json"
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump({
            "date": end,
            "period": f"{start} ~ {end}",
            "total_stocks": len(report_df),
            "data": report_df.to_dict("records"),
        }, f, ensure_ascii=False, indent=2)
    click.echo(f"\n  JSON 報表已儲存至 {report_path}")

    if output:
        report_df.to_csv(output, index=False, encoding="utf-8-sig")
        click.echo(f"  CSV 報表已儲存至 {output}")

    click.echo(f"{'='*65}")
    return True


def build_prediction_record(model, valid_sids, pred_date, workers, lookback_days=90):
    """Score today and emit per-stock prediction record for +2 week validation.

    Schema matches what `src/validate_prediction.py` consumes:
        top-level: prediction_date, validation_date, universe, stocks[]
        each stock: stock_id, close_price, expected_direction_2w, signal, total_score
    """
    end = pred_date
    start_dt = datetime.strptime(end, "%Y-%m-%d") - timedelta(days=lookback_days)
    start = start_dt.strftime("%Y-%m-%d")

    scores = model.score_universe(valid_sids, start, end, max_workers=workers)
    if scores.empty:
        return None

    n = len(scores)
    n_sell = max(3, int(n * 0.05))  # bottom 5% (min 3) → SELL/down
    stocks = []
    for _, row in scores.iterrows():
        sid = str(row["stock_id"])
        rank = int(row["rank"])
        if rank <= TOP_N_STOCKS:
            expected, signal = "up", "BUY"
        elif rank > n - n_sell:
            expected, signal = "down", "SELL"
        else:
            expected, signal = "flat", "HOLD"
        stocks.append({
            "stock_id": sid,
            "close_price": float(row["close_price"]),
            "expected_direction_2w": expected,
            "signal": signal,
            "total_score": round(float(row["total_score"]), 4),
        })

    return {
        "prediction_date": pred_date,
        "validation_date": (datetime.strptime(pred_date, "%Y-%m-%d") + timedelta(days=14)).strftime("%Y-%m-%d"),
        "universe": "ETF0050",
        "stocks": stocks,
    }


def backtest_etf(client, model_factory, days=90, cash=1_000_000,
                 top_n=TOP_N_STOCKS, workers=10):
    """對 0050 成份股執行多因子回測 + Buy&Hold 基準，並產出預測紀錄。

    model_factory: callable(weights_dict) -> MultiFactorModel
    Returns True on success, False on failure.
    """
    from src.backtest.optimizer import run_backtest_engine

    end = datetime.now().strftime("%Y-%m-%d")
    start_dt = datetime.strptime(end, "%Y-%m-%d") - timedelta(days=days)
    start = start_dt.strftime("%Y-%m-%d")

    model = model_factory(SCORE_WEIGHTS.copy())

    click.echo(f"\n{'='*65}")
    click.echo("  0050 成份股回測與預測")
    click.echo(f"  回測期間: {start} ~ {end} ({days} 天)")
    click.echo(f"{'='*65}")

    price_data = {}
    valid_sids = []
    for sid in ETF0050_COMPONENTS:
        df = client.stock_price(sid, start, end)
        if not df.empty and len(df) >= 20:
            price_data[sid] = df
            valid_sids.append(sid)
    click.echo(f"有效資料: {len(valid_sids)} / {len(ETF0050_COMPONENTS)} 檔")

    if not valid_sids:
        click.echo("無有效資料，無法回測")
        click.echo(f"{'='*65}")
        return False

    click.echo("\n[1/3] 執行多因子策略回測...")
    r_mf = run_backtest_engine(
        cash, valid_sids, price_data, client, model,
        top_n, workers, strategy_type="multifactor",
        report_prefix="ETF0050_Multifactor",
    )

    click.echo("[2/3] 執行 Buy&Hold 基準回測...")
    r_bh = run_backtest_engine(
        cash, valid_sids, price_data, None, None,
        top_n, workers, strategy_type="buyhold",
        report_prefix="ETF0050_Buyhold",
    )

    def _fmt(r):
        return (f"{r.get('total_return_pct', 0):+.2f}% | "
                f"Sharpe {r.get('sharpe_ratio', 0):.4f} | "
                f"MaxDD {r.get('max_drawdown_pct', 0):.2f}%")

    click.echo(f"\n  [回測對比]")
    click.echo(f"    多因子   : {_fmt(r_mf)}")
    click.echo(f"    Buy&Hold : {_fmt(r_bh)}")
    click.echo(f"\n  回測報告已儲存至 {REPORT_DIR}")

    click.echo("\n[3/3] 產出預測紀錄 (供兩週後驗證)...")
    record = build_prediction_record(model, valid_sids, end, workers)
    if record is None:
        click.echo("  預測紀錄產出失敗 (評分為空)")
    else:
        record_path = REPORT_DIR / f"prediction_record_{end.replace('-', '')}.json"
        with open(record_path, "w", encoding="utf-8") as f:
            json.dump(record, f, ensure_ascii=False, indent=2)
        buys = sum(1 for s in record["stocks"] if s["signal"] == "BUY")
        sells = sum(1 for s in record["stocks"] if s["signal"] == "SELL")
        holds = sum(1 for s in record["stocks"] if s["signal"] == "HOLD")
        click.echo(f"  預測紀錄已儲存至 {record_path}")
        click.echo(f"  訊號分佈: BUY={buys} / HOLD={holds} / SELL={sells}")
        click.echo(f"  驗證日: {record['validation_date']}")
        click.echo(f"  兩週後請執行: python src/validate_prediction.py --record {record_path}")
    click.echo(f"{'='*65}")
    return True