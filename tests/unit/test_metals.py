"""Unit tests for src/analysis/metals.py (no network access)."""
import pandas as pd
import pytest

from src.analysis.metals import METALS, evaluate_all, evaluate_metal, render_metal
from src.analysis.price_levels import LevelError


def _frame(closes, spread=2.0):
    close = pd.Series([float(c) for c in closes])
    return pd.DataFrame({
        "date": pd.date_range("2025-01-01", periods=len(close), freq="D"),
        "High": close + spread,
        "Low": close - spread,
        "Close": close,
    })


def _downtrend(n=260, top=200.0, step=0.4):
    return [top - i * step for i in range(n)]


def test_registry_covers_gold_silver_and_tw_etfs():
    assert METALS["GC=F"]["kind"] == "metal"
    assert METALS["SI=F"]["kind"] == "metal"
    assert METALS["00635U.TW"]["kind"] == "etf"
    assert METALS["00708L.TW"]["leverage"] == 2


def test_evaluate_metal_uses_injected_price_frame():
    result = evaluate_metal("GC=F", price_df=_frame(_downtrend()))
    assert result["symbol"] == "GC=F"
    assert result["name"] == METALS["GC=F"]["name"]
    assert result["levels"]["current"] == pytest.approx(96.4)
    assert result["consensus"] is not None


def test_evaluate_metal_rejects_unknown_symbol():
    with pytest.raises(LevelError):
        evaluate_metal("NOT-A-METAL")


def test_evaluate_all_reports_error_instead_of_raising(monkeypatch):
    def boom(symbol, years=2):
        raise RuntimeError("network down")

    monkeypatch.setattr("src.analysis.metals.fetch_series", boom)
    results = evaluate_all(symbols=("GC=F", "SI=F"))
    assert len(results) == 2
    assert all("error" in result for result in results)
    assert all(result["name"] for result in results)


def test_render_metal_includes_consensus_reference():
    lines = render_metal(evaluate_metal("GC=F", price_df=_frame(_downtrend())))
    assert any("機構情境參考" in line for line in lines)
    assert any("ING" in line for line in lines)
