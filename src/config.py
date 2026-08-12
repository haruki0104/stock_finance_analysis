from pathlib import Path
import os

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
CACHE_DB_PATH = DATA_DIR / "cache.db"
REPORT_DIR = PROJECT_ROOT / "reports"


def _ensure_dirs():
    """Lazy directory creation; call explicitly when needed (avoids import side-effects)."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)


BACKTEST_START = "2023-06-01"
BACKTEST_END = "2026-05-01"

TRADING_FEE_RATE = 0.001425
TAX_RATE = 0.003
SLIPPAGE = 0.001

SCORE_WEIGHTS = {
    "fundamental": 0.30,
    "institutional": 0.25,
    "technical": 0.20,
    "warrant": 0.10,
    "sentiment": 0.15,
}

REBALANCE_FREQ = "W"
TOP_N_STOCKS = 10
CACHE_EXPIRE_DAYS = 1

# Rebalance weekday (0=Mon ... 4=Fri)
REBALANCE_WEEKDAY = 4
# Multi-factor backtest lookback window (days)
BACKTEST_LOOKBACK_DAYS = 90
# Sizing: trade only if share diff exceeds this threshold (avoids churn)
REBALANCE_MIN_DIFF_SHARES = 500
# Share lot size (Taiwan: 1000 shares per round lot)
SHARE_LOT_SIZE = 1000

SCHEDULE_TIME = "18:30"
SCHEDULE_DAYS = [0, 1, 2, 3, 4]

# --- 0050 ETF ---
# Static fallback list of 0050 constituents (used when live fetch fails).
ETF0050_COMPONENTS = [
    "2330", "2317", "2454", "6505", "2412", "2308", "2881", "2882", "2891",
    "1303", "1301", "2886", "2884", "3008", "2382", "3711", "1216", "2885",
    "2603", "4904", "2207", "5876", "2883", "3034", "3231", "2379", "2327",
    "2609", "2615", "2356", "2002", "3037", "2890", "2892", "4938", "2357",
    "2633", "2377", "2376", "5880", "3443", "2404", "6414", "6669", "2889",
    "2345", "6239", "5347", "5274", "1101",
]

# Industry-specific reasonable PER bands {stock_id: (low, high)}.
# Stocks not listed fall back to INDUSTRY_PER_DEFAULT.
INDUSTRY_PER_BANDS = {
    # 金融
    "2881": (12.0, 18.0), "2882": (12.0, 18.0), "2891": (12.0, 18.0),
    "2886": (12.0, 18.0), "2884": (12.0, 18.0), "2885": (12.0, 18.0),
    "2883": (12.0, 18.0), "2890": (12.0, 18.0), "2892": (12.0, 18.0),
    "5880": (12.0, 18.0), "2889": (12.0, 18.0), "5876": (12.0, 18.0),
    # 半導體 / 電子
    "2330": (18.0, 28.0), "2454": (18.0, 28.0), "2379": (18.0, 28.0),
    "3034": (18.0, 28.0), "3443": (18.0, 28.0), "3231": (18.0, 28.0),
    "3711": (18.0, 28.0), "5274": (18.0, 28.0), "5347": (18.0, 28.0),
    "3008": (18.0, 28.0), "6414": (18.0, 28.0), "6669": (18.0, 28.0),
    # 傳產 / 航運
    "2603": (10.0, 18.0), "2609": (10.0, 18.0), "2615": (10.0, 18.0),
    "2002": (10.0, 18.0), "1101": (10.0, 18.0), "1216": (10.0, 18.0),
    "2207": (10.0, 18.0), "2633": (10.0, 18.0), "2404": (10.0, 18.0),
    # 電腦週邊 / 零組件
    "2317": (14.0, 22.0), "2382": (14.0, 22.0), "2357": (14.0, 22.0),
    "4938": (14.0, 22.0), "2356": (14.0, 22.0), "2377": (14.0, 22.0),
    "2376": (14.0, 22.0), "2345": (14.0, 22.0), "6239": (14.0, 22.0),
    # 通訊 / 電信
    "2412": (14.0, 20.0), "4904": (14.0, 20.0),
    # 塑化
    "1301": (10.0, 16.0), "1303": (10.0, 16.0), "6505": (10.0, 16.0),
}
INDUSTRY_PER_DEFAULT = (15.0, 25.0)

# --- Short-term model config ---
FORWARD_RETURN_DAYS = 5
BUY_THRESHOLD = 0.02
SELL_THRESHOLD = -0.02
TOP_N_WEEKLY = 5
STOP_LOSS_PCT = 0.05
TAKE_PROFIT_PCT = 0.10
TRAILING_STOP_PCT = 0.08
MODEL_SELL_THRESHOLD_PCT = 0.30
MAX_POSITION_PCT = 20.0
MODEL_PATH = PROJECT_ROOT / "models" / "short_term_model.txt"
MODEL_LOOKBACK_DAYS = 60
