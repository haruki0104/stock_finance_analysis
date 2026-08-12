#!/usr/bin/env python3
"""
預測結果驗證腳本
使用方式:
    python src/validate_prediction.py --record reports/prediction_record_YYYYMMDD.json

驗證邏輯:
    - 讀取 prediction_record 中的每檔股票 predicted_direction_2w
    - 抓取驗證日當天股價，與預測日收盤價比較
    - 計算方向準確率 (up/down/flat)
    - 若準確率 >= 80%，輸出建議更新模型訊息
"""
import sys
import json
import click
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.data.free_data_client import FreeDataClient


def validate_record(record_path: str) -> dict:
    with open(record_path, "r", encoding="utf-8") as f:
        record = json.load(f)

    pred_date = record["prediction_date"]
    val_date = record.get("validation_date")
    stocks = record["stocks"]

    if not val_date:
        val_date = (datetime.strptime(pred_date, "%Y-%m-%d") + timedelta(days=14)).strftime("%Y-%m-%d")

    client = FreeDataClient()
    results = []
    correct = 0
    total = 0

    click.echo(f"\n{'='*60}")
    click.echo(f"  預測驗證報告")
    click.echo(f"  預測日: {pred_date}  →  驗證日: {val_date}")
    click.echo(f"{'='*60}")

    for s in stocks:
        sid = s["stock_id"]
        pred_close = s["close_price"]
        expected = s["expected_direction_2w"]
        signal = s["signal"]

        # 抓取驗證日股價
        df = client.stock_price(sid, val_date, val_date)
        if df.empty or len(df) == 0:
            # 若驗證日無資料，往後找最近一個交易日
            df = client.stock_price(sid, val_date, (datetime.strptime(val_date, "%Y-%m-%d") + timedelta(days=5)).strftime("%Y-%m-%d"))

        if df.empty or len(df) == 0:
            click.echo(f"  [{sid}] 無法取得驗證日價格，跳過")
            continue

        val_close = float(df["Close"].iloc[-1])
        change_pct = (val_close - pred_close) / pred_close * 100

        # 判斷實際方向
        if change_pct > 2:
            actual = "up"
        elif change_pct < -2:
            actual = "down"
        else:
            actual = "flat"

        # 判斷是否準確
        is_correct = (expected == actual)
        if is_correct:
            correct += 1
        total += 1

        status = "✅ 命中" if is_correct else "❌ 未命中"
        click.echo(f"  {sid:6s} 預測:{expected:4s} 實際:{actual:4s} | "
                   f"{pred_close:>8.1f} → {val_close:>8.1f} ({change_pct:+.2f}%) {status}")

        # Fill the details list (previously a bug: results was never populated)
        results.append({
            "stock_id": sid,
            "expected_direction": expected,
            "actual_direction": actual,
            "pred_close": pred_close,
            "val_close": val_close,
            "change_pct": round(change_pct, 2),
            "signal": signal,
            "correct": is_correct,
        })

    accuracy = correct / total * 100 if total > 0 else 0
    click.echo(f"\n  準確率: {correct}/{total} = {accuracy:.1f}%")

    if accuracy >= 80:
        click.echo(f"\n  🎉 準確率達到 {accuracy:.1f}% (>=80%)，建議將此模型權重更新至現有策略！")
    else:
        click.echo(f"\n  ⚠️ 準確率 {accuracy:.1f}% 未達 80%，建議保留原始權重配置。")

    click.echo(f"{'='*60}")

    return {
        "prediction_date": pred_date,
        "validation_date": val_date,
        "accuracy_pct": round(accuracy, 2),
        "correct": correct,
        "total": total,
        "should_update": accuracy >= 80,
        "details": results,
    }


@click.command()
@click.option("--record", required=True, help="prediction_record JSON 路徑")
def main(record):
    validate_record(record)


if __name__ == "__main__":
    main()
