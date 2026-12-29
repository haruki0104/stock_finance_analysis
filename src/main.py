#!/usr/bin/env python3
"""台股多因子分析系統 - CLI 入口 (v1.1.0)

只負責 CLI 參數解析與轉發到各功能模組；業務邏輯已抽至：
- src/analysis/etf0050.py   (0050 分析/回測/預測)
- src/backtest/optimizer.py (Rank IC / 權重優化)
- src/backtest/*            (回測引擎/策略/報告)
- src/model/*               (多因子模型/訊號/短期模型)
"""
import sys
import click
import pandas as pd
from loguru import logger
from datetime import datetime, timedelta, date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import (
    BACKTEST_START, BACKTEST_END,
    SCORE_WEIGHTS, TOP_N_STOCKS, REPORT_DIR,
    MODEL_PATH, MODEL_LOOKBACK_DAYS, TOP_N_WEEKLY,
    ETF0050_COMPONENTS,
)
from src.config import _ensure_dirs
from src.data.free_data_client import FreeDataClient
from src.data.market_clients import TaiwanMarketClient, USMarketClient, JapanMarketClient
from src.data.finmind_client import FinMindClient
from src.data.cache_manager import init_db, clear_cache
from src.data.stock_universe import get_all_stocks
from src.model.multi_factor import MultiFactorModel
from src.model.signal import generate_signals
from src.analysis.portfolio_cli import PORTFOLIO_BROKERS, portfolio
from src.trading.cli import trade


__version__ = "1.1.0"

STOCK_NAME_MAP = {
    "2330": "台積電", "2317": "鴻海", "2454": "聯發科", "2412": "中華電",
    "2881": "富邦金", "2882": "國泰金", "2308": "台達電", "2382": "廣達",
    "1301": "台塑", "1303": "南亞",
}

# Lazy-instantiated market clients (avoid import-time network setup)
_MARKET_CLIENTS = None


def _market_clients():
    global _MARKET_CLIENTS
    if _MARKET_CLIENTS is None:
        _MARKET_CLIENTS = {
            "TW": TaiwanMarketClient(),
            "US": USMarketClient(),
            "JP": JapanMarketClient(),
        }
    return _MARKET_CLIENTS


@click.group(invoke_without_command=True)
@click.option("--market", default="TW", type=click.Choice(["TW", "US", "JP"]), help="選擇市場")
@click.pass_context
def cli(ctx, market):
    """台股多因子分析系統 - CLI (v1.1.0)"""
    ctx.obj = {"market": market}
    if ctx.invoked_subcommand not in {"trade", "portfolio", "metals"}:
        _ensure_dirs()
        init_db()
        ctx.obj["client"] = _market_clients()[market]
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
        ("T", "台股現股買賣與帳務", "trade_menu"),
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

        choice = click.prompt("\n請輸入選項編號", type=str, default="T").strip().upper()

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
                break
            elif cmd_name == "trade_menu":
                if ctx.obj["market"] != "TW":
                    raise click.ClickException("交易選單僅支援台股")
                from src.trading.menu import run_trade_menu

                run_trade_menu()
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
                if not click.confirm("是否要繼續使用選單?"):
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
    click.echo(f"Market: {ctx.obj['market']}")
    # TW: concrete API checks; other markets: generic message
    if ctx.obj["market"] == "TW":
        try:
            per_df = client.per_pbr_list()
            info_df = client.all_stock_info()
            click.echo(f"TWSE OpenAPI: {'OK' if not per_df.empty else 'FAIL'}")
            click.echo(f"twstock: {'OK' if not info_df.empty else 'FAIL'}")
            click.echo(f"總計可取得 {len(info_df)} 檔股票")
        except Exception as e:
            click.echo(f"API check failed: {e}")
    else:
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

    from src.analysis.performance import twse_benchmark
    try:
        benchmark = twse_benchmark(engine.start_date, engine.end_date)
    except (ValueError, OSError) as error:
        benchmark = None
        logger.warning(f"無法取得含息基準: {error}")
    generate_report(results, strategy_name=strategy.title(),
                    benchmark_levels=benchmark)

    click.echo(f"\n回測報告已儲存至 {REPORT_DIR}")


