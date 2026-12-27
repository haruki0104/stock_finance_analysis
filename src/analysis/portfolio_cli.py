from datetime import datetime
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

import click
import pandas as pd

from src.analysis.performance import summarize, twse_benchmark
from src.analysis.portfolio import portfolio_signals
from src.backtest.point_in_time import read_inputs, replay
from src.config import REPORT_DIR, TOP_N_STOCKS
from src.trading.cli import emit
from src.trading.core import TAIPEI, money
from src.trading.instruments import lookup_instrument
from src.trading.session import open_trading


PORTFOLIO_BROKERS = ("paper", "kgi-sim", "kgi-live", "live")


def _read_benchmark(path):
    frame = pd.read_csv(path)
    frame["date"] = pd.to_datetime(frame["date"], format="%Y-%m-%d")
    return frame.set_index("date")["close"].sort_index()


def _write_report(report, output):
    if output is None:
        emit(report)
        return
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", dir=output.parent, encoding="utf-8", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(report, stream, ensure_ascii=False, indent=2, default=str, allow_nan=False)
        temporary.replace(output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    click.echo(f"報告已儲存至 {output}")


def _read_valuations(path):
    frame = pd.read_csv(path)
    frame["date"] = pd.to_datetime(frame["date"], format="%Y-%m-%d").dt.date
    return frame.set_index("date", verify_integrity=True).sort_index()


def read_signals(client, broker, symbols, drafts=False, valuations=None):
    watchlist = [lookup_instrument(symbol.strip()).symbol for symbol in symbols]
    with open_trading(broker) as service:
        account = service.broker.snapshot()
    equity_history = None
    if valuations is not None:
        equity_history = {day: money(value) for day, value in _read_valuations(valuations)["equity"].items()}
        if any(value <= 0 for value in equity_history.values()):
            raise ValueError("帳戶淨值須為正數")
    return portfolio_signals(client, account, watchlist, drafts, equity_history=equity_history)


def daily_portfolio_report(client, broker, symbols, valuations=None):
    now = datetime.now(TAIPEI)
    report = read_signals(client, broker, symbols, valuations=valuations)
    _write_report(report, REPORT_DIR / f"portfolio_{broker}_{now.date()}.json")


@click.group()
@click.pass_context
def portfolio(ctx):
    """追蹤持倉、樣本外回測及投資組合績效。"""
    if ctx.find_root().obj["market"] != "TW":
        raise click.ClickException("持倉分析僅支援台股")


@portfolio.command()
@click.argument("symbols", nargs=-1)
@click.option("--broker", type=click.Choice(PORTFOLIO_BROKERS), default="paper")
@click.option("--drafts", is_flag=True, help="產生委託草稿")
@click.option("--valuations", type=click.Path(exists=True, path_type=Path, dir_okay=False),
              help="每日帳戶淨值 CSV，提供對應收盤日的持倉占比")
@click.option("--output", type=click.Path(path_type=Path, dir_okay=False))
@click.pass_context
def signals(ctx, symbols, broker, drafts, valuations, output):
    """分析持股與觀察清單，使用最近可驗證的收盤日。"""
    from src.config import _ensure_dirs
    from src.data.cache_manager import init_db
    from src.data.free_data_client import FreeDataClient

    try:
        _ensure_dirs()
        init_db()
        result = read_signals(FreeDataClient(), broker, symbols, drafts, valuations)
        _write_report(result, output)
    except (KeyError, ValueError, OSError) as error:
        raise click.ClickException(str(error)) from None


@portfolio.command()
@click.argument("valuations", type=click.Path(exists=True, path_type=Path, dir_okay=False))
@click.option("--benchmark", type=click.Path(exists=True, path_type=Path, dir_okay=False),
              help="含息基準 CSV，預設證交所發行量加權股價報酬指數")
@click.option("--output", type=click.Path(path_type=Path, dir_okay=False))
def performance(valuations, benchmark, output):
    """讀取每日帳戶淨值、外部現金流及選填交易成本並產出月報。"""
    try:
        frame = _read_valuations(valuations)
        frame.index = pd.DatetimeIndex(frame.index)
        if frame.empty:
            raise ValueError("淨值檔沒有資料")
        levels = _read_benchmark(benchmark) if benchmark else twse_benchmark(frame.index[0], frame.index[-1])
        turnover = frame["traded_notional"] / frame["equity"] if "traded_notional" in frame else None
        report = summarize(frame["equity"], levels, frame.get("external_flow"), turnover=turnover)
        if "trading_cost" in frame:
            monthly_costs = frame["trading_cost"].groupby(frame.index.to_period("M")).sum()
            for row in report["monthly"]:
                row["trading_cost_ntd"] = float(monthly_costs.loc[pd.Period(row["period"], freq="M")])
        _write_report(report, output)
    except (KeyError, ValueError, OSError) as error:
        raise click.ClickException(f"無法產出績效報告（{error}）") from None


@portfolio.command("backtest")
@click.argument("inputs", type=click.Path(exists=True, path_type=Path, file_okay=False))
@click.option("--start", required=True, type=click.DateTime(formats=["%Y-%m-%d"]))
@click.option("--end", required=True, type=click.DateTime(formats=["%Y-%m-%d"]))
@click.option("--out-of-sample", required=True, type=click.DateTime(formats=["%Y-%m-%d"]))
@click.option("--cash", default=1_000_000.0, type=click.FloatRange(min=1))
@click.option("--top-n", default=TOP_N_STOCKS, type=click.IntRange(min=1))
@click.option("--max-drawdown", required=True, type=click.FloatRange(min=0, max=100, min_open=True))
@click.option("--universe", "universe_type", type=click.Choice(["tw", "0050"]), default="tw")
@click.option("--benchmark", type=click.Path(exists=True, path_type=Path, dir_okay=False),
              help="含息基準 CSV，0050 股票池需提供 0050 含息買入持有序列")
@click.option("--output", type=click.Path(path_type=Path, dir_okay=False))
def historical(inputs, start, end, out_of_sample, cash, top_n, max_drawdown, universe_type, benchmark, output):
    """用歷史股票池與公布時點快照重播每週多因子策略。"""
    if universe_type == "0050" and benchmark is None:
        raise click.ClickException("0050 回測需提供 0050 含息基準 CSV")
    try:
        history = read_inputs(inputs)
        levels = _read_benchmark(benchmark) if benchmark else twse_benchmark(start, end)
        result = replay(history, levels, pd.Timestamp(start), pd.Timestamp(end),
                        pd.Timestamp(out_of_sample), cash, top_n, max_drawdown)
        result["universe"] = universe_type
        result["benchmark"] = "CSV total return" if benchmark else "TAIEX total return"
        _write_report(result, output)
    except (KeyError, ValueError, OSError) as error:
        raise click.ClickException(f"無法完成歷史回測（{error}）") from None
