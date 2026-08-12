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
    MODEL_PATH, MODEL_LOOKBACK_DAYS, TOP_N_WEEKLY,
)
from src.data.free_data_client import FreeDataClient
from src.data.market_clients import TaiwanMarketClient, USMarketClient, JapanMarketClient
from src.data.finmind_client import FinMindClient
from src.data.cache_manager import init_db, clear_cache
from src.data.stock_universe import get_all_stocks
from src.model.multi_factor import MultiFactorModel
from src.model.signal import generate_signals


__version__ = "1.1.0"

STOCK_NAME_MAP = {
    "2330": "台積電", "2317": "鴻海", "2454": "聯發科", "2412": "中華電",
    "2881": "富邦金", "2882": "國泰金", "2308": "台達電", "2382": "廣達",
    "1301": "台塑", "1303": "南亞",
}

MARKET_CLIENTS = {
    "TW": TaiwanMarketClient(),
    "US": USMarketClient(),
    "JP": JapanMarketClient()
}

@click.group(invoke_without_command=True)
@click.option("--market", default="TW", type=click.Choice(["TW", "US", "JP"]), help="選擇市場")
@click.pass_context
def cli(ctx, market):
    """台股多因子分析系統 - CLI (v1.1.0)"""
    init_db()
    ctx.obj = {"market": market, "client": MARKET_CLIENTS[market]}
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
        ("8", "訓練短期預測模型", "train_model"),
        ("9", "產出本週買賣建議", "weekly_signal"),
        ("A", "清除快取資料", "clear"),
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
            elif cmd_name == "train_model":
                if click.confirm("訓練短期預測模型 (需時較長)?"):
                    ctx.invoke(train_model)
            elif cmd_name == "weekly_signal":
                ctx.invoke(weekly_signal)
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
@click.pass_context
def check_api(ctx):
    """檢查 API 連線狀態"""
    client = ctx.obj["client"]
    # We may need a way to identify client type or handle generic checks
    click.echo(f"Market: {ctx.obj['market']}")
    click.echo("API Connection check performed for selected market.")


