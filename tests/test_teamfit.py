import pytest

from parkshift.schedule import GameContext
from parkshift.teamfit import (
    DESTINATION_TEAMS,
    TeamFitError,
    normalize_team,
    project_team_fit,
    team_venue_distribution,
)


def _row(game_pk: str, result: str, **flags) -> dict:
    row = {
        "game_pk": game_pk,
        "result": result,
        "batter_id": "592450",
        "batter_name": "Judge, Aaron",
        "year": "2024",
    }
    row.update(flags)
    return row


def _games() -> dict[str, GameContext]:
    return {
        # Yankees home games.
        "1": GameContext("1", "R", "NYY", "BOS", 3313, "Yankee Stadium", "nyy"),
        "2": GameContext("2", "R", "NYY", "BOS", 3313, "Yankee Stadium", "nyy"),
        # Yankees road games.
        "3": GameContext("3", "R", "BOS", "NYY", 3, "Fenway Park", "bos"),
        "4": GameContext("4", "R", "HOU", "NYY", 2392, "Minute Maid Park", "hou"),
        # Games that give the destination clubs a road slate of their own.
        "5": GameContext("5", "R", "NYY", "HOU", 3313, "Yankee Stadium", "nyy"),
        "6": GameContext("6", "R", "BOS", "HOU", 3, "Fenway Park", "bos"),
    }


def test_team_venue_distribution_counts_home_and_road_games() -> None:
    road, home = team_venue_distribution(_games(), "NYY")

    assert home == 3
    assert road == {"fenway": 1, "minute_maid": 1}


def test_team_venue_distribution_ignores_other_game_types() -> None:
    games = {
        "1": GameContext("1", "R", "BOS", "NYY", 3, "Fenway Park", "bos"),
        "2": GameContext("2", "W", "BOS", "NYY", 3, "Fenway Park", "bos"),
    }

    road, _ = team_venue_distribution(games, "NYY", game_types=("R",))

    assert road == {"fenway": 1}


def test_team_venue_distribution_skips_neutral_sites() -> None:
    games = {
        "1": GameContext("1", "R", "BOS", "NYY", 9999, "London Stadium", None),
    }

    road, _ = team_venue_distribution(games, "NYY")

    assert road == {}


def test_project_team_fit_reproduces_actual_home_hr_for_current_club() -> None:
    """The current club's home projection is a re-score of the same balls in the
    same park, so it must equal the player's real home total exactly."""
    rows = [
        _row("1", "home_run", nyy="1", bos="1", hou="1"),
        _row("2", "field_out", nyy="0", bos="1", hou="1"),
        _row("3", "home_run", nyy="1", bos="1", hou="0"),
        _row("4", "home_run", nyy="1", bos="0", hou="1"),
    ]

    report = project_team_fit(rows, _games(), current_teams=("NYY",))
    nyy = report.team("NYY")

    assert report.actual_total_hr == 3
    assert report.home_balls == 2
    assert report.road_balls == 2
    assert nyy.projected_home_hr == 1.0
    assert nyy.is_current_team is True


def test_project_team_fit_weights_road_balls_by_destination_slate() -> None:
    rows = [
        _row("1", "home_run", nyy="1", bos="1", hou="1"),
        _row("3", "home_run", nyy="1", bos="1", hou="0"),
    ]
    games = _games()

    report = project_team_fit(rows, games, current_teams=("NYY",))
    hou = report.team("HOU")

    # Houston's road slate here is one game at Yankee Stadium and one at Fenway,
    # so each road ball contributes the average of its nyy and bos flags.
    road_games, _ = team_venue_distribution(games, "HOU")
    assert road_games == {"yankee": 1, "fenway": 1}
    assert hou.projected_road_hr == pytest.approx(1.0)


def test_project_team_fit_ranks_batters_high_and_pitchers_low() -> None:
    rows = [
        _row("1", "home_run", nyy="1", bos="1", hou="1"),
        _row("2", "field_out", nyy="0", bos="1", hou="1"),
    ]

    batter = project_team_fit(rows, _games(), current_teams=("NYY",))
    pitcher = project_team_fit(
        rows, _games(), current_teams=("NYY",), player_type="Pitcher"
    )

    assert batter.projections[0].projected_total_hr >= batter.projections[-1].projected_total_hr
    assert pitcher.projections[0].projected_total_hr <= pitcher.projections[-1].projected_total_hr


def test_project_team_fit_covers_every_club() -> None:
    rows = [_row("1", "home_run", nyy="1")]

    report = project_team_fit(rows, _games(), current_teams=("NYY",))

    assert len(report.projections) == 30
    assert len(DESTINATION_TEAMS) == 30
    assert {projection.team for projection in report.projections} == set(DESTINATION_TEAMS)


def test_project_team_fit_can_limit_destinations() -> None:
    rows = [_row("1", "home_run", nyy="1", bos="1")]

    report = project_team_fit(
        rows, _games(), current_teams=("NYY",), destinations=("BOS", "NYY")
    )

    assert {projection.team for projection in report.projections} == {"BOS", "NYY"}


def test_project_team_fit_excludes_neutral_site_balls() -> None:
    games = dict(_games())
    games["9"] = GameContext("9", "R", "NYY", "BOS", 9999, "London Stadium", None)
    rows = [
        _row("1", "home_run", nyy="1"),
        _row("9", "home_run", nyy="1"),
    ]

    report = project_team_fit(rows, games, current_teams=("NYY",))

    assert report.unmapped_road_balls == 1
    assert report.actual_total_hr == 2
    assert report.home_balls == 1


def test_project_team_fit_requires_a_current_team() -> None:
    with pytest.raises(TeamFitError):
        project_team_fit([_row("1", "home_run")], _games(), current_teams=())


def test_project_team_fit_errors_when_no_ball_matches_the_schedule() -> None:
    rows = [_row("999", "home_run", nyy="1")]

    with pytest.raises(TeamFitError):
        project_team_fit(rows, _games(), current_teams=("NYY",))


def test_normalize_team_folds_aliases() -> None:
    assert normalize_team("ari") == "AZ"
    assert normalize_team("ATH") == "OAK"
    assert normalize_team(" nyy ") == "NYY"


def test_team_fit_report_to_dict_is_json_shaped() -> None:
    rows = [_row("1", "home_run", nyy="1", bos="1")]

    data = project_team_fit(
        rows, _games(), current_teams=("NYY",), destinations=("BOS",)
    ).to_dict()

    assert data["contract_version"] == "1.0"
    assert data["current_teams"] == ["NYY"]
    assert data["projections"][0]["team"] == "BOS"
    assert set(data["projections"][0]) == {
        "team",
        "park_id",
        "park_name",
        "is_current_team",
        "home_balls",
        "road_balls",
        "projected_home_hr",
        "projected_road_hr",
        "projected_total_hr",
        "actual_total_hr",
        "delta_vs_actual",
        "home_venue_games",
        "road_venue_games",
    }
