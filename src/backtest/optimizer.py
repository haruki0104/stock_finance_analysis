"""回測優化模組：Rank IC 分析、權重優化、回測執行與報告產出。

從 src/main.py 抽出，保持 main.py 為純 CLI 入口。
"""
import json
from datetime import datetime, timedelta

import click
import numpy as np
import pandas as pd
from loguru import logger
from scipy.stats import spearmanr

from src.config import REPORT_DIR, SCORE_WEIGHTS, TOP_N_STOCKS


def run_backtest_engine(cash, valid_sids, price_data, client, model,
                        top_n, workers, strategy_type="multifactor",
                        report_prefix=None):
    """通用回測執行器，返回 generate_report 的 dict。

    report_prefix: 若給定，則 report 檔名與圖表標題改用此名稱
                   (例如 'ETF0050_Multifactor' → etf0050_multifactor_report.json/png)，
                   避免覆蓋其他命令產出的 multifactor_report.* / buyhold_report.*
    """
    from src.backtest.engine import BacktestEngine
    from src.backtest.strategies import (
        MultiFactorBacktestStrategy,
        BuyAndHoldStrategy,
    )
    from src.backtest.report import generate_report

    engine = BacktestEngine(cash=cash)
    for sid in valid_sids:
        engine.add_data(price_data[sid], sid)

    if strategy_type == "multifactor":
        engine.add_strategy(
            MultiFactorBacktestStrategy,
            top_n=top_n,
            client=client,
            model=model,
            stock_ids=valid_sids,
            max_workers=workers,
        )
    elif strategy_type == "buyhold":
        engine.add_strategy(BuyAndHoldStrategy)
    else:
        raise ValueError(f"Unknown strategy_type: {strategy_type}")

    results = engine.run()
    strategy_name = report_prefix if report_prefix else strategy_type.title()
    return generate_report(results, strategy_name=strategy_name)


def calculate_rank_ic(rebalance_log, price_data, days=5):
    """從 rebalance_log 計算各因子的 Rank IC。

    Rank IC = Spearman 秩相關 between 因子分數與未來 N 日報酬。
    """
    factor_names = ["fundamental", "institutional", "technical", "warrant", "sentiment", "total_score"]
    ic_records = {f: [] for f in factor_names}

    for entry in rebalance_log:
        date_str = entry["date"]
        scores = entry.get("scores", [])
        if not scores:
            continue

        future_returns = {}
        valid_count = 0
        for rec in scores:
            sid = str(rec.get("stock_id"))
            if sid not in price_data:
                continue
            df = price_data[sid]
            if "date" in df.columns:
                df = df.copy()
                df["date"] = pd.to_datetime(df["date"])
                df = df.set_index("date")
            else:
                df.index = pd.to_datetime(df.index)

            try:
                t0 = pd.to_datetime(date_str)
                mask = df.index >= t0
                if not mask.any():
                    continue
                idx0 = df.index[mask][0]
                t1 = t0 + timedelta(days=days)
                mask1 = df.index >= t1
                if not mask1.any():
                    continue
                idx1 = df.index[mask1][0]

                p0 = df.loc[idx0, "Close"]
                p1 = df.loc[idx1, "Close"]
                if isinstance(p0, pd.Series):
                    p0 = p0.iloc[0]
                if isinstance(p1, pd.Series):
                    p1 = p1.iloc[0]

                if p0 > 0:
                    future_returns[sid] = (p1 - p0) / p0
                    valid_count += 1
            except Exception:
                continue

        if valid_count < 5:
            continue

        for factor in factor_names:
            factor_scores = []
            returns = []
            for rec in scores:
                sid = str(rec.get("stock_id"))
                if sid in future_returns and factor in rec:
                    factor_scores.append(rec[factor])
                    returns.append(future_returns[sid])

            if len(factor_scores) >= 5:
                try:
                    corr, _ = spearmanr(factor_scores, returns)
                    if not np.isnan(corr):
                        ic_records[factor].append(corr)
                except Exception:
                    continue

    factor_ic = {}
    for factor, values in ic_records.items():
        if values:
            factor_ic[factor] = {
                "mean_ic": round(np.mean(values), 4),
                "std_ic": round(np.std(values), 4),
                "count": len(values),
            }
        else:
            factor_ic[factor] = {"mean_ic": 0.0, "std_ic": 0.0, "count": 0}
    return factor_ic


def optimize_weights_from_ic(factor_ic, base_weights):
    """根據 Rank IC 優化權重（正 IC → 增加權重；負/零 IC → 降低權重）。

    邏輯：
    - 使用 max(IC, 0) 作為有效預測能力，負 IC 視為無效
    - 若所有因子 IC ≤ 0，保持原始權重（短期數據不支持調整）
    - 混合原始權重與 IC 權重（各 50%）
    """
    core_factors = ["fundamental", "institutional", "technical", "warrant", "sentiment"]
    pos_ic = {}
    for f in core_factors:
        mean_ic = factor_ic.get(f, {}).get("mean_ic", 0.0)
        count = factor_ic.get(f, {}).get("count", 0)
        if mean_ic > 0 and count >= 2:
            pos_ic[f] = mean_ic
        else:
            pos_ic[f] = 0.0

    total_pos_ic = sum(pos_ic.values())
    if total_pos_ic == 0:
        return base_weights.copy()

    ic_weights = {f: pos_ic[f] / total_pos_ic for f in core_factors}

    alpha = 0.5
    optimized = {}
    for f in core_factors:
        optimized[f] = alpha * base_weights.get(f, 0.2) + (1 - alpha) * ic_weights[f]

    total = sum(optimized.values())
    optimized = {k: round(v / total, 4) for k, v in optimized.items()}
    return optimized


