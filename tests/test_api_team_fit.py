import json

import pytest

from parkshift.api import (
    create_app,
    team_fit_cache_key,
    team_fit_payload,
    team_fit_response_cache_path,
)


SCHEDULE = {
    "dates": [
        {
            "games": [
                {
                    "gamePk": 1,
                    "gameType": "R",
                    "teams": {"home": {"team": {"id": 147}}, "away": {"team": {"id": 111}}},
                    "venue": {"id": 3313, "name": "Yankee Stadium"},
                },
                {
                    "gamePk": 2,
                    "gameType": "R",
                    "teams": {"home": {"team": {"id": 111}}, "away": {"team": {"id": 147}}},
                    "venue": {"id": 3, "name": "Fenway Park"},
                },
                {
                    "gamePk": 3,
                    "gameType": "R",
                    "teams": {"home": {"team": {"id": 147}}, "away": {"team": {"id": 117}}},
                    "venue": {"id": 3313, "name": "Yankee Stadium"},
                },
            ]
        }
    ]
}

DETAIL_ROWS = [
    {
        "game_pk": "1",
        "result": "home_run",
        "batter_id": "592450",
        "batter_name": "Judge, Aaron",
        "year": "2024",
        "nyy": "1",
        "bos": "1",
        "hou": "1",
    },
    {
        "game_pk": "2",
        "result": "home_run",
        "batter_id": "592450",
        "batter_name": "Judge, Aaron",
        "year": "2024",
        "nyy": "1",
        "bos": "1",
        "hou": "0",
    },
]


@pytest.fixture
def stub_upstream(monkeypatch, tmp_path):
    monkeypatch.setenv("PARKSHIFT_CACHE_DIR", str(tmp_path / "cache"))
    # These caches are module-level and outlive a single test. Each test gets a
    # fresh cache directory, so a stale in-memory hit would answer from the
    # previous test's data and skip the disk write entirely.
    from parkshift import api

    api._TEAM_FIT_RESPONSE_CACHE.clear()
    api._IDENTITY_RESPONSE_CACHE.clear()
    monkeypatch.setattr(
        "parkshift.identity.get_details", lambda **kwargs: DETAIL_ROWS
    )
    monkeypatch.setattr("parkshift.identity.get_schedule", lambda *a, **k: SCHEDULE)
    monkeypatch.setattr(
        "parkshift.identity.get_leaderboard",
        lambda **kwargs: [
            {"player": "Judge, Aaron", "team_abbrev": "NYY", "player_id": "592450"}
        ],
    )


def test_team_fit_payload_is_json_shaped(stub_upstream) -> None:
    payload = team_fit_payload(player_id="592450", year=2024)

    assert payload["player_id"] == "592450"
    assert payload["current_teams"] == ["NYY"]
    assert payload["actual_total_hr"] == 2
    assert len(payload["projections"]) == 30
    json.dumps(payload)


def test_team_fit_payload_rejects_out_of_range_years(stub_upstream) -> None:
    with pytest.raises(ValueError):
        team_fit_payload(player_id="592450", year=2000)


def test_team_fit_cache_key_separates_player_types() -> None:
    batter = team_fit_cache_key(player_id="1", year=2024, player_type="Batter")
    pitcher = team_fit_cache_key(player_id="1", year=2024, player_type="Pitcher")

    assert batter != pitcher
    assert team_fit_response_cache_path(batter) != team_fit_response_cache_path(pitcher)


def test_team_fit_endpoint_returns_projections(stub_upstream) -> None:
    fastapi_testclient = pytest.importorskip("fastapi.testclient")
    client = fastapi_testclient.TestClient(create_app())

    response = client.get("/team-fit", params={"player_id": "592450", "year": 2024})

    assert response.status_code == 200
    body = response.json()
    assert body["current_teams"] == ["NYY"]
    assert len(body["projections"]) == 30


def test_team_fit_endpoint_requires_a_player(stub_upstream) -> None:
    fastapi_testclient = pytest.importorskip("fastapi.testclient")
    client = fastapi_testclient.TestClient(create_app())

    response = client.get("/team-fit", params={"year": 2024})

    assert response.status_code == 400


def test_team_fit_endpoint_reuses_the_disk_cache(stub_upstream, tmp_path) -> None:
    fastapi_testclient = pytest.importorskip("fastapi.testclient")
    client = fastapi_testclient.TestClient(create_app())

    first = client.get("/team-fit", params={"player_id": "592450", "year": 2024})
    key = team_fit_cache_key(player_id="592450", year=2024)

    assert first.status_code == 200
    assert team_fit_response_cache_path(key).exists()


def test_identity_endpoint_exposes_the_new_contract_fields(stub_upstream) -> None:
    fastapi_testclient = pytest.importorskip("fastapi.testclient")
    client = fastapi_testclient.TestClient(create_app())

    response = client.get("/identity", params={"player_id": "592450", "year": 2024})

    assert response.status_code == 200
    body = response.json()
    for field in (
        "park_order",
        "home_balls",
        "no_doubt_hr",
        "park_dependent_hr",
        "source_team_inference",
        "help_hurt_low",
        "help_hurt_high",
        "help_hurt_is_significant",
    ):
        assert field in body
