from parkshift.schedule import game_context_by_pk, unmapped_team_ids


def test_game_context_by_pk_maps_mlb_venue_to_savant_code() -> None:
    schedule = {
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
                    }
                ]
            }
        ]
    }

    games = game_context_by_pk(schedule)

    assert games["1"].home_team == "NYY"
    assert games["1"].away_team == "BOS"
    assert games["1"].savant_park_code == "nyy"


def test_game_context_by_pk_marks_neutral_site_as_unmapped() -> None:
    schedule = {
        "dates": [
            {
                "games": [
                    {
                        "gamePk": 1,
                        "gameType": "R",
                        "teams": {
                            "home": {"team": {"id": 119}},
                            "away": {"team": {"id": 135}},
                        },
                        "venue": {"id": 5150, "name": "Gocheok Sky Dome"},
                    }
                ]
            }
        ]
    }

    games = game_context_by_pk(schedule)

    assert games["1"].savant_park_code is None



def test_game_context_skips_postseason_bracket_placeholders() -> None:
    """A live season's schedule carries entries like "AL Wild Card #1" at venue
    "TBD". They are not clubs, so they must be skipped rather than crash the
    whole schedule."""
    schedule = {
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
                        "gameType": "F",
                        "teams": {
                            "home": {"team": {"id": 4618, "name": "AL Wild Card #1"}},
                            "away": {"team": {"id": 4944, "name": "AL Wild Card #2"}},
                        },
                        "venue": {"id": 401, "name": "AL Stadium"},
                    },
                ]
            }
        ]
    }

    games = game_context_by_pk(schedule)

    assert list(games) == ["1"]
    assert games["1"].home_team == "NYY"


def test_game_context_skips_malformed_games() -> None:
    schedule = {
        "dates": [
            {
                "games": [
                    {"gamePk": 1},
                    {"gamePk": 2, "teams": {"home": {"team": {}}}},
                    {
                        "gamePk": 3,
                        "gameType": "R",
                        "teams": {
                            "home": {"team": {"id": 147}},
                            "away": {"team": {"id": 111}},
                        },
                        "venue": {"id": 3313, "name": "Yankee Stadium"},
                    },
                ]
            }
        ]
    }

    assert list(game_context_by_pk(schedule)) == ["3"]


def test_unmapped_team_ids_reports_placeholders() -> None:
    schedule = {
        "dates": [
            {
                "games": [
                    {
                        "gamePk": 1,
                        "gameType": "F",
                        "teams": {
                            "home": {"team": {"id": 4618, "name": "AL Wild Card #1"}},
                            "away": {"team": {"id": 147, "name": "New York Yankees"}},
                        },
                        "venue": {"id": 401, "name": "AL Stadium"},
                    }
                ]
            }
        ]
    }

    assert unmapped_team_ids(schedule) == {4618: "AL Wild Card #1"}
