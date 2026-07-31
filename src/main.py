#!/usr/bin/env python3
import sys
import click
import pandas as pd
import numpy as np
from loguru import logger
from datetime import datetime, timedelta, date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import (
    BACKTEST_START, BACKTEST_END,
    SCORE_WEIGHTS, TOP_N_STOCKS, REPORT_DIR,
)
from src.data.free_data_client import FreeDataClient
from src.data.finmind_client import FinMindClient
from src.data.cache_manager import init_db, clear_cache
from src.data.stock_universe import get_all_stocks
from src.model.multi_factor import MultiFactorModel
from src.model.signal import generate_signals


__version__ = "1.1.0"

@click.group(invoke_without_command=True)
@click.pass_context
def cli(ctx):
    """台股多因子分析系統 - CLI (v1.1.0)"""
    init_db()
    if ctx.invoked_subcommand is None:
        ctx.invoke(menu)


@cli.command()
def version():
    """顯示版本號"""
    click.echo(f"Taiwan Stock Multi-Factor Analysis System v{__version__}")


@cli.command()
@click.pass_context
def menu(ctx):
    """互動式選單介面"""
    click.echo("\n" + "="*50)
    click.echo("  台股多因子分析系統 - 互動式選單")
    click.echo("="*50)

    options = [
        ("1", "檢查 API 連線狀態", "check_api"),
        ("2", "分析單一個股 (Report)", "analyze"),
        ("3", "多因子評分 (批次篩選)", "score"),
        ("4", "執行策略回測", "backtest"),
        ("5", "啟動 Streamlit 視覺化儀表板", "dashboard"),
        ("6", "執行每日資料更新", "schedule"),
        ("7", "顯示評分權重配置", "weights"),
        ("8", "清除快取資料", "clear"),
        ("0", "離開系統", "exit")
    ]

    while True:
        click.echo("\n可用操作:")
        for key, desc, _ in options:
            click.echo(f"  [{key}] {desc}")

        choice = click.prompt("\n請輸入選項編號", type=str, default="1")

        if choice == "0":
            click.echo("正在離開系統...")
            break

        selected = next((opt for opt in options if opt[0] == choice), None)
        if not selected:
            click.echo("無效的選項，請重新輸入。")
            continue

        cmd_name = selected[2]

        try:
            if cmd_name == "analyze":
                stock_id = click.prompt("請輸入股票代碼 (例如: 2330)", type=str)
                ctx.invoke(analyze, stock_id=stock_id)
            elif cmd_name == "score":
                max_stocks = click.prompt("要分析的股票數量上限", type=int, default=50)
                ctx.invoke(score, max_stocks=max_stocks)
            elif cmd_name == "backtest":
                strategy = click.prompt("選擇回測策略 (rotation/buyhold)",
                                        type=click.Choice(["rotation", "buyhold"]),
                                        default="rotation")
                ctx.invoke(backtest, strategy=strategy)
            elif cmd_name == "check_api":
                ctx.invoke(check_api)
            elif cmd_name == "dashboard":
                ctx.invoke(dashboard)
                break  # Dashboard typically takes over the process
            elif cmd_name == "schedule":
                ctx.invoke(schedule)
            elif cmd_name == "weights":
                ctx.invoke(weights)
            elif cmd_name == "clear":
                if click.confirm("確定要清除所有快取資料嗎?"):
                    ctx.invoke(clear)
            
            click.echo("\n" + "-"*50)
            if choice not in ["5", "0"]:
                if not click.confirm("是否繼續使用選單?"):
                    break
        except Exception as e:
            logger.error(f"執行時發生錯誤: {e}")
            if not click.confirm("是否要重試?"):
                break


@cli.command()
def check_api():
    """檢查 API 連線狀態"""
    fm = FinMindClient()
    stocks = fm.all_stock_info()
    free = FreeDataClient()
    per_df = free.per_pbr_list()
    info_df = free.all_stock_info()
    click.echo(f"FinMind: {'OK' if not stocks.empty else 'FAIL'}")
    click.echo(f"TWSE OpenAPI: {'OK' if not per_df.empty else 'FAIL'}")
    click.echo(f"twstock: {'OK' if not info_df.empty else 'FAIL'}")
    click.echo(f"總計可取得 {len(info_df)} 檔股票")


