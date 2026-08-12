STOP_LOSS_PCT = 0.05
TAKE_PROFIT_PCT = 0.10
TRAILING_STOP_PCT = 0.08
MODEL_SELL_THRESHOLD = 0.30


def should_stop_loss(entry_price: float, current_price: float, stop_loss_pct: float = STOP_LOSS_PCT) -> bool:
    if entry_price <= 0 or current_price <= 0:
        return False
    return (current_price / entry_price - 1) <= -stop_loss_pct


def should_take_profit(entry_price: float, current_price: float, take_profit_pct: float = TAKE_PROFIT_PCT) -> bool:
    if entry_price <= 0 or current_price <= 0:
        return False
    return (current_price / entry_price - 1) >= take_profit_pct


def should_trailing_stop(entry_price: float, current_price: float, highest_since_entry: float, trail_pct: float = TRAILING_STOP_PCT) -> bool:
    if highest_since_entry <= 0 or current_price <= 0:
        return False
    if current_price <= entry_price:
        return False
    return (highest_since_entry - current_price) / highest_since_entry >= trail_pct


def should_model_exit(p_up: float, threshold: float = MODEL_SELL_THRESHOLD) -> bool:
    return p_up < threshold


def check_exit_rules(
    entry_price: float,
    current_price: float,
    highest_since_entry: float | None = None,
    p_up: float | None = None,
    stop_loss_pct: float = STOP_LOSS_PCT,
    take_profit_pct: float = TAKE_PROFIT_PCT,
    trail_pct: float = TRAILING_STOP_PCT,
    model_threshold: float = MODEL_SELL_THRESHOLD,
) -> tuple[bool, str]:
    reasons = []
    if should_stop_loss(entry_price, current_price, stop_loss_pct):
        reasons.append("stop_loss")
    if should_take_profit(entry_price, current_price, take_profit_pct):
        reasons.append("take_profit")
    if highest_since_entry is not None and should_trailing_stop(entry_price, current_price, highest_since_entry, trail_pct):
        reasons.append("trailing_stop")
    if p_up is not None and should_model_exit(p_up, model_threshold):
        reasons.append("model_signal")
    if reasons:
        return True, "+".join(reasons)
    return False, ""
