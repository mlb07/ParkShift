from parkshift.uncertainty import (
    DEFAULT_CONFIDENCE,
    bootstrap_park_totals,
)


PARKS = ["yankee", "fenway", "coors"]


def test_bootstrap_returns_empty_result_below_the_minimum_ball_count() -> None:
    result = bootstrap_park_totals([[1, 0, 1]], [1], PARKS, resamples=100)

    assert result.resamples == 0
    assert result.help_hurt is None
    assert result.translated_hr == {}


def test_bootstrap_returns_empty_result_with_no_balls() -> None:
    result = bootstrap_park_totals([], [], PARKS)

    assert result.resamples == 0
    assert result.ball_count == 0


def test_bootstrap_interval_brackets_the_point_estimate() -> None:
    flags = [[1, 0, 0], [1, 1, 0], [1, 1, 1], [0, 1, 1], [1, 0, 1]]
    source = [1, 1, 1, 0, 1]

    result = bootstrap_park_totals(flags, source, PARKS, resamples=500)

    point_source = sum(source)
    park_totals = [sum(row[index] for row in flags) for index in range(len(PARKS))]
    point_help_hurt = point_source - sum(park_totals) / len(PARKS)

    assert result.help_hurt.low <= point_help_hurt <= result.help_hurt.high
    assert result.source_park_hr.low <= point_source <= result.source_park_hr.high
    for index, park_id in enumerate(PARKS):
        interval = result.translated_hr[park_id]
        assert interval.low <= park_totals[index] <= interval.high


def test_bootstrap_is_deterministic_for_identical_input() -> None:
    """A cached response and a fresh one must not report different intervals."""
    flags = [[1, 0, 1], [0, 1, 1], [1, 1, 0], [1, 0, 0]]
    source = [1, 0, 1, 1]

    first = bootstrap_park_totals(flags, source, PARKS, resamples=200)
    second = bootstrap_park_totals(flags, source, PARKS, resamples=200)

    assert first.help_hurt == second.help_hurt
    assert first.translated_hr == second.translated_hr


def test_bootstrap_collapses_when_every_ball_is_identical() -> None:
    flags = [[1, 1, 1]] * 6
    source = [1] * 6

    result = bootstrap_park_totals(flags, source, PARKS, resamples=200)

    # Every resample produces the same totals, so the interval has zero width.
    assert result.help_hurt.low == result.help_hurt.high == 0.0
    assert result.source_park_hr.low == result.source_park_hr.high == 6.0


def test_bootstrap_reports_its_settings() -> None:
    flags = [[1, 0, 1], [0, 1, 1]]
    result = bootstrap_park_totals(flags, [1, 0], PARKS, resamples=64)

    assert result.resamples == 64
    assert result.confidence == DEFAULT_CONFIDENCE
    assert result.ball_count == 2


def test_bootstrap_rejects_mismatched_shapes() -> None:
    result = bootstrap_park_totals([[1, 0], [0, 1]], [1, 0], PARKS, resamples=50)

    assert result.resamples == 0


def test_bootstrap_result_to_dict_is_json_shaped() -> None:
    flags = [[1, 0, 1], [0, 1, 1], [1, 1, 0]]
    data = bootstrap_park_totals(flags, [1, 0, 1], PARKS, resamples=50).to_dict()

    assert set(data) == {
        "resamples",
        "confidence",
        "ball_count",
        "help_hurt",
        "source_park_hr",
        "park_average_hr",
    }
    assert set(data["help_hurt"]) == {"low", "high"}