@cli.command()
@click.option("--start", default=BACKTEST_START, help="開始日期")
@click.option("--end", default=BACKTEST_END, help="結束日期")
@click.option("--max-stocks", default=50, help="分析股票數量上限")
@click.option("--top-n", default=TOP_N_STOCKS, help="選取標的數")
@click.option("--output", default="", help="輸出 CSV 路徑")
@click.option("--source", default="free", type=click.Choice(["free", "finmind"]),
              help="資料來源")
def score(start, end, max_stocks, top_n, output, source):
    """對股票進行多因子評分"""
    client = FreeDataClient() if source == "free" else FinMindClient()
    model = MultiFactorModel(client)

    click.echo(f"取得股票清單...")
    stocks = get_all_stocks(client)
    stock_ids = stocks["stock_id"].astype(str).tolist()[:max_stocks]

    click.echo(f"正在評分 {len(stock_ids)} 檔個股 (從 {start} 到 {end})...")
    scores = model.score_universe(stock_ids, start, end, max_workers=10)

    if scores.empty:
        click.echo("無法取得評分結果")
        return

    signals = generate_signals(scores)
    signals["signal"] = signals.apply(
        lambda r: "BUY" if r["rank"] <= top_n else ("SELL" if r["rank"] > len(scores) - 5 else "HOLD"),
        axis=1
    )

    click.echo(f"\n{'='*60}")
    click.echo(f"  評分完成! 共 {len(signals)} 檔個股")
    click.echo(f"  平均分數: {signals['total_score'].mean():.4f}")
    click.echo(f"  最高分數: {signals['total_score'].max():.4f} ({signals.iloc[0]['stock_id']})")
    click.echo(f"  買進訊號: {len(signals[signals['signal']=='BUY'])} 檔")
    click.echo(f"{'='*60}")

    display_cols = ["rank", "stock_id", "total_score", "fundamental",
                    "institutional", "technical", "warrant", "sentiment",
                    "close_price", "signal"]
    click.echo(signals[display_cols].head(20).to_string(index=False))

    if output:
        signals.to_csv(output, index=False, encoding="utf-8-sig")
        click.echo(f"結果已儲存至 {output}")


@cli.command()
@click.option("--start", default=None, help="回測開始日期 (YYYY-MM-DD)")
@click.option("--end", default=None, help="回測結束日期 (YYYY-MM-DD)")
@click.option("--days", default=28, help="回測天數 (若未指定 start/end)")
@click.option("--cash", default=1_000_000, help="初始資金")
@click.option("--top-n", default=TOP_N_STOCKS, help="持有標的數")
@click.option("--strategy", default="multifactor",
              type=click.Choice(["multifactor", "rotation", "buyhold"]),
              help="策略類型")
@click.option("--max-stocks", default=30, help="回測股票數量上限")
@click.option("--workers", default=10, help="評分並行執行緒數")
def backtest(start, end, days, cash, top_n, strategy, max_stocks, workers):
    """執行回測"""
    # 動態計算日期
    if end is None:
        end = date.today().strftime("%Y-%m-%d")
    if start is None:
        start_dt = datetime.strptime(end, "%Y-%m-%d") - timedelta(days=days)
        start = start_dt.strftime("%Y-%m-%d")

    client = FreeDataClient()
    model = MultiFactorModel(client)

    from src.backtest.engine import BacktestEngine
    from src.backtest.strategies import (
        MultiFactorRotationStrategy,
        BuyAndHoldStrategy,
        MultiFactorBacktestStrategy,
    )
    from src.backtest.report import generate_report

    strategy_map = {
        "multifactor": MultiFactorBacktestStrategy,
        "rotation": MultiFactorRotationStrategy,
        "buyhold": BuyAndHoldStrategy,
    }

    stocks = get_all_stocks(client)
    stock_ids = [s for s in stocks["stock_id"].astype(str).tolist()[:max_stocks]
                 if s.isdigit() and len(s) == 4]

    click.echo(f"回測期間: {start} ~ {end} ({days} 天)")
    click.echo(f"取得 {len(stock_ids)} 檔股票歷史資料...")
    engine = BacktestEngine(cash=cash)

    valid_sids = []
    for sid in stock_ids:
        df = client.stock_price(sid, start, end)
        if not df.empty and len(df) >= 20:
            engine.add_data(df, sid)
            valid_sids.append(sid)

    click.echo(f"有效資料: {len(valid_sids)} 檔")

    StrategyClass = strategy_map[strategy]
    if strategy == "multifactor":
        engine.add_strategy(
            StrategyClass,
            top_n=top_n,
            client=client,
            model=model,
            stock_ids=valid_sids,
            max_workers=workers,
        )
    else:
        engine.add_strategy(StrategyClass, top_n=top_n)

    click.echo(f"執行回測 ({strategy})...")
    results = engine.run()

    # 用 Buy&Hold 同一期間報酬作為基準
    benchmark_return = 0.0
    report = generate_report(results, strategy_name=strategy.title(),
                              benchmark_return=benchmark_return)

    click.echo(f"\n回測報告已儲存至 {REPORT_DIR}")


