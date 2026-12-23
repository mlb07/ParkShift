from parkshift.identity import (
    calculate_home_park_identity,
    infer_teams_from_schedule,
    resolve_player_teams,
)
from parkshift.schedule import GameContext


def _row(game_pk: str, result: str = "home_run", **flags) -> dict:
    row = {
        "game_pk": game_pk,
        "result": result,
        "batter_id": "1",
        "batter_name": "Test, Player",
        "year": "2024",
    }
    row.update(flags)
    return row


def test_schedule_inference_finds_the_only_club_in_every_game() -> None:
    games = {
        "1": GameContext("1", "R", "NYY", "BOS", 3313, "Yankee Stadium", "nyy"),
        "2": GameContext("2", "R", "TB", "NYY", 12, "Tropicana Field", "tb"),
        "3": GameContext("3", "R", "NYY", "HOU", 3313, "Yankee Stadium", "nyy"),
    }
    rows = [_row("1"), _row("2"), _row("3")]

    assert infer_teams_from_schedule(rows, games) == ("NYY",)


def test_schedule_inference_resolves_a_traded_player_to_both_home_parks() -> None:
    """The leaderboard reports one club per season, which silently picks the
    wrong park for a player who moved. Schedule matchups do not."""
    games = {
        "1": GameContext("1", "R", "MIA", "ATL", 4169, "loanDepot park", "mia"),
        "2": GameContext("2", "R", "MIA", "PHI", 4169, "loanDepot park", "mia"),
        "3": GameContext("3", "R", "WSH", "MIA", 3309, "Nationals Park", "wsh"),
        "4": GameContext("4", "R", "NYY", "BOS", 3313, "Yankee Stadium", "nyy"),
        "5": GameContext("5", "R", "NYY", "TB", 3313, "Yankee Stadium", "nyy"),
        "6": GameContext("6", "R", "BOS", "NYY", 3, "Fenway Park", "bos"),
    }
    rows = [
        _row("1", game_date="2024-04-01"),
        _row("2", game_date="2024-04-10"),
        _row("3", game_date="2024-05-01"),
        _row("4", game_date="2024-08-01"),
        _row("5", game_date="2024-08-10"),
        _row("6", game_date="2024-09-01"),
    ]

    assert infer_teams_from_schedule(rows, games) == ("MIA", "NYY")


def test_schedule_inference_refuses_when_games_cannot_distinguish_the_club() -> None:
    """Two games between the same two clubs give no way to tell which one the
    player was on. Refusing is better than coin-flipping a park."""
    games = {
        "1": GameContext("1", "R", "NYY", "BOS", 3313, "Yankee Stadium", "nyy"),
        "2": GameContext("2", "R", "BOS", "NYY", 3, "Fenway Park", "bos"),
    }

    assert infer_teams_from_schedule([_row("1"), _row("2")], games) == ()


def test_schedule_inference_ignores_other_game_types() -> None:
    games = {
        "1": GameContext("1", "R", "NYY", "BOS", 3313, "Yankee Stadium", "nyy"),
        "2": GameContext("2", "R", "TB", "NYY", 12, "Tropicana Field", "tb"),
        "3": GameContext("3", "W", "LAD", "SD", 22, "Dodger Stadium", "lad"),
    }
    rows = [_row("1"), _row("2"), _row("3")]

    assert infer_teams_from_schedule(rows, games, allowed_game_types=("R",)) == ("NYY",)


def test_schedule_inference_skips_neutral_site_home_games() -> None:
    games = {
        "1": GameContext("1", "R", "NYY", "BOS", 9999, "London Stadium", None),
        "2": GameContext("2", "R", "TB", "NYY", 12, "Tropicana Field", "tb"),
        "3": GameContext("3", "R", "NYY", "HOU", 3313, "Yankee Stadium", "nyy"),
    }
    rows = [_row("1"), _row("2"), _row("3")]

    assert infer_teams_from_schedule(rows, games) == ("NYY",)


def test_schedule_inference_returns_nothing_without_a_home_game() -> None:
    games = {
        "1": GameContext("1", "R", "BOS", "NYY", 3, "Fenway Park", "bos"),
        "2": GameContext("2", "R", "TB", "NYY", 12, "Tropicana Field", "tb"),
    }

    assert infer_teams_from_schedule([_row("1"), _row("2")], games) == ()


def test_resolve_player_teams_prefers_explicit_over_inference() -> None:
    games = {"1": GameContext("1", "R", "NYY", "BOS", 3313, "Yankee Stadium", "nyy")}

    teams, strategy = resolve_player_teams([_row("1")], games, source_team="BOS")

    assert teams == ("BOS",)
    assert strategy == "explicit"


def test_resolve_player_teams_uses_detail_row_team_field_when_present() -> None:
    games = {
        "1": GameContext("1", "R", "NYY", "BOS", 3313, "Yankee Stadium", "nyy"),
        "2": GameContext("2", "R", "BOS", "NYY", 3, "Fenway Park", "bos"),
    }
    rows = [_row("1", team_abbrev="NYY"), _row("2", team_abbrev="NYY")]

    teams, strategy = resolve_player_teams(rows, games)

    assert teams == ("NYY",)
    assert strategy == "detail_rows"


def test_resolve_player_teams_falls_through_to_schedule() -> None:
    games = {
        "1": GameContext("1", "R", "NYY", "BOS", 3313, "Yankee Stadium", "nyy"),
        "2": GameContext("2", "R", "TB", "NYY", 12, "Tropicana Field", "tb"),
    }

    teams, strategy = resolve_player_teams([_row("1"), _row("2")], games)

    assert teams == ("NYY",)
    assert strategy == "schedule"


def test_resolve_player_teams_falls_back_to_leaderboard_last() -> None:
    games = {
        "1": GameContext("1", "R", "NYY", "BOS", 3313, "Yankee Stadium", "nyy"),
        "2": GameContext("2", "R", "BOS", "NYY", 3, "Fenway Park", "bos"),
    }

    teams, strategy = resolve_player_teams(
        [_row("1"), _row("2")], games, leaderboard_team="NYY"
    )

    assert teams == ("NYY",)
    assert strategy == "leaderboard"


def test_identity_reports_the_inference_strategy_it_used() -> None:
    games = {
        "1": GameContext("1", "R", "NYY", "BOS", 3313, "Yankee Stadium", "nyy"),
        "2": GameContext("2", "R", "TB", "NYY", 12, "Tropicana Field", "tb"),
    }
    rows = [_row("1", nyy="1"), _row("2", nyy="1")]

    identity = calculate_home_park_identity(rows, games)

    assert identity.source_team_inference == "schedule"
    assert identity.to_dict()["source_team_inference"] == "schedule"
