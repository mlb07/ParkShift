from parkshift.identity import (
    BORDERLINE_PARK_COUNT,
    NO_DOUBT_PARK_COUNT,
    calculate_home_park_identity,
)
from parkshift.savant_hr import SAVANT_PARK_CODES
from parkshift.schedule import GameContext


ALL_CODES = list(SAVANT_PARK_CODES)


def _row(game_pk: str, result: str, clears: list[str]) -> dict:
    row = {
        "game_pk": game_pk,
        "result": result,
        "batter_id": "592450",
        "batter_name": "Judge, Aaron",
        "year": "2024",
    }
    for code in ALL_CODES:
        row[code] = "1" if code in clears else "0"
    return row


def _games(count: int) -> dict[str, GameContext]:
    return {
        str(index): GameContext(
            str(index), "R", "NYY", "BOS", 3313, "Yankee Stadium", "nyy"
        )
        for index in range(1, count + 1)
    }


def test_identity_counts_no_doubt_park_dependent_and_dead_balls() -> None:
    rows = [
        _row("1", "home_run", ALL_CODES),            # clears all 30
        _row("2", "home_run", ["nyy", "hou", "cin"]),  # park dependent
        _row("3", "field_out", []),                    # clears nothing
    ]

    identity = calculate_home_park_identity(rows, _games(3), source_team="NYY")

    assert identity.no_doubt_hr == 1
    assert identity.park_dependent_hr == 1
    assert identity.dead_balls == 1


def test_ball_park_count_is_computed_from_the_flags() -> None:
    rows = [_row("1", "home_run", ["nyy", "hou", "cin", "bos"])]

    identity = calculate_home_park_identity(rows, _games(1), source_team="NYY")
    ball = identity.home_balls[0]

    assert ball.park_count == 4
    assert ball.is_park_dependent is True
    assert ball.is_no_doubt is False
    assert ball.is_home_run is True


def test_markers_carry_the_park_count_and_no_doubt_flag() -> None:
    rows = [_row("1", "home_run", ALL_CODES)]

    identity = calculate_home_park_identity(rows, _games(1), source_team="NYY")
    marker = identity.park("yankee").home_runs[0]

    assert marker.park_count == NO_DOUBT_PARK_COUNT
    assert marker.is_no_doubt is True
    assert marker.is_borderline is False


def test_park_result_counts_dependent_and_borderline_home_runs() -> None:
    borderline = ALL_CODES[:BORDERLINE_PARK_COUNT]
    rows = [
        _row("1", "home_run", ALL_CODES),
        _row("2", "home_run", borderline),
    ]

    identity = calculate_home_park_identity(rows, _games(2), source_team="NYY")
    first = identity.park(SAVANT_PARK_CODES[borderline[0]])

    assert first.translated_hr == 2
    assert first.park_dependent_hr == 1
    assert first.borderline_hr == 1


def test_park_flags_align_with_park_order() -> None:
    rows = [_row("1", "home_run", ["nyy", "col"])]

    identity = calculate_home_park_identity(rows, _games(1), source_team="NYY")
    ball = identity.home_balls[0]

    assert len(ball.park_flags) == len(identity.park_order) == 30
    yankee_index = identity.park_order.index("yankee")
    coors_index = identity.park_order.index("coors")
    fenway_index = identity.park_order.index("fenway")
    assert ball.clears(yankee_index) is True
    assert ball.clears(coors_index) is True
    assert ball.clears(fenway_index) is False


def test_balls_clearing_returns_only_matching_balls() -> None:
    rows = [
        _row("1", "home_run", ["nyy"]),
        _row("2", "home_run", ["hou"]),
    ]

    identity = calculate_home_park_identity(rows, _games(2), source_team="NYY")

    assert len(identity.balls_clearing("yankee")) == 1
    assert len(identity.balls_clearing("minute_maid")) == 1
    assert identity.balls_clearing("fenway") == ()


def test_swing_balls_finds_only_balls_that_differ_between_two_parks() -> None:
    rows = [
        _row("1", "home_run", ["nyy", "hou"]),   # same in both
        _row("2", "home_run", ["hou"]),           # only Houston
        _row("3", "field_out", []),               # neither
    ]

    identity = calculate_home_park_identity(rows, _games(3), source_team="NYY")
    swing = identity.swing_balls("minute_maid", "yankee")

    assert len(swing) == 1
    assert swing[0].game_pk == "2"


def test_swing_balls_is_empty_for_unknown_parks() -> None:
    rows = [_row("1", "home_run", ["nyy"])]

    identity = calculate_home_park_identity(rows, _games(1), source_team="NYY")

    assert identity.swing_balls("yankee", "not_a_park") == ()
    assert identity.park_index("not_a_park") == -1


def test_home_balls_are_serialized_in_the_contract() -> None:
    rows = [_row("1", "home_run", ["nyy", "hou"])]

    data = calculate_home_park_identity(rows, _games(1), source_team="NYY").to_dict()

    assert len(data["home_balls"]) == 1
    assert data["home_balls"][0]["park_count"] == 2
    assert len(data["home_balls"][0]["park_flags"]) == 30
    assert len(data["park_order"]) == 30
    assert set(data["park_order"]) == {park["park_id"] for park in data["parks"]}
