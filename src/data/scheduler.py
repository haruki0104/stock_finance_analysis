import datetime
import time

import schedule
from loguru import logger
from zoneinfo import ZoneInfo

from src.config import SCHEDULE_DAYS, SCHEDULE_TIME
from src.data.cache_manager import init_db
from src.data.free_data_client import FreeDataClient


# Lazy module-level client (avoids import-time network setup).
# Use get_client() to access; instantiated on first use.
_client = None


def get_client() -> FreeDataClient:
    global _client
    if _client is None:
        _client = FreeDataClient()
    return _client


def update_stock_prices(stock_ids: list[str] = None):
    client = get_client()
    today = datetime.date.today()
    start = (today - datetime.timedelta(days=365)).strftime("%Y-%m-%d")
    end = today.strftime("%Y-%m-%d")

    if stock_ids is None:
        info = client.all_stock_info()
        stock_ids = [
            s for s in info["stock_id"].astype(str).tolist()
            if s.isdigit() and len(s) == 4
        ][:50]

    logger.info(f"Scheduled update: fetching {len(stock_ids)} stocks from {start} to {end}")
    success = 0
    for sid in stock_ids:
        try:
            df = client.stock_price(sid, start, end)
            if not df.empty:
                success += 1
        except Exception as e:
            logger.debug(f"Update failed for {sid}: {e}")
        time.sleep(0.5)

    per_df = client.per_pbr_list()
    logger.info(f"Update complete: {success}/{len(stock_ids)} stocks, PER/PBR: {len(per_df)} records")


def update_per_pbr():
    client = get_client()
    df = client.per_pbr_list()
    logger.info(f"PER/PBR updated: {len(df)} records")


def daily_update(portfolio_report=None):
    client = get_client()
    logger.info("Starting daily data update...")
    update_per_pbr()
    info = client.all_stock_info()
    ids = [
        s for s in info["stock_id"].astype(str).tolist()
        if s.isdigit() and len(s) == 4
    ][:30]
    update_stock_prices(ids)
    logger.info("Daily update finished")
    if portfolio_report is not None:
        try:
            portfolio_report()
        except Exception as error:
            logger.warning(f"持倉報告更新失敗（{type(error).__name__}）")


def run_scheduler(portfolio_report=None):
    init_db()
    logger.info(f"Scheduler started. Will run daily at {SCHEDULE_TIME}")

    day_methods = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    for day in SCHEDULE_DAYS:
        getattr(schedule.every(), day_methods[day]).at(
            SCHEDULE_TIME, "Asia/Taipei"
        ).do(daily_update, portfolio_report)

    schedule.every().hour.do(lambda: logger.debug("Scheduler heartbeat..."))

    if datetime.datetime.now(ZoneInfo("Asia/Taipei")).hour >= 15:
        daily_update(portfolio_report)
    else:
        logger.info("Market still open, will update after close")

    logger.info("Scheduler entering loop (Ctrl+C to stop)")
    try:
        while True:
            schedule.run_pending()
            time.sleep(60)
    except KeyboardInterrupt:
        logger.info("Scheduler stopped by user")
