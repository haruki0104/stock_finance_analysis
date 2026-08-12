"""Unit tests for src/validate_prediction.py validation logic.

Mock FreeDataClient so no network is hit. Tests the previously-broken `results`
list population, direction bucketization, and 80% accuracy threshold logic.
"""
import json
import pytest
import pandas as pd
from datetime import datetime, timedelta
from pathlib import Path
from click.testing import CliRunner

import src.validate_prediction as vp
from src.validate_prediction import main, validate_record


class _FakeClient:
    """Returns synthetic close prices keyed by stock_id."""
    def __init__(self, prices_map):
        self.prices_map = prices_map

    def stock_price(self, sid, start, end):
        # Return last close for sid in the requested window.
        price = self.prices_map.get(sid, 100.0)
        date = pd.Timestamp(end)
        return pd.DataFrame({"Close": [price], "date": [date]})


def _make_record(pred_close_map, expected_dirs, signals=None):
    """pred_close_map: {sid: close}; expected_dirs: {sid: 'up'|'down'|'flat'}"""
    stocks = []
    for sid in pred_close_map:
        stocks.append({
            "stock_id": sid,
            "close_price": pred_close_map[sid],
            "expected_direction_2w": expected_dirs[sid],
            "signal": signals.get(sid, "HOLD") if signals else "HOLD",
        })
    return {
        "prediction_date": "2026-07-01",
        "validation_date": "2026-07-15",
        "stocks": stocks,
    }


def test_validate_record_all_correct_up(monkeypatch, tmp_path):
    """All stocks predicted 'up' and rose >2% → 100% accuracy, should_update=True."""
    pred_close = {"2330": 100.0, "2317": 200.0}
    val_close = {"2330": 110.0, "2317": 220.0}  # +10% each
    record = _make_record(pred_close, {s: "up" for s in pred_close},
                          signals={s: "BUY" for s in pred_close})
    rec_path = tmp_path / "rec.json"
    rec_path.write_text(json.dumps(record))

    monkeypatch.setattr(vp, "FreeDataClient", lambda: _FakeClient(val_close))
    out = validate_record(str(rec_path))
    assert out["total"] == 2
    assert out["correct"] == 2
    assert abs(out["accuracy_pct"] - 100.0) < 1e-6
    assert out["should_update"] is True
    # Bug-fix check: details must now be populated
    assert len(out["details"]) == 2
    assert all(d["correct"] for d in out["details"])
    assert all(d["actual_direction"] == "up" for d in out["details"])


def test_validate_record_all_wrong(monkeypatch, tmp_path):
    """Predicted 'up' but price fell >2% → 0% accuracy."""
    pred_close = {"2330": 100.0}
    val_close = {"2330": 90.0}  # -10%
    record = _make_record(pred_close, {"2330": "up"})
    rec_path = tmp_path / "rec.json"
    rec_path.write_text(json.dumps(record))

    monkeypatch.setattr(vp, "FreeDataClient", lambda: _FakeClient(val_close))
    out = validate_record(str(rec_path))
    assert out["correct"] == 0
    assert out["total"] == 1
    assert abs(out["accuracy_pct"] - 0.0) < 1e-6
    assert out["should_update"] is False
    assert out["details"][0]["actual_direction"] == "down"


def test_validate_record_flat_threshold(monkeypatch, tmp_path):
    """Move within ±2% → 'flat'. Predicted 'flat' → correct."""
    pred_close = {"2330": 100.0, "2317": 200.0}
    val_close = {"2330": 101.0, "2317": 199.0}  # +1% and -0.5% → both flat
    record = _make_record(pred_close, {s: "flat" for s in pred_close})
    rec_path = tmp_path / "rec.json"
    rec_path.write_text(json.dumps(record))

    monkeypatch.setattr(vp, "FreeDataClient", lambda: _FakeClient(val_close))
    out = validate_record(str(rec_path))
    assert out["correct"] == 2
    assert all(d["actual_direction"] == "flat" for d in out["details"])


def test_validate_record_80_threshold_boundary(monkeypatch, tmp_path):
    """4/5 correct → 80% exactly → should_update True (boundary inclusive)."""
    pred_close = {f"23{i:02d}": 100.0 for i in range(5)}
    # 4 correct, 1 wrong
    val_close = {f"23{i:02d}": 110.0 for i in range(4)}  # 4 correct 'up'
    val_close["2304"] = 90.0  # wrong
    expected = {f"23{i:02d}": "up" for i in range(4)}
    expected["2304"] = "up"
    record = _make_record(pred_close, expected)
    rec_path = tmp_path / "rec.json"
    rec_path.write_text(json.dumps(record))

    monkeypatch.setattr(vp, "FreeDataClient", lambda: _FakeClient(val_close))
    out = validate_record(str(rec_path))
    assert out["correct"] == 4
    assert out["total"] == 5
    assert abs(out["accuracy_pct"] - 80.0) < 1e-6
    assert out["should_update"] is True


def test_validate_record_diagonal_split(monkeypatch, tmp_path):
    """3 up-correct + 2 down-correct → 100% accuracy."""
    pred_close = {"2330": 100.0, "2317": 200.0, "2454": 300.0, "2412": 400.0, "2881": 500.0}
    val_close = {"2330": 110.0, "2317": 220.0, "2454": 330.0,
                 "2412": 380.0, "2881": 470.0}  # 3 up + 2 down
    expected = {"2330": "up", "2317": "up", "2454": "up",
                "2412": "down", "2881": "down"}
    record = _make_record(pred_close, expected)
    rec_path = tmp_path / "rec.json"
    rec_path.write_text(json.dumps(record))

    monkeypatch.setattr(vp, "FreeDataClient", lambda: _FakeClient(val_close))
    out = validate_record(str(rec_path))
    assert out["correct"] == 5
    assert out["total"] == 5
    assert out["should_update"] is True


def test_validate_record_details_schema(monkeypatch, tmp_path):
    """Verify each detail has all the fields the fix added."""
    pred_close = {"2330": 100.0}
    val_close = {"2330": 110.0}
    record = _make_record(pred_close, {"2330": "up"}, signals={"2330": "BUY"})
    rec_path = tmp_path / "rec.json"
    rec_path.write_text(json.dumps(record))

    monkeypatch.setattr(vp, "FreeDataClient", lambda: _FakeClient(val_close))
    out = validate_record(str(rec_path))
    d = out["details"][0]
    for k in ("stock_id", "expected_direction", "actual_direction",
              "pred_close", "val_close", "change_pct", "signal", "correct"):
        assert k in d, f"missing field {k} in detail"
    assert d["stock_id"] == "2330"
    assert d["expected_direction"] == "up"
    assert d["actual_direction"] == "up"
    assert d["pred_close"] == 100.0
    assert d["val_close"] == 110.0
    assert d["signal"] == "BUY"
    assert d["correct"] is True