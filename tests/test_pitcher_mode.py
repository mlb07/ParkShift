"""Pitcher mode is a first-class product, not a relabelled batter report.

The Savant per-ball park flags are the same data for both player types, so a
pitcher's home park must reconstruct his real home HR allowed exactly, and every
"better" comparison has to invert: for a pitcher, fewer home runs is the good
outcome.
"""

from parkshift.identity import (
    calculate_home_park_identity,
    normalize_player_type,
    park_effect_label,
)
from parkshift.schedule import GameContext
from parkshift.teamfit import project_team_fit
from parkshift.validation import validate_home_park_identities, validation_summary


def _pitcher_row(game_pk: str, result: str, **flags) -> dict:
    row = {
        "game_pk": game_pk,
        "result": result,
        "pitcher_id": "543037",
        "pitcher_name": "Cole, Gerrit",
        "year": "2024",
    }
    row.update(flags)
    return row


def _games() -> dict[str, GameContext]:
    return {
        "1": GameContext("1", "R", "NYY", "BOS", 3313, "Yankee Stadium", "nyy"),
        "2": GameContext("2", "R", "NYY", "BOS", 3313, "Yankee Stadium", "nyy"),
        "3": GameContext("3", "R", "BOS", "NYY", 3, "Fenway Park", "bos"),
    }


def test_pitcher_identity_uses_pitcher_name_and_id_fields() -> None:
    rows = [_pitcher_row("1", "home_run", nyy="1")]

    identity = calculate_home_park_identity(
        rows, _games(), source_team="NYY", player_type="Pitcher"
    )

    assert identity.player_type == "Pitcher"
    assert identity.player_id == "543037"
    assert identity.player_name == "Cole, Gerrit"


def test_pitcher_source_park_reconstructs_actual_home_hr_allowed() -> None:
    rows = [
        _pitcher_row("1", "home_run", nyy="1", hou="1"),
        _pitcher_row("2", "home_run", nyy="1", hou="0"),
        _pitcher_row("2", "field_out", nyy="0", hou="1"),
    ]

    identity = calculate_home_park_identity(
        rows, _games(), source_team="NYY", player_type="Pitcher"
    )

    assert identity.actual_home_hr == 2
    assert identity.source_park_hr == 2
    assert identity.source_park_matches_actual is True


def test_pitcher_park_ranking_puts_the_fewest_home_runs_first() -> None:
    rows = [
        _pitcher_row("1", "home_run", nyy="1", hou="1", col="0"),
        _pitcher_row("2", "home_run", nyy="1", hou="0", col="0"),
    ]

    identity = calculate_home_park_identity(
        rows, _games(), source_team="NYY", player_type="Pitcher"
    )

    assert identity.parks[0].translated_hr <= identity.parks[-1].translated_hr
    assert identity.parks[0].parkshift_score <= identity.parks[-1].parkshift_score


def test_batter_park_ranking_puts_the_most_home_runs_first() -> None:
    rows = [
        {
            "game_pk": "1",
            "result": "home_run",
            "batter_id": "1",
            "batter_name": "Test, Player",
            "year": "2024",
            "nyy": "1",
            "hou": "1",
        }
    ]

    identity = calculate_home_park_identity(rows, _games(), source_team="NYY")

    assert identity.parks[0].translated_hr >= identity.parks[-1].translated_hr


def test_park_effect_label_inverts_language_for_pitchers() -> None:
    assert park_effect_label(4.0, "Pitcher") == "Strong Added"
    assert park_effect_label(1.5, "Pitcher") == "Added"
    assert park_effect_label(-4.0, "Pitcher") == "Strong Saved"
    assert park_effect_label(-1.5, "Pitcher") == "Saved"
    assert park_effect_label(0.0, "Pitcher") == "Neutral"
    assert park_effect_label(4.0, "Batter") == "Strong Help"
    assert park_effect_label(-4.0, "Batter") == "Strong Hurt"


def test_normalize_player_type_accepts_common_spellings() -> None:
    for value in ("Pitcher", "pitcher", "PITCHERS", "p"):
        assert normalize_player_type(value) == "Pitcher"
    for value in ("Batter", "batter", "", None, "unknown"):
        assert normalize_player_type(value) == "Batter"


def test_pitcher_team_fit_ranks_the_lowest_projection_first() -> None:
    rows = [
        _pitcher_row("1", "home_run", nyy="1", bos="1", hou="1"),
        _pitcher_row("3", "home_run", nyy="1", bos="0", hou="1"),
    ]

    report = project_team_fit(
        rows, _games(), current_teams=("NYY",), player_type="Pitcher"
    )

    assert report.player_type == "Pitcher"
    assert report.player_name == "Cole, Gerrit"
    totals = [projection.projected_total_hr for projection in report.projections]
    assert totals == sorted(totals)


def test_validation_runs_for_pitchers_and_reports_the_player_type() -> None:
    leaderboard = [
        {"player_id": "543037", "player": "Cole, Gerrit", "team_abbrev": "NYY", "hr_total": 2}
    ]
    details = {
        "543037": [
            _pitcher_row("1", "home_run", nyy="1"),
            _pitcher_row("2", "home_run", nyy="1"),
            _pitcher_row("3", "home_run", bos="1", nyy="1"),
        ]
    }
    schedule = {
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
                        "teams": {"home": {"team": {"id": 147}}, "away": {"team": {"id": 111}}},
                        "venue": {"id": 3313, "name": "Yankee Stadium"},
                    },
                    {
                        "gamePk": 3,
                        "gameType": "R",
                        "teams": {"home": {"team": {"id": 111}}, "away": {"team": {"id": 147}}},
                        "venue": {"id": 3, "name": "Fenway Park"},
                    },
                ]
            }
        ]
    }

    results = validate_home_park_identities(
        leaderboard, details, schedule, player_type="Pitcher"
    )
    summary = validation_summary(results)

    assert [result.status for result in results] == ["PASS"]
    assert results[0].player_type == "Pitcher"
    assert results[0].actual_home_hr == 2
    assert results[0].source_park_hr == 2
    assert summary["player_type"] == "Pitcher"
    assert summary["total_diff"] == 0


def test_validation_records_which_inference_strategy_was_used() -> None:
    leaderboard = [
        {"player_id": "1", "player": "Test, Player", "team_abbrev": "NYY", "hr_total": 1}
    ]
    details = {
        "1": [
            {
                "game_pk": "1",
                "result": "home_run",
                "batter_id": "1",
                "batter_name": "Test, Player",
                "year": "2024",
                "nyy": "1",
            },
            {
                "game_pk": "2",
                "result": "field_out",
                "batter_id": "1",
                "batter_name": "Test, Player",
                "year": "2024",
                "nyy": "0",
            },
        ]
    }
    schedule = {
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
                        "teams": {"home": {"team": {"id": 139}}, "away": {"team": {"id": 147}}},
                        "venue": {"id": 12, "name": "Tropicana Field"},
                    },
                ]
            }
        ]
    }

    results = validate_home_park_identities(leaderboard, details, schedule)

    assert results[0].source_team_inference == "schedule"
    assert validation_summary(results)["source_team_inference_counts"] == {"schedule": 1}