@cli.command()
@click.argument("stock_id", required=True)
@click.option("--years", default=2, help="分析年數")
@click.option("--json", "as_json", is_flag=True, help="輸出 JSON 格式")
@click.pass_context
def analyze(ctx, stock_id: str, years: int, as_json: bool):
    """分析單一個股"""
    from src.analysis.stock_report import analyze_stock, print_analysis_report
    if ctx.obj["market"] == "TW":
        from src.trading.instruments import InstrumentError, lookup_instrument

        try:
            lookup_instrument(stock_id.strip())
        except InstrumentError as error:
            raise click.ClickException(str(error)) from None
        stock_id = stock_id.strip()
    result = analyze_stock(stock_id, years=years)
    if as_json:
        import json
        click.echo(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print_analysis_report(result)


@cli.command()
@click.argument("symbol", required=True)
@click.option("--years", default=2, show_default=True, help="回看年數")
@click.pass_context
def levels(ctx, symbol, years):
    """評估個股或貴金屬的買進區間與賣出價位"""
    from src.analysis.metals import METALS, evaluate_metal, render_metal
    from src.analysis.price_levels import LevelError, evaluate_levels, format_levels

    code = symbol.strip()
    if code.upper() in METALS:
        for line in render_metal(evaluate_metal(code.upper())):
            click.echo(line)
        return

    client = ctx.obj["client"]
    end = datetime.now().strftime("%Y-%m-%d")
    start = (datetime.now() - timedelta(days=int(years * 365) + 10)).strftime("%Y-%m-%d")
    price = client.stock_price(code, start, end)
    try:
        result = evaluate_levels(price)
    except LevelError as error:
        raise click.ClickException(str(error)) from None
    click.echo(format_levels(result, label=f"{code} ({ctx.obj['market']})"))


@cli.command()
def metals():
    """黃金／白銀與台灣相關 ETF 的價位評估"""
    from src.analysis.metals import (
        CONSENSUS_AS_OF, MACRO_WATCH, evaluate_all, gold_silver_ratio, render_metal,
    )

    for result in evaluate_all():
        for line in render_metal(result):
            click.echo(line)
        click.echo()

    ratio = gold_silver_ratio()
    if ratio:
        click.echo(f"金銀比 {ratio['current']}（近一年均值 {ratio['mean_1y']}、"
                   f"區間 {ratio['min_1y']}–{ratio['max_1y']}）："
                   "數值偏高代表白銀相對黃金便宜")
        click.echo()

    click.echo(f"要盯的催化劑（情境參考 {CONSENSUS_AS_OF}）：")
    for item in MACRO_WATCH:
        click.echo(f"  - {item}")
    click.echo()
    click.echo("以上為依價格結構推導的情境規劃，不是預測，也不構成投資建議。")


@cli.command()
@click.option("--daemon", is_flag=True, help="持續執行排程")
@click.option("--watch", multiple=True, help="收盤後產出持倉報告，可重複指定股票代號")
@click.option("--portfolio-broker", type=click.Choice(PORTFOLIO_BROKERS),
              help="啟用指定帳戶的收盤後持倉報告")
@click.option("--portfolio-valuations", type=click.Path(exists=True, path_type=Path, dir_okay=False),
              help="每日帳戶淨值 CSV，提供對應收盤日的持倉占比")
def schedule(daemon, watch, portfolio_broker, portfolio_valuations):
    """執行每日資料更新排程"""
    from src.data.scheduler import run_scheduler, daily_update
    report = None
    if watch or portfolio_broker or portfolio_valuations:
        from functools import partial
        from src.analysis.portfolio_cli import daily_portfolio_report
        from src.data.scheduler import get_client

        report = partial(daily_portfolio_report, get_client(), portfolio_broker or "paper", watch,
                         valuations=portfolio_valuations)
    if daemon:
        run_scheduler(report)
    else:
        daily_update(report)
        click.echo("每日更新完成")


@cli.command()
@click.option("--bind", default="127.0.0.1", show_default=True, help="儀表板監聽位址")
def dashboard(bind):
    """啟動 Streamlit 儀表板"""
    import subprocess
    dashboard_path = Path(__file__).resolve().parent / "dashboard" / "app.py"
    click.echo("啟動 Streamlit 儀表板...")
    subprocess.run([sys.executable, "-m", "streamlit", "run", str(dashboard_path),
                    "--server.address", bind])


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

@cli.command()
@click.option("--days", default=28, help="回測天數")
@click.option("--cash", default=1_000_000, help="初始資金")
@click.option("--top-n", default=TOP_N_STOCKS, help="持有標的數")
@click.option("--max-stocks", default=30, help="回測股票數量上限")
@click.option("--workers", default=10, help="評分並行執行緒數")
def optimize(days, cash, top_n, max_stocks, workers):
    """執行回測、因子分析與權重優化（原始 vs 優化 vs Buy&Hold）"""
    from src.backtest.optimizer import run_optimize

    client = FreeDataClient()
    stocks = get_all_stocks(client)
    stock_ids = [s for s in stocks["stock_id"].astype(str).tolist()[:max_stocks]
                 if s.isdigit() and len(s) == 4]

    run_optimize(
        client=client,
        model_factory=lambda w: MultiFactorModel(client, weights=w),
        days=days, cash=cash, top_n=top_n, max_stocks=max_stocks,
        workers=workers, stock_ids=stock_ids,
    )


# ───────────────────────────────────────────────
# 0050 ETF 成份股分析 / 回測
# ───────────────────────────────────────────────

@cli.command("analyze-etf")
@click.option("--days", default=90, help="回看天數")
@click.option("--top-n", default=10, help="顯示前 N 名")
@click.option("--workers", default=10, help="評分並行執行緒數")
@click.option("--output", default="", help="輸出 CSV 路徑")
def analyze_etf(days, top_n, workers, output):
    """分析 0050 成份股並產出多因子報表"""
    from src.analysis.etf0050 import analyze_etf as _analyze
    client = FreeDataClient()
    model = MultiFactorModel(client, weights=SCORE_WEIGHTS.copy())
    _analyze(client, model, days=days, top_n=top_n, workers=workers, output=output)


@cli.command("backtest-etf")
@click.option("--days", default=90, help="回測天數")
@click.option("--cash", default=1_000_000, help="初始資金")
@click.option("--top-n", default=TOP_N_STOCKS, help="持有標的數")
@click.option("--workers", default=10, help="評分並行執行緒數")
def backtest_etf(days, cash, top_n, workers):
    """對 0050 成份股執行多因子回測 + Buy&Hold 基準，並產出預測紀錄 (供兩週後驗證)"""
    from src.analysis.etf0050 import backtest_etf as _backtest
    client = FreeDataClient()
    _backtest(
        client=client,
        model_factory=lambda w: MultiFactorModel(client, weights=w),
        days=days, cash=cash, top_n=top_n, workers=workers,
    )


cli.add_command(trade)
cli.add_command(portfolio)


if __name__ == "__main__":
    cli()
