import pytest


@pytest.fixture(autouse=True)
def _no_request_throttle(monkeypatch):
    """Disable the per-host request spacing so tests never sleep.

    Production defaults to spacing requests out because Savant's endpoints are
    undocumented, but a test that mocks the network should not pay for that.
    """
    monkeypatch.setenv("PARKSHIFT_MIN_REQUEST_INTERVAL", "0")
    monkeypatch.setenv("PARKSHIFT_MAX_RETRIES", "0")
