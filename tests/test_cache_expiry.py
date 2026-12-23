"""A season still being played must not be cached forever.

Caching an in-progress season permanently freezes every number in the app at
whatever it was the first time anyone asked, which is how a leaderboard ends up
reporting April totals in August.
"""

import json
import os
import time
from datetime import date

import pytest

from parkshift.cache import (
    DEFAULT_LIVE_SEASON_TTL_SECONDS,
    is_cache_fresh,
    live_season_ttl_seconds,
    load_or_fetch_json,
    season_cache_max_age,
)


def test_completed_season_never_expires() -> None:
    today = date(2026, 8, 10)

    assert season_cache_max_age(2024, today=today) is None
    assert season_cache_max_age(2025, today=today) is None


def test_in_progress_season_expires() -> None:
    today = date(2026, 8, 10)

    assert season_cache_max_age(2026, today=today) == DEFAULT_LIVE_SEASON_TTL_SECONDS
    # A future season has no final data either, so treat it as live.
    assert season_cache_max_age(2027, today=today) == DEFAULT_LIVE_SEASON_TTL_SECONDS


def test_unknown_season_is_treated_as_live() -> None:
    assert season_cache_max_age(None) == DEFAULT_LIVE_SEASON_TTL_SECONDS


def test_live_ttl_is_configurable(monkeypatch) -> None:
    monkeypatch.setenv("PARKSHIFT_LIVE_CACHE_TTL", "42")
    assert live_season_ttl_seconds() == 42.0

    monkeypatch.setenv("PARKSHIFT_LIVE_CACHE_TTL", "nonsense")
    assert live_season_ttl_seconds() == DEFAULT_LIVE_SEASON_TTL_SECONDS

    monkeypatch.setenv("PARKSHIFT_LIVE_CACHE_TTL", "-5")
    assert live_season_ttl_seconds() == DEFAULT_LIVE_SEASON_TTL_SECONDS


def test_is_cache_fresh_respects_age(tmp_path) -> None:
    path = tmp_path / "entry.json"
    path.write_text("{}")

    assert is_cache_fresh(path, None) is True
    assert is_cache_fresh(path, 3600) is True

    old = time.time() - 7200
    os.utime(path, (old, old))
    assert is_cache_fresh(path, 3600) is False
    assert is_cache_fresh(path, None) is True
    assert is_cache_fresh(tmp_path / "missing.json", 3600) is False


def test_load_or_fetch_json_serves_a_fresh_entry(tmp_path) -> None:
    path = tmp_path / "entry.json"
    path.write_text(json.dumps({"value": "cached"}))
    calls = []

    result = load_or_fetch_json(
        path,
        lambda: calls.append(1) or {"value": "fetched"},
        max_age_seconds=3600,
    )

    assert result == {"value": "cached"}
    assert calls == []


def test_load_or_fetch_json_refetches_a_stale_entry(tmp_path) -> None:
    path = tmp_path / "entry.json"
    path.write_text(json.dumps({"value": "stale"}))
    old = time.time() - 7200
    os.utime(path, (old, old))

    result = load_or_fetch_json(path, lambda: {"value": "fresh"}, max_age_seconds=3600)

    assert result == {"value": "fresh"}
    assert json.loads(path.read_text()) == {"value": "fresh"}


def test_load_or_fetch_json_never_expires_without_a_max_age(tmp_path) -> None:
    path = tmp_path / "entry.json"
    path.write_text(json.dumps({"value": "ancient"}))
    old = time.time() - 60 * 60 * 24 * 400
    os.utime(path, (old, old))

    result = load_or_fetch_json(path, lambda: {"value": "fresh"})

    assert result == {"value": "ancient"}


def test_load_or_fetch_json_falls_back_to_stale_data_when_upstream_fails(tmp_path) -> None:
    """Stale numbers beat a broken page when the endpoint is down."""
    path = tmp_path / "entry.json"
    path.write_text(json.dumps({"value": "stale"}))
    old = time.time() - 7200
    os.utime(path, (old, old))

    def boom():
        raise ConnectionError("upstream down")

    result = load_or_fetch_json(path, boom, max_age_seconds=3600)

    assert result == {"value": "stale"}


def test_load_or_fetch_json_raises_when_there_is_no_fallback(tmp_path) -> None:
    def boom():
        raise ConnectionError("upstream down")

    with pytest.raises(ConnectionError):
        load_or_fetch_json(tmp_path / "missing.json", boom, max_age_seconds=3600)


def test_load_or_fetch_json_replaces_a_corrupt_entry(tmp_path) -> None:
    path = tmp_path / "entry.json"
    path.write_text("{ not json")

    result = load_or_fetch_json(path, lambda: {"value": "fresh"}, max_age_seconds=3600)

    assert result == {"value": "fresh"}