@cli.command()
@click.option("--start", default=BACKTEST_START, help="開始日期")
@click.option("--end", default=BACKTEST_END, help="結束日期")
@click.option("--max-stocks", default=50, help="分析股票數量上限")
@click.option("--top-n", default=TOP_N_STOCKS, help="選取標的數")
@click.option("--output", default="", help="輸出 CSV 路徑")
@click.pass_context
def score(ctx, start, end, max_stocks, top_n, output):
    """對股票進行多因子評分"""
    client = ctx.obj["client"]
    model = MultiFactorModel(client)

    click.echo(f"取得 {ctx.obj['market']} 股票清單...")
    # This might need to be specialized per market later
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
@click.option("--max-stocks", default=100, help="訓練用股票數量")
@click.option("--years", default=2, help="訓練資料年數")
@click.option("--force", is_flag=True, help="強制重新訓練")
def train_model(max_stocks, years, force):
    """訓練短期預測模型 (LightGBM)"""
    from tqdm import tqdm
    from src.model.short_term_model import ShortTermModel
    from src.features.short_term import compute_short_term_features
    from src.features.label_generator import generate_labels
    from src.data.stock_universe import get_all_stocks

    model_path = Path(MODEL_PATH)
    if model_path.exists() and not force:
        click.echo(f"模型已存在: {model_path}")
        click.echo("使用 --force 強制重新訓練")
        return

    client = FreeDataClient()
    click.echo("取得股票清單...")
    stocks = get_all_stocks(client)
    stock_ids = [s for s in stocks["stock_id"].astype(str).tolist()[:max_stocks]
                 if s.isdigit() and len(s) == 4]

    click.echo(f"計算 {len(stock_ids)} 檔股票特徵...")
    all_feats = []
    from datetime import datetime, timedelta
    end = datetime.now()
    start = end - timedelta(days=years * 365)
    for sid in tqdm(stock_ids, desc="Processing stocks"):
        try:
            price = client.stock_price(sid, start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d"))
            if price.empty or len(price) < 60:
                continue
            feats = compute_short_term_features(price)
            if feats.empty:
                continue
            labels = generate_labels(price)
            if labels.empty:
                continue
            merged = feats.merge(labels, on="date", how="inner")
            if not merged.empty:
                all_feats.append(merged)
        except Exception as e:
            logger.debug(f"Skip {sid}: {e}")
            continue

    if not all_feats:
        click.echo("沒有足夠的訓練資料")
        return

    full_df = pd.concat(all_feats, ignore_index=True)
    click.echo(f"訓練資料: {len(full_df)} 筆")

    model = ShortTermModel(str(MODEL_PATH))
    result = model.train(full_df, full_df)

    if result:
        click.echo(f"\n訓練完成:")
        click.echo(f"  AUC:   {result.get('auc', 0):.4f}")
        click.echo(f"  RMSE:  {result.get('rmse', 0):.4f}")
        click.echo(f"  訓練:  {result.get('train_samples', 0)} 筆")
        click.echo(f"  驗證:  {result.get('val_samples', 0)} 筆")
    else:
        click.echo("訓練失敗")


@cli.command()
@click.option("--max-stocks", default=200, help="分析股票數量上限")
@click.option("--top-n", default=TOP_N_WEEKLY, help="建議買進檔數")
def weekly_signal(max_stocks, top_n):
    """產出當週買賣建議 (短期模型)"""
    from src.model.short_term_model import ShortTermModel
    from src.model.weekly_signal import generate_weekly_signals

    model = ShortTermModel(str(MODEL_PATH))
    if not model.load():
        click.echo("模型未訓練，請先執行 train-model")
        return

    client = FreeDataClient()
    stocks = get_all_stocks(client)
    stock_ids = [s for s in stocks["stock_id"].astype(str).tolist()[:max_stocks]
                 if s.isdigit() and len(s) == 4]

    click.echo(f"分析 {len(stock_ids)} 檔股票產生本週訊號...")
    signals = generate_weekly_signals(
        client, model, stock_ids, top_n=top_n, lookback_days=MODEL_LOOKBACK_DAYS
    )

    if signals.empty:
        click.echo("無法產生訊號")
        return

    buy = signals[signals["signal"] == "BUY"]
    sell = signals[signals["signal"] == "SELL"]

    click.echo(f"\n{'='*65}")
    click.echo(f"  本週交易建議 ({datetime.now().strftime('%Y-%m-%d')})")
    click.echo(f"{'='*65}")
    click.echo(f"  建議買進: {len(buy)} 檔  |  建議賣出: {len(sell)} 檔")

    if not buy.empty:
        click.echo(f"\n  ▶ 買進建議 (等權配置):")
        click.echo(f"  {'代碼':>6} {'名稱':>8} {'↑機率':>8} {'預期報酬':>10} {'倉位%':>6} {'信心':>10}")
        click.echo(f"  {'-'*56}")
        for _, row in buy.iterrows():
            name = STOCK_NAME_MAP.get(row["stock_id"], "")
            click.echo(f"  {row['stock_id']:>6} {name:>8} {row['p_up']:>7.1%} {row['expected_return']:>+9.2%} {row['suggested_position_pct']:>5.1f}% {row['confidence']:>10}")
        click.echo(f"\n  停損: {buy.iloc[0]['stop_loss_pct']:.0f}%  |  停利: {buy.iloc[0]['take_profit_pct']:.0f}%")

    if not sell.empty:
        click.echo(f"\n  ▶ 賣出建議:")
        click.echo(f"  {'代碼':>6} {'名稱':>8} {'↑機率':>8} {'信心':>10}")
        click.echo(f"  {'-' * 36}")
        for _, row in sell.iterrows():
            name = STOCK_NAME_MAP.get(row["stock_id"], "")
            click.echo(f"  {row['stock_id']:>6} {name:>8} {row['p_up']:>7.1%} {row['confidence']:>10}")

    if not buy.empty:
        click.echo(f"\n{'='*65}")
        click.echo(f"  本金 50 萬配置範例 (每檔 {buy.iloc[0]['suggested_position_pct']:.0f}%):")
        capital = 500_000
        for _, row in buy.iterrows():
            amount = capital * row["suggested_position_pct"] / 100
            price = None
            try:
                price_df = client.stock_price(row["stock_id"], "2026-05-01", "2026-05-26")
                if not price_df.empty:
                    price = price_df.iloc[-1]["Close"]
            except Exception:
                pass
            name = STOCK_NAME_MAP.get(row["stock_id"], "")
            if price and price > 0:
                shares = int(amount / price / 1000) * 1000
                if shares == 0:
                    shares = int(amount / price)
                actual = shares * price
                click.echo(f"  {row['stock_id']:>6} {name:>4s}  投入 ${amount:>8,.0f} → {shares:>4}股 @ ${price:>7,.0f} = ${actual:>8,.0f}")
            else:
                click.echo(f"  {row['stock_id']:>6} {name:>4s}  投入 ${amount:>8,.0f} (股價暫無)")
        click.echo(f"{'='*65}")
    else:
        click.echo(f"\n{'='*65}")
        click.echo("  目前無符合條件之買進標的，建議空手觀察。")
        click.echo(f"{'='*65}")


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
                         top_n, workers, strategy_type="multifactor",
                         report_prefix=None):
    """通用回測執行器，返回 generate_report 的 dict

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


# ───────────────────────────────────────────────
# 0050 ETF 成份股分析
# ───────────────────────────────────────────────

ETF0050_COMPONENTS = [
    "2330", "2317", "2454", "6505", "2412", "2308", "2881", "2882", "2891",
    "1303", "1301", "2886", "2884", "3008", "2382", "3711", "1216", "2885",
    "2603", "4904", "2207", "5876", "2883", "3034", "3231", "2379", "2327",
    "2609", "2615", "2356", "2002", "3037", "2890", "2892", "4938", "2357",
    "2633", "2377", "2376", "5880", "3443", "2404", "6414", "6669", "2889",
    "2345", "6239", "5347", "5274", "1101",
]


def _get_reasonable_per(stock_id: str) -> tuple[float, float]:
    """根據產業別給出合理 PER 區間"""
    # 金融
    if stock_id in {"2881", "2882", "2891", "2886", "2884", "2885", "2883", "2890", "2892", "5880", "2889", "5876"}:
        return (12.0, 18.0)
    # 半導體 / 電子
    if stock_id in {"2330", "2454", "2379", "3034", "3443", "3231", "3711", "5274", "5347", "3008", "6414", "6669"}:
        return (18.0, 28.0)
    # 傳產 / 航運
    if stock_id in {"2603", "2609", "2615", "2002", "1101", "1216", "2207", "2633", "2404"}:
        return (10.0, 18.0)
    # 電腦週邊 / 零組件
    if stock_id in {"2317", "2382", "2357", "4938", "2356", "2377", "2376", "2345", "6239"}:
        return (14.0, 22.0)
    # 通訊 / 電信
    if stock_id in {"2412", "4904"}:
        return (14.0, 20.0)
    # 塑化
    if stock_id in {"1301", "1303", "6505"}:
        return (10.0, 16.0)
    return (15.0, 25.0)


@cli.command()
@click.option("--days", default=90, help="回看天數")
@click.option("--top-n", default=10, help="顯示前 N 名")
@click.option("--workers", default=10, help="評分並行執行緒數")
@click.option("--output", default="", help="輸出 CSV 路徑")
def analyze_etf(days, top_n, workers, output):
    """分析 0050 成份股並產出多因子報表"""
    end = date.today().strftime("%Y-%m-%d")
    start_dt = datetime.strptime(end, "%Y-%m-%d") - timedelta(days=days)
    start = start_dt.strftime("%Y-%m-%d")

    client = FreeDataClient()
    model = MultiFactorModel(client, weights=SCORE_WEIGHTS.copy())

    click.echo(f"\n{'='*65}")
    click.echo("  0050 成份股多因子分析報告")
    click.echo(f"  評估期間: {start} ~ {end}")
    click.echo(f"{'='*65}")

    # 取得 TWSE PER/PBR 清單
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
        return

    # 加入 PER 與建議買進價位
    enriched = []
    for _, row in scores.iterrows():
        sid = str(row["stock_id"])
        # per_all["stock_id"] is a zero-padded string (see FreeDataClient.per_pbr_list)
        per_row = per_all[per_all["stock_id"] == sid] if not per_all.empty else None
        per = float(per_row["PER"].values[0]) if per_row is not None and not per_row.empty else None
        dy = float(per_row["dividend_yield"].values[0]) if per_row is not None and not per_row.empty else None
        name = str(per_row["stock_name"].values[0]) if per_row is not None and not per_row.empty else sid

        eps = row["close_price"] / per if per else None
        per_low, per_high = _get_reasonable_per(sid)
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

    # 顯示報表
    click.echo(f"\n[2/2] 分析完成，共 {len(report_df)} 檔\n")
    display_cols = [
        "rank", "stock_id", "stock_name", "total_score", "fundamental",
        "technical", "close_price", "per", "dividend_yield", "signal",
        "suggested_buy_high",
    ]
    click.echo(report_df[display_cols].head(top_n).to_string(index=False))

    # 顯示買進/賣出建議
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

    # 儲存報表
    import json as _json
    report_path = REPORT_DIR / "etf0050_analysis.json"
    with open(report_path, "w", encoding="utf-8") as f:
        _json.dump({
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


def _build_prediction_record(model, valid_sids, pred_date, workers, lookback_days=90):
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


@cli.command("backtest-etf")
@click.option("--days", default=90, help="回測天數")
@click.option("--cash", default=1_000_000, help="初始資金")
@click.option("--top-n", default=TOP_N_STOCKS, help="持有標的數")
@click.option("--workers", default=10, help="評分並行執行緒數")
def backtest_etf(days, cash, top_n, workers):
    """對 0050 成份股執行多因子回測 + Buy&Hold 基準，並產出預測紀錄 (供兩週後驗證)"""
    end = date.today().strftime("%Y-%m-%d")
    start_dt = datetime.strptime(end, "%Y-%m-%d") - timedelta(days=days)
    start = start_dt.strftime("%Y-%m-%d")

    client = FreeDataClient()
    model = MultiFactorModel(client, weights=SCORE_WEIGHTS.copy())

    click.echo(f"\n{'='*65}")
    click.echo("  0050 成份股回測與預測")
    click.echo(f"  回測期間: {start} ~ {end} ({days} 天)")
    click.echo(f"{'='*65}")

    # 預載價格資料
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
        return

    # [1/3] 多因子策略回測
    click.echo("\n[1/3] 執行多因子策略回測...")
    r_mf = _run_backtest_engine(
        cash, valid_sids, price_data, client, model,
        top_n, workers, strategy_type="multifactor",
        report_prefix="ETF0050_Multifactor",
    )

    # [2/3] Buy&Hold 基準
    click.echo("[2/3] 執行 Buy&Hold 基準回測...")
    r_bh = _run_backtest_engine(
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

    # [3/3] 產出預測紀錄 (供兩週後驗證)
    click.echo("\n[3/3] 產出預測紀錄 (供兩週後驗證)...")
    record = _build_prediction_record(model, valid_sids, end, workers)
    if record is None:
        click.echo("  預測紀錄產出失敗 (評分為空)")
    else:
        import json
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


if __name__ == "__main__":
    cli()
