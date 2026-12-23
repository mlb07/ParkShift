import json

import pytest

from parkshift.snapshot import (
    SNAPSHOT_FORMAT_VERSION,
    Snapshot,
    SnapshotError,
    build_snapshot,
    identity_from_snapshot,
    load_snapshot,
    team_fit_from_snapshot,
)


LEADERBOARD = [
    {"player_id": "1", "player": "Judge, Aaron", "team_abbrev": "NYY", "hr_total": 58},
    {"player_id": "2", "player": "Soto, Juan", "team_abbrev": "NYY", "hr_total": 41},
]

DETAILS = {
    "1": [
        {
            "game_pk": "1",
            "result": "home_run",
            "batter_id": "1",
            "batter_name": "Judge, Aaron",
            "year": "2024",
            "nyy": "1",
            "hou": "1",
        },
        {
            "game_pk": "2",
            "result": "field_out",
            "batter_id": "1",
            "batter_name": "Judge, Aaron",
            "year": "2024",
            "nyy": "0",
            "hou": "1",
        },
    ],
    "2": [
        {
            "game_pk": "1",
            "result": "home_run",
            "batter_id": "2",
            "batter_name": "Soto, Juan",
            "year": "2024",
            "nyy": "1",
        }
    ],
}

SCHEDULE = {
    "dates": [
        {
            "games": [
                {
                    "gamePk": 1,
                    "gameType": "R",
                    "teams": {
                        "home": {"team": {"id": 147}},
                        "away": {"team": {"id": 111}},
                    },
                    "venue": {"id": 3313, "name": "Yankee Stadium"},
                },
                {
                    "gamePk": 2,
                    "gameType": "R",
                    "teams": {
                        "home": {"team": {"id": 147}},
                        "away": {"team": {"id": 117}},
                    },
                    "venue": {"id": 3313, "name": "Yankee Stadium"},
                },
                {
                    "gamePk": 3,
                    "gameType": "R",
                    "teams": {
                        "home": {"team": {"id": 111}},
                        "away": {"team": {"id": 147}},
                    },
                    "venue": {"id": 3, "name": "Fenway Park"},
                },
            ]
        }
    ]
}


@pytest.fixture
def snapshot_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "parkshift.snapshot.get_leaderboard", lambda **kwargs: LEADERBOARD
    )
    monkeypatch.setattr("parkshift.snapshot.get_schedule", lambda *a, **k: SCHEDULE)
    monkeypatch.setattr(
        "parkshift.snapshot.get_details",
        lambda *, player_id, **kwargs: DETAILS[str(player_id)],
    )
    build_snapshot(year=2024, output_dir=tmp_path / "snap", top=2)
    return tmp_path / "snap"


def test_build_snapshot_writes_a_complete_bundle(snapshot_dir) -> None:
    manifest = json.loads((snapshot_dir / "manifest.json").read_text())

    assert manifest["format_version"] == SNAPSHOT_FORMAT_VERSION
    assert manifest["year"] == 2024
    assert manifest["leaderboard_rows"] == 2
    assert manifest["detail_players"] == 2
    assert manifest["detail_rows"] == 3
    assert manifest["failed_players"] == []
    assert manifest["created_at"]
    assert (snapshot_dir / "leaderboard.json").exists()
    assert (snapshot_dir / "schedule.json").exists()
    assert (snapshot_dir / "details" / "1.json").exists()


def test_build_snapshot_records_failures_without_aborting(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(
        "parkshift.snapshot.get_leaderboard", lambda **kwargs: LEADERBOARD
    )
    monkeypatch.setattr("parkshift.snapshot.get_schedule", lambda *a, **k: SCHEDULE)

    def flaky_details(*, player_id, **kwargs):
        if str(player_id) == "2":
            raise RuntimeError("upstream refused")
        return DETAILS[str(player_id)]

    monkeypatch.setattr("parkshift.snapshot.get_details", flaky_details)

    manifest = build_snapshot(year=2024, output_dir=tmp_path / "snap", top=2)

    assert manifest.detail_players == 1
    assert manifest.failed_players == ("2",)


def test_build_snapshot_honors_explicit_player_ids(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(
        "parkshift.snapshot.get_leaderboard", lambda **kwargs: LEADERBOARD
    )
    monkeypatch.setattr("parkshift.snapshot.get_schedule", lambda *a, **k: SCHEDULE)
    monkeypatch.setattr(
        "parkshift.snapshot.get_details",
        lambda *, player_id, **kwargs: DETAILS[str(player_id)],
    )

    manifest = build_snapshot(
        year=2024, output_dir=tmp_path / "snap", player_ids=("2",)
    )

    assert manifest.detail_players == 1
    assert (tmp_path / "snap" / "details" / "2.json").exists()
    assert not (tmp_path / "snap" / "details" / "1.json").exists()


def test_load_snapshot_reads_the_bundle(snapshot_dir) -> None:
    snapshot = load_snapshot(snapshot_dir)

    assert snapshot.year == 2024
    assert snapshot.player_ids() == ("1", "2")
    assert snapshot.has_details("1") is True
    assert snapshot.has_details("999") is False
    assert len(snapshot.leaderboard()) == 2
    assert snapshot.schedule() == SCHEDULE


def test_load_snapshot_rejects_a_missing_manifest(tmp_path) -> None:
    with pytest.raises(SnapshotError):
        load_snapshot(tmp_path / "nope")


def test_load_snapshot_rejects_an_unknown_format_version(tmp_path) -> None:
    root = tmp_path / "snap"
    root.mkdir()
    (root / "manifest.json").write_text(json.dumps({"format_version": "99.0"}))

    with pytest.raises(SnapshotError):
        load_snapshot(root)


def test_snapshot_details_error_names_the_missing_player(snapshot_dir) -> None:
    snapshot = load_snapshot(snapshot_dir)

    with pytest.raises(SnapshotError, match="999"):
        snapshot.details("999")


def test_identity_from_snapshot_runs_without_the_network(snapshot_dir) -> None:
    identity = identity_from_snapshot(load_snapshot(snapshot_dir), player_id="1")

    assert identity.player_name == "Judge, Aaron"
    assert identity.source_teams == ("NYY",)
    assert identity.actual_home_hr == 1
    assert identity.source_park_hr == 1
    assert identity.source_park_matches_actual is True
    assert identity.park("minute_maid").translated_hr == 2


def test_team_fit_from_snapshot_runs_without_the_network(snapshot_dir) -> None:
    report = team_fit_from_snapshot(load_snapshot(snapshot_dir), player_id="1")

    assert report.player_name == "Judge, Aaron"
    assert report.current_teams == ("NYY",)
    assert len(report.projections) == 30


def test_snapshot_manifest_round_trips(snapshot_dir) -> None:
    snapshot = load_snapshot(snapshot_dir)
    data = snapshot.manifest.to_dict()

    assert Snapshot(root=snapshot.root, manifest=snapshot.manifest).year == 2024
    assert data["cat"] == "xhr"
    assert data["player_type"] == "Batter"
