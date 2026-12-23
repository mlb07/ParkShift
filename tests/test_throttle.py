import io
from urllib.error import HTTPError, URLError

import pytest

from parkshift import savant_hr
from parkshift.savant_hr import (
    SavantHomeRunError,
    SavantRateLimitError,
    _HostThrottle,
    fetch_text,
)


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
        return False


def _ok(body: str = "payload"):
    return _Response(body.encode("utf-8"))


def _http_error(code: int, retry_after: str | None = None):
    headers = {"Retry-After": retry_after} if retry_after else {}
    return HTTPError("https://example.test", code, "boom", headers, None)


@pytest.fixture
def no_sleep(monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr(savant_hr.time, "sleep", lambda seconds: slept.append(seconds))
    savant_hr._THROTTLE.reset()
    return slept


def test_fetch_text_returns_the_body_on_success(monkeypatch, no_sleep) -> None:
    monkeypatch.setattr(savant_hr, "urlopen", lambda *a, **k: _ok("hello"))

    assert fetch_text("https://example.test/x") == "hello"


def test_fetch_text_retries_a_retryable_status_then_succeeds(monkeypatch, no_sleep) -> None:
    monkeypatch.setenv("PARKSHIFT_MAX_RETRIES", "3")
    calls = {"n": 0}

    def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] < 3:
            raise _http_error(503)
        return _ok("recovered")

    monkeypatch.setattr(savant_hr, "urlopen", flaky)

    assert fetch_text("https://example.test/x") == "recovered"
    assert calls["n"] == 3


def test_fetch_text_does_not_retry_a_client_error(monkeypatch, no_sleep) -> None:
    monkeypatch.setenv("PARKSHIFT_MAX_RETRIES", "3")
    calls = {"n": 0}

    def not_found(*args, **kwargs):
        calls["n"] += 1
        raise _http_error(404)

    monkeypatch.setattr(savant_hr, "urlopen", not_found)

    with pytest.raises(HTTPError):
        fetch_text("https://example.test/x")
    assert calls["n"] == 1


def test_fetch_text_raises_a_rate_limit_error_after_exhausting_retries(
    monkeypatch, no_sleep
) -> None:
    monkeypatch.setenv("PARKSHIFT_MAX_RETRIES", "2")
    monkeypatch.setattr(
        savant_hr, "urlopen", lambda *a, **k: (_ for _ in ()).throw(_http_error(429))
    )

    with pytest.raises(SavantRateLimitError, match="429"):
        fetch_text("https://example.test/x")


def test_fetch_text_wraps_connection_failures(monkeypatch, no_sleep) -> None:
    monkeypatch.setenv("PARKSHIFT_MAX_RETRIES", "1")
    monkeypatch.setattr(
        savant_hr,
        "urlopen",
        lambda *a, **k: (_ for _ in ()).throw(URLError("no route")),
    )

    with pytest.raises(SavantHomeRunError, match="failed after 2 attempts"):
        fetch_text("https://example.test/x")


def test_fetch_text_honors_retry_after_for_non_429_statuses(monkeypatch, no_sleep) -> None:
    monkeypatch.setenv("PARKSHIFT_MAX_RETRIES", "1")
    calls = {"n": 0}

    def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise _http_error(503, retry_after="7")
        return _ok("done")

    monkeypatch.setattr(savant_hr, "urlopen", flaky)

    assert fetch_text("https://example.test/x") == "done"
    assert no_sleep == [7.0]


def test_throttle_spaces_requests_to_the_same_host() -> None:
    throttle = _HostThrottle()
    waits: list[float] = []
    original = savant_hr.time.sleep
    try:
        savant_hr.time.sleep = waits.append
        throttle.wait("a.test", 0)
        assert waits == []
    finally:
        savant_hr.time.sleep = original

    # The second call to the same host must be scheduled after the interval,
    # while a different host is unaffected.
    throttle = _HostThrottle()
    throttle.wait("a.test", 5)
    assert throttle._next_allowed["a.test"] > 0
    assert "b.test" not in throttle._next_allowed


def test_throttle_penalize_pushes_the_host_further_out() -> None:
    throttle = _HostThrottle()
    throttle.wait("a.test", 1)
    before = throttle._next_allowed["a.test"]
    throttle.penalize("a.test", 30)

    assert throttle._next_allowed["a.test"] >= before + 30


def test_zero_interval_disables_throttling(monkeypatch, no_sleep) -> None:
    monkeypatch.setenv("PARKSHIFT_MIN_REQUEST_INTERVAL", "0")
    monkeypatch.setattr(savant_hr, "urlopen", lambda *a, **k: _ok("fast"))

    assert fetch_text("https://example.test/a") == "fast"
    assert fetch_text("https://example.test/b") == "fast"
    assert no_sleep == []
