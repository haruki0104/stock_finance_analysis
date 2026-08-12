import backtrader as bt
from loguru import logger
from datetime import timedelta
from src.config import TOP_N_STOCKS, REBALANCE_WEEKDAY, REBALANCE_MIN_DIFF_SHARES, SHARE_LOT_SIZE


def _rebalance_equal_weight(strategy: bt.Strategy, top_stocks: list[str]) -> None:
    """Equal-weight rebalance helper shared by multi-factor strategies.

    - Each top stock targets `portfolio_value / n_top` (rounded down to
      SHARE_LOT_SIZE-share round lots, Taiwan rule).
    - Skips orders smaller than REBALANCE_MIN_DIFF_SHARES to avoid churn.
    - Closes positions for stocks leaving the top list.
    """
    target_per = strategy.broker.getvalue() / max(len(top_stocks), 1)
    for data in strategy.datas:
        sid = data._name
        pos = strategy.getposition(data).size
        close = data.close[0]
        if sid in top_stocks:
            if close > 0:
                target_size = int(target_per / close / SHARE_LOT_SIZE) * SHARE_LOT_SIZE
                if target_size > 0:
                    diff = target_size - pos
                    if diff > REBALANCE_MIN_DIFF_SHARES:
                        strategy.buy(data=data, size=diff)
                    elif diff < -REBALANCE_MIN_DIFF_SHARES:
                        strategy.sell(data=data, size=abs(diff))
        elif pos > 0:
            strategy.sell(data=data, size=pos)


class MultiFactorBacktestStrategy(bt.Strategy):
    """真實多因子回測策略：每個再平衡日動態調用 MultiFactorModel 打分選股"""
    params = (
        ("top_n", TOP_N_STOCKS),
        ("rebalance_day", REBALANCE_WEEKDAY),  # 週五
        ("lookback_days", 90),
        ("client", None),
        ("model", None),
        ("stock_ids", []),
        ("max_workers", 10),
    )

    def __init__(self):
        self.rebalance_log = []  # 記錄每次選股與因子分數
        self.prev_top = set()

    def next(self):
        current_date = self.datas[0].datetime.date(0)
        if current_date.weekday() != self.params.rebalance_day:
            return
        self.rebalance(current_date)

    def rebalance(self, current_date):
        end_dt = current_date.strftime("%Y-%m-%d")
        start_dt = (current_date - timedelta(days=self.params.lookback_days)).strftime("%Y-%m-%d")

        try:
            scores = self.params.model.score_universe(
                self.params.stock_ids, start_dt, end_dt, max_workers=self.params.max_workers
            )
        except Exception as e:
            logger.warning(f"MultiFactor score failed on {end_dt}: {e}")
            scores = None

        if scores is None or scores.empty:
            logger.warning(f"No scores available on {end_dt}, skip rebalance.")
            return

        top_df = scores.head(self.params.top_n)
        top_stocks = top_df["stock_id"].astype(str).tolist()

        # 記錄選股與因子分數供後續分析
        log_entry = {
            "date": end_dt,
            "top_stocks": top_stocks,
            "scores": scores.to_dict("records"),
        }
        self.rebalance_log.append(log_entry)

        _rebalance_equal_weight(self, top_stocks)

        self.prev_top = set(top_stocks)
        logger.info(f"[{end_dt}] Rebalance → TOP {len(top_stocks)}: {top_stocks}")


class MultiFactorRotationStrategy(bt.Strategy):
    params = (
        ("top_n", TOP_N_STOCKS),
        ("rebalance_day", REBALANCE_WEEKDAY),
    )

    def __init__(self):
        self.smas5 = {}
        self.smas20 = {}
        self.smas60 = {}
        self.rsis = {}
        for data in self.datas:
            self.smas5[data._name] = bt.ind.SMA(data.close, period=5)
            self.smas20[data._name] = bt.ind.SMA(data.close, period=20)
            self.rsis[data._name] = bt.ind.RSI(data.close, period=14)
            if len(data) > 60:
                self.smas60[data._name] = bt.ind.SMA(data.close, period=60)

    def next(self):
        current_date = self.datas[0].datetime.date(0)
        if current_date.weekday() != self.params.rebalance_day:
            return
        if len(self) < 60:
            return
        self.rebalance()

    def rebalance(self):
        scores = {}
        for data in self.datas:
            sid = data._name
            score = 0.5
            close = data.close[0]

            ma5 = self.smas5[sid][0] if sid in self.smas5 else close
            ma20 = self.smas20[sid][0] if sid in self.smas20 else close
            ma60 = self.smas60[sid][0] if sid in self.smas60 else close
            rsi = self.rsis[sid][0] if sid in self.rsis else 50

            if close > ma20:
                score += 0.15
            if close > ma60:
                score += 0.15
            if ma20 > ma60:
                score += 0.10
            if 30 <= rsi <= 70:
                score += 0.10
            if rsi < 30:
                score += 0.20

            scores[sid] = score

        ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)
        top_stocks = [s[0] for s in ranked[:self.params.top_n]]

        _rebalance_equal_weight(self, top_stocks)


class SingleStockStrategy(bt.Strategy):
    """用於分析單一股票是否符合回測邏輯的策略"""
    params = (
        ("buy_threshold", 0.65),
        ("sell_threshold", 0.45),
        ("rebalance_day", 4),
    )

    def __init__(self):
        self.sma5 = bt.ind.SMA(self.data.close, period=5)
        self.sma20 = bt.ind.SMA(self.data.close, period=20)
        self.sma60 = bt.ind.SMA(self.data.close, period=60)
        self.rsi = bt.ind.RSI(self.data.close, period=14)

    def next(self):
        if self.data.datetime.date(0).weekday() != self.params.rebalance_day:
            return

        score = 0.5
        close = self.data.close[0]
        ma5 = self.sma5[0]
        ma20 = self.sma20[0]
        ma60 = self.sma60[0]
        rsi = self.rsi[0]

        if close > ma20: score += 0.1
        if close > ma60: score += 0.1
        if ma20 > ma60: score += 0.1
        if rsi < 30: score += 0.15
        elif rsi > 70: score -= 0.15
        if ma5 > ma20: score += 0.1

        pos = self.getposition(self.data).size
        if score >= self.params.buy_threshold and pos == 0:
            size = int(self.broker.getcash() / close / 10) * 10
            if size > 0:
                self.buy(size=size)
        elif score < self.params.sell_threshold and pos > 0:
            self.close()


class BuyAndHoldStrategy(bt.Strategy):
    def __init__(self):
        self.ordered = False

    def next(self):
        if not self.ordered and len(self) >= 20:
            per_stock = self.broker.getvalue() / max(len(self.datas), 1)
            for data in self.datas:
                close = data.close[0]
                if close > 0:
                    size = int(per_stock / close / 1000) * 1000
                    if size > 0:
                        self.buy(data=data, size=size)
            self.ordered = True