def print_optimization_report(r_default, r_opt, r_bh, factor_ic, opt_weights):
    click.echo(f"\n{'='*65}")
    click.echo("  回測優化報告")
    click.echo(f"{'='*65}")

    click.echo(f"\n  [因子 Rank IC 分析] (預測能力，絕對值越高越好)")
    name_map = {
        "fundamental": "基本面", "institutional": "籌碼面",
        "technical": "技術面", "warrant": "權證",
        "sentiment": "市場情緒", "total_score": "總分",
    }
    for f in ["fundamental", "institutional", "technical", "warrant", "sentiment", "total_score"]:
        info = factor_ic.get(f, {})
        click.echo(f"    {name_map.get(f, f):8s}:  Rank IC = {info.get('mean_ic', 0):+.4f}  (N={info.get('count', 0)})")

    click.echo(f"\n  [權重調整]")
    for f in ["fundamental", "institutional", "technical", "warrant", "sentiment"]:
        old_v = SCORE_WEIGHTS.get(f, 0) * 100
        new_v = opt_weights.get(f, 0) * 100
        delta = new_v - old_v
        click.echo(f"    {name_map.get(f, f):8s}:  {old_v:5.1f}% → {new_v:5.1f}%  ({delta:+.1f}%)")

    def _fmt(r):
        return (f"{r.get('total_return_pct', 0):+.2f}% | "
                f"Sharpe {r.get('sharpe_ratio', 0):.4f} | "
                f"MaxDD {r.get('max_drawdown_pct', 0):.2f}%")

    click.echo(f"\n  [回測對比]")
    click.echo(f"    原始多因子 : {_fmt(r_default)}")
    click.echo(f"    優化多因子 : {_fmt(r_opt)}")
    click.echo(f"    買入持有   : {_fmt(r_bh)}")

    report_path = REPORT_DIR / "optimization_report.json"
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump({
            "factor_ic": factor_ic,
            "weights_original": SCORE_WEIGHTS,
            "weights_optimized": opt_weights,
            "backtest_original": {k: v for k, v in r_default.items() if k != "rebalance_log"},
            "backtest_optimized": {k: v for k, v in r_opt.items() if k != "rebalance_log"},
            "backtest_buyhold": {k: v for k, v in r_bh.items() if k != "rebalance_log"},
        }, f, ensure_ascii=False, indent=2)
    click.echo(f"\n  優化報告已儲存至 {report_path}")
    click.echo(f"{'='*65}")


def run_optimize(client, model_factory, days, cash, top_n, max_stocks, workers,
                 stock_ids):
    """執行回測、因子分析與權重優化（原始 vs 優化 vs Buy&Hold）。

    model_factory: callable(weights_dict) -> MultiFactorModel
    """
    from src.data.stock_universe import get_all_stocks

    end = datetime.now().strftime("%Y-%m-%d")
    start_dt = datetime.strptime(end, "%Y-%m-%d") - timedelta(days=days)
    start = start_dt.strftime("%Y-%m-%d")

    click.echo(f"回測期間: {start} ~ {end} ({days} 天)")
    click.echo(f"股票清單: {len(stock_ids)} 檔")

    price_data = {}
    valid_sids = []
    for sid in stock_ids:
        df = client.stock_price(sid, start, end)
        if not df.empty and len(df) >= 20:
            price_data[sid] = df
            valid_sids.append(sid)

    click.echo(f"有效價格資料: {len(valid_sids)} 檔")

    click.echo("\n[1/4] 執行原始權重多因子回測...")
    model_default = model_factory(SCORE_WEIGHTS.copy())
    r_default = run_backtest_engine(
        cash, valid_sids, price_data, client, model_default,
        top_n, workers, strategy_type="multifactor",
    )

    click.echo("[2/4] 計算因子 Rank IC...")
    rebalance_log = r_default.get("rebalance_log", [])
    factor_ic = calculate_rank_ic(rebalance_log, price_data, days=5)

    click.echo("[3/4] 優化權重並執行回測...")
    opt_weights = optimize_weights_from_ic(factor_ic, SCORE_WEIGHTS)
    model_opt = model_factory(opt_weights)
    r_opt = run_backtest_engine(
        cash, valid_sids, price_data, client, model_opt,
        top_n, workers, strategy_type="multifactor",
    )

    click.echo("[4/4] 執行 Buy&Hold 基準回測...")
    r_bh = run_backtest_engine(
        cash, valid_sids, price_data, None, None,
        top_n, workers, strategy_type="buyhold",
    )

    print_optimization_report(r_default, r_opt, r_bh, factor_ic, opt_weights)