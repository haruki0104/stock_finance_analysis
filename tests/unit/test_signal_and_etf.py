"""Unit tests for src/model/signal.py and src/analysis/etf0050.py signal logic."""
import pandas as pd
import pytest

from src.model.signal import generate_signals
from src.analysis.etf0050 import get_reasonable_per, build_prediction_record


# ── generate_signals ──────────────────────────────────────────────

def _make_scores(n=20):
    return pd.DataFrame({
        "stock_id": [f"{2330+i:04d}" for i in range(n)],
        "total_score": [1.0 - i*0.05 for i in range(n)],
        "rank": list(range(1, n+1)),
    })


def test_generate_signals_empty():
    assert generate_signals(pd.DataFrame()).empty


def test_generate_signals_top_n_buy():
    scores = _make_scores(20)
    out = generate_signals(scores)
    # Top N are BUY
    assert (out["signal"] == "BUY").sum() == 10
    # Rest are HOLD
    assert (out["signal"] == "HOLD").sum() == 10


def test_generate_signals_with_prev_holdings_emits_sell():
    scores = _make_scores(20)  # IDs 2330..2349, ranks 1..20
    # Hold first 5 (2330..2334) plus 3 that fall outside top 10 (2340, 2341, 2342)
    prev = ["2330", "2331", "2340", "2341", "2342"]
    out = generate_signals(scores, prev_holdings=prev)
    sell_ids = out[out["signal"] == "SELL"]["stock_id"].tolist()
    # 2340/2341/2342 have rank 11/12/13 → not in top 10 → SELL
    assert "2340" in sell_ids
    assert "2341" in sell_ids
    assert "2342" in sell_ids
    # 2330/2331 in top 10 → BUY, not SELL
    assert "2330" not in sell_ids
    assert "2331" not in sell_ids


# ── get_reasonable_per ─────────────────────────────────────────────

def test_get_reasonable_per_known_stocks():
    assert get_reasonable_per("2330") == (18.0, 28.0)  # 半導體
    assert get_reasonable_per("2881") == (12.0, 18.0)  # 金融
    assert get_reasonable_per("2412") == (14.0, 20.0)  # 電信
    assert get_reasonable_per("1301") == (10.0, 16.0)  # 塑化


def test_get_reasonable_per_unknown_falls_back():
    assert get_reasonable_per("9999") == (15.0, 25.0)


# ── build_prediction_record ────────────────────────────────────────

class _FakeModel:
    """Returns a deterministic synthetic scores DataFrame."""
    def __init__(self, n=20):
        self.n = n

    def score_universe(self, ids, start, end, max_workers=5):
        return pd.DataFrame({
            "stock_id": ids[:self.n],
            "total_score": [0.5 - i*0.01 for i in range(self.n)],
            "close_price": [100.0 + i for i in range(self.n)],
            "rank": list(range(1, self.n+1)),
        })


def test_build_prediction_record_basic():
    model = _FakeModel(n=20)
    sids = [f"{i:04d}" for i in range(20)]
    rec = build_prediction_record(model, sids, "2026-08-12", 5)
    assert rec is not None
    assert rec["prediction_date"] == "2026-08-12"
    assert rec["validation_date"] == "2026-08-26"
    assert rec["universe"] == "ETF0050"
    assert len(rec["stocks"]) == 20
    # Top 10 → BUY / up
    buys = [s for s in rec["stocks"] if s["signal"] == "BUY"]
    assert len(buys) == 10
    assert all(s["expected_direction_2w"] == "up" for s in buys)
    # At least 3 SELL / down
    sells = [s for s in rec["stocks"] if s["signal"] == "SELL"]
    assert len(sells) >= 3
    assert all(s["expected_direction_2w"] == "down" for s in sells)


def test_build_prediction_record_empty_returns_none():
    class _EmptyModel:
        def score_universe(self, *_a, **_k):
            return pd.DataFrame()
    rec = build_prediction_record(_EmptyModel(), [], "2026-08-12", 5)
    assert rec is None


def test_build_prediction_record_schema_matches_validator():
    """Schema must match what src/validate_prediction.py expects."""
    model = _FakeModel(n=15)
    rec = build_prediction_record(model, [f"{i:04d}" for i in range(15)], "2026-08-12", 5)
    for s in rec["stocks"]:
        assert "stock_id" in s
        assert "close_price" in s
        assert "expected_direction_2w" in s
        assert "signal" in s
        assert s["expected_direction_2w"] in {"up", "down", "flat"}
        assert s["signal"] in {"BUY", "HOLD", "SELL"}