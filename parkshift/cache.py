from __future__ import annotations

import json
import os
import time
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Callable, TypeVar


T = TypeVar("T")

# A season still being played changes every day. Finished seasons never change,
# so only live data needs an expiry.
DEFAULT_LIVE_SEASON_TTL_SECONDS = 6 * 60 * 60


def default_cache_dir() -> Path:
    env_dir = os.environ.get("PARKSHIFT_CACHE_DIR")
    if env_dir:
        return Path(env_dir)
    return Path.home() / ".cache" / "parkshift"


def live_season_ttl_seconds() -> float:
    """How long cached data for an in-progress season stays fresh."""
    raw = os.environ.get("PARKSHIFT_LIVE_CACHE_TTL")
    if raw is None:
        return DEFAULT_LIVE_SEASON_TTL_SECONDS
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_LIVE_SEASON_TTL_SECONDS
    return value if value >= 0 else DEFAULT_LIVE_SEASON_TTL_SECONDS


def season_cache_max_age(year: int | None, *, today: date | None = None) -> float | None:
    """Cache lifetime for data scoped to one season.

    A completed season is immutable, so its data is cached forever. A season
    still in progress is not: totals, schedules, and per-ball rows all keep
    changing, and caching those permanently freezes the app at whatever the
    numbers were the first time anyone asked.
    """
    if year is None:
        return live_season_ttl_seconds()
    current_year = (today or date.today()).year
    if int(year) < current_year:
        return None
    return live_season_ttl_seconds()


def is_cache_fresh(path: str | Path, max_age_seconds: float | None) -> bool:
    cache_path = Path(path)
    if not cache_path.exists():
        return False
    if max_age_seconds is None:
        return True
    try:
        age = time.time() - cache_path.stat().st_mtime
    except OSError:
        return False
    return age <= max_age_seconds


def load_or_fetch_json(
    path: str | Path,
    fetcher: Callable[[], T],
    *,
    use_cache: bool = True,
    max_age_seconds: float | None = None,
) -> T:
    """Read cached JSON, refetching when it is missing or past `max_age_seconds`.

    `max_age_seconds=None` means the entry never expires, which is correct for
    data that cannot change (a finished season, a final game feed).
    """
    cache_path = Path(path)
    if use_cache and is_cache_fresh(cache_path, max_age_seconds):
        try:
            return json.loads(cache_path.read_text())
        except (OSError, json.JSONDecodeError):
            # A truncated or unreadable entry should be replaced, not fatal.
            pass

    try:
        data = fetcher()
    except Exception:
        # Upstream is unavailable. Stale data beats no data, so fall back to a
        # expired entry when one exists rather than failing the whole request.
        if use_cache and cache_path.exists():
            try:
                return json.loads(cache_path.read_text())
            except (OSError, json.JSONDecodeError):
                pass
        raise
    if use_cache:
        write_json(cache_path, data)
    return data


def write_json(path: str | Path, data: object) -> None:
    cache_path = Path(path)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        "w",
        encoding="utf-8",
        dir=cache_path.parent,
        delete=False,
    ) as file:
        json.dump(data, file)
        temp_name = file.name
    Path(temp_name).replace(cache_path)

