"""Unit tests for src/data/cache_manager.py round-trip and expiry."""
import pandas as pd
import pytest

from src.data import cache_manager


def test_set_and_get_roundtrip():
    cache_manager.init_db()
    df = pd.DataFrame({"a": [1, 2], "b": ["x", "y"]})
    cache_manager.set_cache("test_dataset", df, "2330", "2026-01-01", "2026-12-31")
    got = cache_manager.get_cached("test_dataset", "2330", "2026-01-01", "2026-12-31", max_age_days=1)
    assert got is not None
    assert not got.empty
    pd.testing.assert_frame_equal(got.reset_index(drop=True), df.reset_index(drop=True))


def test_get_cached_misses_returns_none():
    cache_manager.init_db()
    got = cache_manager.get_cached("nonexistent", "9999", "1900-01-01", "1900-02-01", max_age_days=1)
    assert got is None or got.empty


def test_empty_df_set_is_ignored():
    cache_manager.init_db()
    cache_manager.set_cache("empty_test", pd.DataFrame(), "2330", "2026-01-01", "2026-12-31")
    got = cache_manager.get_cached("empty_test", "2330", "2026-01-01", "2026-12-31", max_age_days=1)
    # Empty frames are not stored → cache miss
    assert got is None or got.empty


def test_clear_cache_removes_entries():
    cache_manager.init_db()
    df = pd.DataFrame({"a": [1]})
    cache_manager.set_cache("clear_test", df, "2330", "2026-01-01", "2026-12-31")
    cache_manager.clear_cache("clear_test")
    got = cache_manager.get_cached("clear_test", "2330", "2026-01-01", "2026-12-31", max_age_days=1)
    assert got is None or got.empty