@cli.command()
@click.argument("stock_id", required=True)
@click.option("--years", default=2, help="分析年數")
@click.option("--json", "as_json", is_flag=True, help="輸出 JSON 格式")
def analyze(stock_id: str, years: int, as_json: bool):
    """分析單一個股"""
    from src.analysis.stock_report import analyze_stock, print_analysis_report
    result = analyze_stock(stock_id, years=years)
    if as_json:
        import json
        click.echo(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print_analysis_report(result)


@cli.command()
@click.option("--daemon", is_flag=True, help="持續執行排程")
def schedule(daemon):
    """執行每日資料更新排程"""
    from src.data.scheduler import run_scheduler, daily_update
    if daemon:
        run_scheduler()
    else:
        daily_update()
        click.echo("每日更新完成")


@cli.command()
def dashboard():
    """啟動 Streamlit 儀表板"""
    import subprocess
    import sys
    dashboard_path = Path(__file__).resolve().parent / "dashboard" / "app.py"
    click.echo("啟動 Streamlit 儀表板...")
    subprocess.run([sys.executable, "-m", "streamlit", "run", str(dashboard_path)])


@cli.command()
@click.option("--dataset", default=None, help="清除特定資料集快取")
def clear(dataset):
    """清除資料快取"""
    clear_cache(dataset)
    click.echo("快取已清除")


@cli.command()
def weights():
    """顯示目前評分權重"""
    click.echo(f"\n目前評分權重配置:")
    click.echo(f"{'='*40}")
    for k, v in SCORE_WEIGHTS.items():
        name_map = {
            "fundamental": "基本面", "institutional": "籌碼面",
            "technical": "技術面", "warrant": "權證",
            "sentiment": "市場情緒"
        }
        click.echo(f"  {name_map.get(k, k):10s}: {v*100:.0f}%")
    click.echo(f"{'='*40}")


# ───────────────────────────────────────────────
# 回測分析與權重優化
# ───────────────────────────────────────────────

def _run_backtest_engine(cash, valid_sids, price_data, client, model,
                         top_n, workers, strategy_type="multifactor"):
    """通用回測執行器，返回 generate_report 的 dict"""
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
    return generate_report(results, strategy_name=strategy_type.title())


def _calculate_rank_ic(rebalance_log, price_data, days=5):
    """從 rebalance_log 計算各因子的 Rank IC"""
    from scipy.stats import spearmanr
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
                # 找到 t0 或之後的第一個交易日
                mask = df.index >= t0
                if not mask.any():
                    continue
                idx0 = df.index[mask][0]
                # 找 t0 + days 之後的第一個交易日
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


def _optimize_weights_from_ic(factor_ic, base_weights):
    """根據 Rank IC 優化權重（正 IC → 增加權重；負/零 IC → 降低權重）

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
        # 只有正 IC 且樣本數 >= 2 才視為有效
        if mean_ic > 0 and count >= 2:
            pos_ic[f] = mean_ic
        else:
            pos_ic[f] = 0.0

    total_pos_ic = sum(pos_ic.values())

    if total_pos_ic == 0:
        # 無有效正向因子，返回原始權重
        return base_weights.copy()

    ic_weights = {f: pos_ic[f] / total_pos_ic for f in core_factors}

    # 混合原始權重與 IC 權重（各 50%）
    alpha = 0.5
    optimized = {}
    for f in core_factors:
        optimized[f] = alpha * base_weights.get(f, 0.2) + (1 - alpha) * ic_weights[f]

    # 歸一化
    total = sum(optimized.values())
    optimized = {k: round(v / total, 4) for k, v in optimized.items()}
    return optimized


def _print_optimization_report(r_default, r_opt, r_bh, factor_ic, opt_weights):
    click.echo(f"\n{'='*65}")
    click.echo("  回測優化報告")
    click.echo(f"{'='*65}")

    click.echo(f"\n  [因子 Rank IC 分析] (預測能力，絕對值越高越好)")
    name_map = {
        "fundamental": "基本面", "institutional": "籌碼面",
        "technical": "技術面", "warrant": "權證",
        "sentiment": "市場情緒", "total_score": "總分"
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
        return f"{r.get('total_return_pct', 0):+.2f}% | Sharpe {r.get('sharpe_ratio', 0):.4f} | MaxDD {r.get('max_drawdown_pct', 0):.2f}%"

    click.echo(f"\n  [回測對比]")
    click.echo(f"    原始多因子 : {_fmt(r_default)}")
    click.echo(f"    優化多因子 : {_fmt(r_opt)}")
    click.echo(f"    買入持有   : {_fmt(r_bh)}")

    # 儲存優化報告
    import json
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


@cli.command()
@click.option("--days", default=28, help="回測天數")
@click.option("--cash", default=1_000_000, help="初始資金")
@click.option("--top-n", default=TOP_N_STOCKS, help="持有標的數")
@click.option("--max-stocks", default=30, help="回測股票數量上限")
@click.option("--workers", default=10, help="評分並行執行緒數")
def optimize(days, cash, top_n, max_stocks, workers):
    """執行回測、因子分析與權重優化（原始 vs 優化 vs Buy&Hold）"""
    end = date.today().strftime("%Y-%m-%d")
    start_dt = datetime.strptime(end, "%Y-%m-%d") - timedelta(days=days)
    start = start_dt.strftime("%Y-%m-%d")

    client = FreeDataClient()

    stocks = get_all_stocks(client)
    stock_ids = [s for s in stocks["stock_id"].astype(str).tolist()[:max_stocks]
                 if s.isdigit() and len(s) == 4]

    click.echo(f"回測期間: {start} ~ {end} ({days} 天)")
    click.echo(f"股票清單: {len(stock_ids)} 檔")

    # 預先載入價格資料
    price_data = {}
    valid_sids = []
    for sid in stock_ids:
        df = client.stock_price(sid, start, end)
        if not df.empty and len(df) >= 20:
            price_data[sid] = df
            valid_sids.append(sid)

    click.echo(f"有效價格資料: {len(valid_sids)} 檔")

    # 1) 原始權重回測
    click.echo("\n[1/4] 執行原始權重多因子回測...")
    model_default = MultiFactorModel(client, weights=SCORE_WEIGHTS.copy())
    r_default = _run_backtest_engine(
        cash, valid_sids, price_data, client, model_default,
        top_n, workers, strategy_type="multifactor"
    )

    # 2) 計算 Rank IC
    click.echo("[2/4] 計算因子 Rank IC...")
    rebalance_log = r_default.get("rebalance_log", [])
    factor_ic = _calculate_rank_ic(rebalance_log, price_data, days=5)

    # 3) 優化權重並回測
    click.echo("[3/4] 優化權重並執行回測...")
    opt_weights = _optimize_weights_from_ic(factor_ic, SCORE_WEIGHTS)
    model_opt = MultiFactorModel(client, weights=opt_weights)
    r_opt = _run_backtest_engine(
        cash, valid_sids, price_data, client, model_opt,
        top_n, workers, strategy_type="multifactor"
    )

    # 4) Buy&Hold 基準
    click.echo("[4/4] 執行 Buy&Hold 基準回測...")
    r_bh = _run_backtest_engine(
        cash, valid_sids, price_data, None, None,
        top_n, workers, strategy_type="buyhold"
    )

    # 輸出對比報告
    _print_optimization_report(r_default, r_opt, r_bh, factor_ic, opt_weights)


if __name__ == "__main__":
    cli()
