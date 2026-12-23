"""Bootstrap confidence intervals for ParkShift park translations.

A player's Home-Park Identity rests on a small set of home HR-candidate batted
balls, often around 40. A `+6.9` park change built on 40 balls and a `+1.3`
built on the same 40 balls are not equally meaningful, but a point estimate
alone renders them identically.

The resampling here treats the observed home balls as the sample and draws with
replacement from them. Each park's translated total, the 30-park average, and
the park change are recomputed on every resample, so the reported interval
reflects how much the answer depends on which balls the player happened to hit.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


DEFAULT_RESAMPLES = 2000
DEFAULT_CONFIDENCE = 0.90
BOOTSTRAP_SEED = 20240401
MIN_BALLS_FOR_INTERVAL = 2


@dataclass(frozen=True)
class Interval:
    low: float
    high: float

    def to_dict(self) -> dict:
        return {"low": self.low, "high": self.high}


@dataclass(frozen=True)
class BootstrapResult:
    resamples: int
    confidence: float
    ball_count: int
    help_hurt: Interval | None
    source_park_hr: Interval | None
    park_average_hr: Interval | None
    translated_hr: dict[str, Interval]
    parkshift_score: dict[str, Interval]

    def to_dict(self) -> dict:
        return {
            "resamples": self.resamples,
            "confidence": self.confidence,
            "ball_count": self.ball_count,
            "help_hurt": self.help_hurt.to_dict() if self.help_hurt else None,
            "source_park_hr": (
                self.source_park_hr.to_dict() if self.source_park_hr else None
            ),
            "park_average_hr": (
                self.park_average_hr.to_dict() if self.park_average_hr else None
            ),
        }


def bootstrap_park_totals(
    flag_matrix: list[list[int]],
    source_flags: list[int],
    park_ids: list[str],
    *,
    resamples: int = DEFAULT_RESAMPLES,
    confidence: float = DEFAULT_CONFIDENCE,
    seed: int = BOOTSTRAP_SEED,
) -> BootstrapResult:
    """Resample home balls and report percentile intervals.

    `flag_matrix` is one row per home HR-candidate ball, one column per park,
    holding 1 when the ball clears that park's wall. `source_flags` is the same
    ball set scored against whichever park the ball was actually hit in, which
    matters for traded players whose home games span two parks.

    The seed is fixed so identical inputs always produce identical intervals.
    A cached response and a fresh one must not disagree.
    """
    ball_count = len(flag_matrix)
    park_count = len(park_ids)
    empty = BootstrapResult(
        resamples=0,
        confidence=confidence,
        ball_count=ball_count,
        help_hurt=None,
        source_park_hr=None,
        park_average_hr=None,
        translated_hr={},
        parkshift_score={},
    )
    if ball_count < MIN_BALLS_FOR_INTERVAL or park_count == 0 or resamples <= 0:
        return empty

    flags = np.asarray(flag_matrix, dtype=np.int32)
    source = np.asarray(source_flags, dtype=np.int32)
    if flags.shape != (ball_count, park_count) or source.shape != (ball_count,):
        return empty

    rng = np.random.default_rng(seed)
    # Multinomial counts are equivalent to sampling ball indices with
    # replacement, and let every resample collapse to one matrix product.
    counts = rng.multinomial(ball_count, np.full(ball_count, 1.0 / ball_count), size=resamples)

    park_totals = counts @ flags
    source_totals = counts @ source
    park_averages = park_totals.mean(axis=1)
    help_hurt = source_totals - park_averages

    tail = (1.0 - confidence) / 2.0
    low_pct = tail * 100.0
    high_pct = (1.0 - tail) * 100.0

    def interval(samples: np.ndarray) -> Interval:
        low, high = np.percentile(samples, [low_pct, high_pct])
        return Interval(low=float(low), high=float(high))

    translated: dict[str, Interval] = {}
    scores: dict[str, Interval] = {}
    score_samples = park_totals - park_averages[:, None]
    for index, park_id in enumerate(park_ids):
        translated[park_id] = interval(park_totals[:, index])
        scores[park_id] = interval(score_samples[:, index])

    return BootstrapResult(
        resamples=resamples,
        confidence=confidence,
        ball_count=ball_count,
        help_hurt=interval(help_hurt),
        source_park_hr=interval(source_totals),
        park_average_hr=interval(park_averages),
        translated_hr=translated,
        parkshift_score=scores,
    )
