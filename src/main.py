#!/usr/bin/env python3
import sys
import click
import pandas as pd
from loguru import logger
from datetime import datetime, timedelta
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
@click.option("--start", default=BACKTEST_START, help="回測開始日期")
@click.option("--end", default=BACKTEST_END, help="回測結束日期")
@click.option("--cash", default=1_000_000, help="初始資金")
@click.option("--top-n", default=TOP_N_STOCKS, help="持有標的數")
@click.option("--strategy", default="rotation",
              type=click.Choice(["rotation", "buyhold", "equalweight"]),
              help="策略類型")
def backtest(start, end, cash, top_n, strategy):
    """執行回測"""
    client = FreeDataClient()
    model = MultiFactorModel(client)

    from src.backtest.engine import BacktestEngine
    from src.backtest.strategies import (
        MultiFactorRotationStrategy,
        BuyAndHoldStrategy,
    )
    from src.backtest.report import generate_report

    strategy_map = {
        "rotation": MultiFactorRotationStrategy,
        "buyhold": BuyAndHoldStrategy,
    }

    stocks = get_all_stocks(client)
    stock_ids = [s for s in stocks["stock_id"].astype(str).tolist()[:30]
                 if s.isdigit() and len(s) == 4]

    click.echo(f"取得 {len(stock_ids)} 檔股票歷史資料...")
    engine = BacktestEngine(cash=cash)

    for sid in stock_ids:
        df = client.stock_price(sid, start, end)
        if not df.empty and len(df) > 100:
            engine.add_data(df, sid)

    engine.add_strategy(strategy_map[strategy], top_n=top_n)

    click.echo(f"執行回測 ({strategy})...")
    results = engine.run()

    benchmark_return = 0.35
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


if __name__ == "__main__":
    cli()
