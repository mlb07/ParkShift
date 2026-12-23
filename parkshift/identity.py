from __future__ import annotations

from dataclasses import dataclass

from parkshift.mlb import TEAM_HOME_PARK_ID
from parkshift.parks import load_parks
from parkshift.savant_hr import (
    SAVANT_PARK_CODES,
    SavantHomeRunError,
    find_player_row,
    find_player_row_by_id,
    get_details,
    get_leaderboard,
)
from parkshift.schedule import GameContext, game_context_by_pk, get_schedule
from parkshift.statsapi import get_play_metadata_by_id
from parkshift.uncertainty import DEFAULT_RESAMPLES, bootstrap_park_totals


PARK_ID_TO_SAVANT_CODE = {park_id: code for code, park_id in SAVANT_PARK_CODES.items()}
IDENTITY_CONTRACT_VERSION = "1.0"
DETAIL_ROW_TEAM_FIELDS = (
    "team_abbrev",
    "batter_team",
    "batting_team",
    "bat_team",
    "team",
)
PITCHER_DETAIL_ROW_TEAM_FIELDS = (
    "team_abbrev",
    "pitcher_team",
    "pitching_team",
    "team",
)


class IdentityError(ValueError):
    pass


class NoHomeRowsError(IdentityError):
    pass


class NoDetailRowsError(IdentityError):
    pass


class SourceTeamInferenceError(IdentityError):
    pass


NO_DOUBT_PARK_COUNT = 30
BORDERLINE_PARK_COUNT = 10


@dataclass(frozen=True)
class ParkShiftHomeRunMarker:
    play_id: str | None
    game_pk: str
    game_date: str | None
    result: str | None
    source_park_id: str
    source_park_name: str
    distance_ft: int | None
    launch_angle: int | None
    exit_velocity: float | None
    spray_angle_deg: float | None
    coord_x: float | None
    coord_y: float | None
    coordinate_source: str | None
    park_count: int | None = None

    @property
    def is_no_doubt(self) -> bool:
        return self.park_count == NO_DOUBT_PARK_COUNT

    @property
    def is_borderline(self) -> bool:
        return (
            self.park_count is not None
            and 0 < self.park_count <= BORDERLINE_PARK_COUNT
        )

    def to_dict(self) -> dict:
        return {
            "play_id": self.play_id,
            "game_pk": self.game_pk,
            "game_date": self.game_date,
            "distance_ft": self.distance_ft,
            "launch_angle": self.launch_angle,
            "exit_velocity": self.exit_velocity,
            "spray_angle_deg": self.spray_angle_deg,
            "park_count": self.park_count,
            "is_no_doubt": self.is_no_doubt,
            "is_borderline": self.is_borderline,
        }


@dataclass(frozen=True)
class ParkShiftBall:
    """One home HR-candidate batted ball with its 30-park outcome.

    `park_flags` is a fixed-length string of "1"/"0" aligned to the identity's
    `park_order`, which keeps the payload small enough to send every ball to the
    browser. The frontend needs the balls that *fail* in a park just as much as
    the ones that clear, so it can show which balls a park change actually
    turns over.
    """

    play_id: str | None
    game_pk: str
    game_date: str | None
    result: str | None
    source_park_id: str
    park_flags: str
    park_count: int
    distance_ft: int | None
    launch_angle: int | None
    exit_velocity: float | None
    spray_angle_deg: float | None

    @property
    def is_home_run(self) -> bool:
        return self.result == "home_run"

    @property
    def is_no_doubt(self) -> bool:
        return self.park_count == NO_DOUBT_PARK_COUNT

    @property
    def is_park_dependent(self) -> bool:
        return 0 < self.park_count < NO_DOUBT_PARK_COUNT

    def clears(self, park_index: int) -> bool:
        return 0 <= park_index < len(self.park_flags) and self.park_flags[park_index] == "1"

    def to_dict(self) -> dict:
        return {
            "play_id": self.play_id,
            "game_pk": self.game_pk,
            "game_date": self.game_date,
            "result": self.result,
            "source_park_id": self.source_park_id,
            "park_flags": self.park_flags,
            "park_count": self.park_count,
            "distance_ft": self.distance_ft,
            "launch_angle": self.launch_angle,
            "exit_velocity": self.exit_velocity,
            "spray_angle_deg": self.spray_angle_deg,
        }


@dataclass(frozen=True)
class ParkShiftParkResult:
    rank: int
    park_id: str
    park_name: str
    savant_code: str
    translated_hr: int
    projected_total_hr: int | None
    parkshift_score: float
    home_runs: tuple[ParkShiftHomeRunMarker, ...] = ()
    park_dependent_hr: int = 0
    borderline_hr: int = 0
    translated_hr_low: float | None = None
    translated_hr_high: float | None = None

    def to_dict(self) -> dict:
        return {
            "rank": self.rank,
            "park_id": self.park_id,
            "park_name": self.park_name,
            "savant_code": self.savant_code,
            "translated_hr": self.translated_hr,
            "projected_total_hr": self.projected_total_hr,
            "parkshift_score": self.parkshift_score,
            "park_dependent_hr": self.park_dependent_hr,
            "borderline_hr": self.borderline_hr,
            "translated_hr_low": self.translated_hr_low,
            "translated_hr_high": self.translated_hr_high,
            "home_runs": [marker.to_dict() for marker in self.home_runs],
        }


@dataclass(frozen=True)
class HomeParkIdentity:
    player_type: str
    player_id: str | None
    player_name: str | None
    season: int | None
    source_team: str
    source_teams: tuple[str, ...]
    source_park_id: str
    source_park_ids: tuple[str, ...]
    source_park_name: str
    source_park_names: tuple[str, ...]
    cat: str
    game_types: tuple[str, ...]
    home_relevant_batted_balls: int
    season_hr_total: int | None
    non_source_home_hr: int | None
    actual_home_hr: int
    source_park_hr: int
    source_park_matches_actual: bool
    park_average_hr: float
    help_hurt: float
    help_hurt_label: str
    skipped_missing_game: int
    skipped_game_type: int
    skipped_neutral_or_alt_site: int
    skipped_missing_game_pks: tuple[str, ...]
    skipped_game_type_pks: tuple[str, ...]
    skipped_neutral_or_alt_site_pks: tuple[str, ...]
    parks: tuple[ParkShiftParkResult, ...]
    park_order: tuple[str, ...] = ()
    home_balls: tuple[ParkShiftBall, ...] = ()
    no_doubt_hr: int = 0
    park_dependent_hr: int = 0
    dead_balls: int = 0
    source_team_inference: str = "explicit"
    help_hurt_low: float | None = None
    help_hurt_high: float | None = None
    source_park_hr_low: float | None = None
    source_park_hr_high: float | None = None
    bootstrap_resamples: int = 0
    bootstrap_confidence: float = 0.0

    @property
    def home_hr_candidate_batted_balls(self) -> int:
        return self.home_relevant_batted_balls

    @property
    def has_interval(self) -> bool:
        return self.help_hurt_low is not None and self.help_hurt_high is not None

    @property
    def help_hurt_is_significant(self) -> bool:
        """True when the park change interval excludes zero.

        A park change whose interval straddles zero is not distinguishable from
        a neutral park given how few balls the estimate rests on.
        """
        if not self.has_interval:
            return False
        return self.help_hurt_low > 0.0 or self.help_hurt_high < 0.0

    def park_index(self, park_id: str) -> int:
        try:
            return self.park_order.index(park_id)
        except ValueError:
            return -1

    def balls_clearing(self, park_id: str) -> tuple[ParkShiftBall, ...]:
        index = self.park_index(park_id)
        if index < 0:
            return ()
        return tuple(ball for ball in self.home_balls if ball.clears(index))

    def swing_balls(self, park_id: str, other_park_id: str) -> tuple[ParkShiftBall, ...]:
        """Balls whose outcome differs between two parks.

        These few balls are what an entire park-change number reduces to.
        """
        left = self.park_index(park_id)
        right = self.park_index(other_park_id)
        if left < 0 or right < 0:
            return ()
        return tuple(
            ball for ball in self.home_balls if ball.clears(left) != ball.clears(right)
        )

    @property
    def source_park_result(self) -> ParkShiftParkResult:
        if len(self.source_park_ids) != 1:
            raise ValueError("Multiple source parks are present.")
        for park in self.parks:
            if park.park_id == self.source_park_id:
                return park
        raise ValueError(f"Source park {self.source_park_id} missing from results.")

    @property
    def source_park_results(self) -> tuple[ParkShiftParkResult, ...]:
        by_park_id = {park.park_id: park for park in self.parks}
        return tuple(by_park_id[park_id] for park_id in self.source_park_ids)

    def top_parks(self, count: int = 5) -> tuple[ParkShiftParkResult, ...]:
        return self.parks[:count]

    def bottom_parks(self, count: int = 5) -> tuple[ParkShiftParkResult, ...]:
        if count <= 0:
            return ()
        return self.parks[-count:]

    def park(self, park_id: str) -> ParkShiftParkResult:
        for park in self.parks:
            if park.park_id == park_id:
                return park
        raise KeyError(park_id)

    def help_hurt_view(self) -> dict:
        return {
            "contract_version": IDENTITY_CONTRACT_VERSION,
            "player_type": self.player_type,
            "player_id": self.player_id,
            "player_name": self.player_name,
            "season": self.season,
            "source_team": self.source_team,
            "source_teams": list(self.source_teams),
            "source_park_id": self.source_park_id,
            "source_park_ids": list(self.source_park_ids),
            "source_park_name": self.source_park_name,
            "source_park_names": list(self.source_park_names),
            "home_hr_candidate_batted_balls": self.home_hr_candidate_batted_balls,
            "season_hr_total": self.season_hr_total,
            "non_source_home_hr": self.non_source_home_hr,
            "actual_home_hr": self.actual_home_hr,
            "source_park_hr": self.source_park_hr,
            "source_park_matches_actual": self.source_park_matches_actual,
            "park_average_hr": self.park_average_hr,
            "help_hurt": self.help_hurt,
            "help_hurt_label": self.help_hurt_label,
            "help_hurt_low": self.help_hurt_low,
            "help_hurt_high": self.help_hurt_high,
            "help_hurt_is_significant": self.help_hurt_is_significant,
            "bootstrap_resamples": self.bootstrap_resamples,
            "bootstrap_confidence": self.bootstrap_confidence,
            "no_doubt_hr": self.no_doubt_hr,
            "park_dependent_hr": self.park_dependent_hr,
        }

    def parkshift_score_view(self) -> dict:
        return {
            "contract_version": IDENTITY_CONTRACT_VERSION,
            "player_type": self.player_type,
            "player_id": self.player_id,
            "player_name": self.player_name,
            "season": self.season,
            "source_team": self.source_team,
            "source_teams": list(self.source_teams),
            "source_park_id": self.source_park_id,
            "source_park_ids": list(self.source_park_ids),
            "source_park_name": self.source_park_name,
            "source_park_names": list(self.source_park_names),
            "season_hr_total": self.season_hr_total,
            "non_source_home_hr": self.non_source_home_hr,
            "park_average_hr": self.park_average_hr,
            "parks": [park.to_dict() for park in self.parks],
        }

    def to_dataframe(self):
        import pandas as pd

        source_park_ids = set(self.source_park_ids)
        rows = []
        for park in self.parks:
            row = park.to_dict()
            row.pop("home_runs", None)
            row["is_source_park"] = park.park_id in source_park_ids
            row["projected_total_hr"] = park.projected_total_hr
            row["park_average_hr"] = self.park_average_hr
            row["season_hr_total"] = self.season_hr_total
            row["non_source_home_hr"] = self.non_source_home_hr
            row["source_team"] = self.source_team
            row["source_teams"] = ",".join(self.source_teams)
            row["player_type"] = self.player_type
            row["player_id"] = self.player_id
            row["player_name"] = self.player_name
            row["season"] = self.season
            rows.append(row)
        return pd.DataFrame(rows)

    def to_dict(self) -> dict:
        return {
            "contract_version": IDENTITY_CONTRACT_VERSION,
            "player_type": self.player_type,
            "player_id": self.player_id,
            "player_name": self.player_name,
            "season": self.season,
            "source_team": self.source_team,
            "source_teams": list(self.source_teams),
            "source_park_id": self.source_park_id,
            "source_park_ids": list(self.source_park_ids),
            "source_park_name": self.source_park_name,
            "source_park_names": list(self.source_park_names),
            "cat": self.cat,
            "game_types": list(self.game_types),
            "home_hr_candidate_batted_balls": self.home_hr_candidate_batted_balls,
            "season_hr_total": self.season_hr_total,
            "non_source_home_hr": self.non_source_home_hr,
            "actual_home_hr": self.actual_home_hr,
            "source_park_hr": self.source_park_hr,
            "source_park_matches_actual": self.source_park_matches_actual,
            "park_average_hr": self.park_average_hr,
            "help_hurt": self.help_hurt,
            "help_hurt_label": self.help_hurt_label,
            "skipped_missing_game": self.skipped_missing_game,
            "skipped_game_type": self.skipped_game_type,
            "skipped_neutral_or_alt_site": self.skipped_neutral_or_alt_site,
            "skipped_missing_game_pks": list(self.skipped_missing_game_pks),
            "skipped_game_type_pks": list(self.skipped_game_type_pks),
            "skipped_neutral_or_alt_site_pks": list(
                self.skipped_neutral_or_alt_site_pks
            ),
            "source_park_result": (
                self.source_park_result.to_dict()
                if len(self.source_park_ids) == 1
                else None
            ),
            "source_park_results": [
                park.to_dict() for park in self.source_park_results
            ],
            "parks": [park.to_dict() for park in self.parks],
            "park_order": list(self.park_order),
            "home_balls": [ball.to_dict() for ball in self.home_balls],
            "no_doubt_hr": self.no_doubt_hr,
            "park_dependent_hr": self.park_dependent_hr,
            "dead_balls": self.dead_balls,
            "source_team_inference": self.source_team_inference,
            "help_hurt_low": self.help_hurt_low,
            "help_hurt_high": self.help_hurt_high,
            "source_park_hr_low": self.source_park_hr_low,
            "source_park_hr_high": self.source_park_hr_high,
            "help_hurt_is_significant": self.help_hurt_is_significant,
            "bootstrap_resamples": self.bootstrap_resamples,
            "bootstrap_confidence": self.bootstrap_confidence,
        }


def load_identity_inputs(
    *,
    player: str | None = None,
    player_id: int | str | None = None,
    year: int,
    cat: str = "xhr",
    player_type: str = "Batter",
    leaderboard_rows: list[dict] | None = None,
    detail_rows: list[dict] | None = None,
    schedule: dict | None = None,
    use_cache: bool = True,
    need_leaderboard_team: bool = True,
) -> tuple[list[dict], dict[str, GameContext], str | None]:
    """Fetch the detail rows, schedule games, and leaderboard team for a player.

    Shared by Home-Park Identity and the team-fit projection so both read the
    same Savant payload and the same schedule.
    """
    player_type = normalize_player_type(player_type)
    leaderboard_team: str | None = None
    if detail_rows is None:
        resolved_player_id = str(player_id) if player_id is not None else None
        leaderboard = leaderboard_rows
        if resolved_player_id is None:
            if not player:
                raise ValueError("Either player, player_id, or detail_rows is required.")
            leaderboard = leaderboard or get_leaderboard(
                year=year,
                cat=cat,
                player_type=player_type,
                use_cache=use_cache,
            )
            player_row = find_player_row(leaderboard, player)
            resolved_player_id = str(player_row["player_id"])
            leaderboard_team = _optional_str(player_row.get("team_abbrev"))
        elif need_leaderboard_team:
            leaderboard = leaderboard or get_leaderboard(
                year=year,
                cat=cat,
                player_type=player_type,
                use_cache=use_cache,
            )
            try:
                player_row = find_player_row_by_id(leaderboard, resolved_player_id)
                leaderboard_team = _optional_str(player_row.get("team_abbrev"))
            except SavantHomeRunError:
                leaderboard_team = None
        detail_rows = get_details(
            player_id=resolved_player_id,
            year=year,
            cat=cat,
            player_type=player_type,
            use_cache=use_cache,
        )

    resolved_schedule = schedule or get_schedule(year, use_cache=use_cache)
    return detail_rows, game_context_by_pk(resolved_schedule), leaderboard_team


def resolve_player_teams(
    detail_rows: list[dict],
    games: dict[str, GameContext],
    *,
    source_team: str | None = None,
    source_teams: tuple[str, ...] | None = None,
    player_type: str = "Batter",
    game_types: tuple[str, ...] = ("R",),
    leaderboard_team: str | None = None,
    play_metadata_by_id: dict[str, dict] | None = None,
) -> tuple[tuple[str, ...], str]:
    """Resolve a player's club(s) using every strategy, best first."""
    allowed_game_types = tuple(game_type.upper() for game_type in game_types)
    try:
        return _resolve_source_teams(
            detail_rows,
            games,
            source_team=source_team,
            source_teams=source_teams,
            allowed_game_types=allowed_game_types,
            player_type=normalize_player_type(player_type),
            play_metadata_by_id=play_metadata_by_id,
        )
    except SourceTeamInferenceError:
        if not leaderboard_team:
            raise
        return (_normalize_team(leaderboard_team),), "leaderboard"


def get_home_park_identity(
    *,
    player: str | None = None,
    player_id: int | str | None = None,
    year: int,
    source_team: str | None = None,
    source_teams: tuple[str, ...] | None = None,
    cat: str = "xhr",
    player_type: str = "Batter",
    game_types: tuple[str, ...] = ("R",),
    leaderboard_rows: list[dict] | None = None,
    detail_rows: list[dict] | None = None,
    schedule: dict | None = None,
    use_cache: bool = True,
    require_home_rows: bool = True,
    enrich_play_metadata: bool = True,
) -> HomeParkIdentity:
    player_type = normalize_player_type(player_type)
    detail_rows, games, leaderboard_team = load_identity_inputs(
        player=player,
        player_id=player_id,
        year=year,
        cat=cat,
        player_type=player_type,
        leaderboard_rows=leaderboard_rows,
        detail_rows=detail_rows,
        schedule=schedule,
        use_cache=use_cache,
        need_leaderboard_team=source_team is None and source_teams is None,
    )
    play_metadata_by_id = (
        _safe_play_metadata(detail_rows, use_cache=use_cache)
        if enrich_play_metadata
        else {}
    )
    if source_team or source_teams is not None:
        return calculate_home_park_identity(
            detail_rows,
            games,
            source_team=source_team,
            source_teams=source_teams,
            cat=cat,
            player_type=player_type,
            game_types=game_types,
            require_home_rows=require_home_rows,
            play_metadata_by_id=play_metadata_by_id,
        )
    try:
        return calculate_home_park_identity(
            detail_rows,
            games,
            cat=cat,
            player_type=player_type,
            game_types=game_types,
            require_home_rows=require_home_rows,
            play_metadata_by_id=play_metadata_by_id,
        )
    except SourceTeamInferenceError:
        if not leaderboard_team:
            raise
        # Last resort. The leaderboard reports one team for the whole season, so
        # this picks the wrong park for anyone traded mid-season. Flag it in the
        # payload rather than presenting it as a confident answer.
        return calculate_home_park_identity(
            detail_rows,
            games,
            source_team=leaderboard_team,
            cat=cat,
            player_type=player_type,
            game_types=game_types,
            require_home_rows=require_home_rows,
            play_metadata_by_id=play_metadata_by_id,
            inference_strategy_override="leaderboard",
        )


def calculate_home_park_identity(
    detail_rows: list[dict],
    games: dict[str, GameContext],
    *,
    source_team: str | None = None,
    source_teams: tuple[str, ...] | None = None,
    cat: str = "xhr",
    player_type: str = "Batter",
    game_types: tuple[str, ...] = ("R",),
    require_home_rows: bool = True,
    play_metadata_by_id: dict[str, dict] | None = None,
    bootstrap_resamples: int = DEFAULT_RESAMPLES,
    inference_strategy_override: str | None = None,
) -> HomeParkIdentity:
    player_type = normalize_player_type(player_type)
    if require_home_rows and not detail_rows:
        raise NoDetailRowsError(
            "No Savant Home Run Tracker detail rows found. "
            "Check the player, year, and cat mode, or pass a details JSON file "
            "that contains at least one row."
        )

    allowed_game_types = tuple(game_type.upper() for game_type in game_types)
    teams, inference_strategy = _resolve_source_teams(
        detail_rows,
        games,
        source_team=source_team,
        source_teams=source_teams,
        allowed_game_types=allowed_game_types,
        player_type=player_type,
        play_metadata_by_id=play_metadata_by_id,
    )
    if inference_strategy_override:
        inference_strategy = inference_strategy_override
    unknown_teams = [team for team in teams if team not in TEAM_HOME_PARK_ID]
    if unknown_teams:
        raise ValueError(
            f"Unknown source team: {', '.join(unknown_teams)}. "
            "Use MLB abbreviations such as NYY, LAD, MIA, or AZ."
        )

    source_park_ids = tuple(TEAM_HOME_PARK_ID[team] for team in teams)
    source_savant_codes = {
        team: PARK_ID_TO_SAVANT_CODE[TEAM_HOME_PARK_ID[team]] for team in teams
    }
    parks = load_parks()
    totals = {park_id: 0 for park_id in parks}
    home_runs_by_park: dict[str, list[ParkShiftHomeRunMarker]] = {
        park_id: [] for park_id in parks
    }
    park_order = tuple(SAVANT_PARK_CODES.values())
    park_dependent_by_park = {park_id: 0 for park_id in parks}
    borderline_by_park = {park_id: 0 for park_id in parks}
    home_balls: list[ParkShiftBall] = []
    flag_matrix: list[list[int]] = []
    source_flags: list[int] = []
    no_doubt_hr = 0
    park_dependent_hr = 0
    dead_balls = 0
    season_hr_total = 0
    actual_home_hr = 0
    source_park_hr = 0
    home_rows = 0
    skipped_missing_game = 0
    skipped_game_type = 0
    skipped_neutral_or_alt_site = 0
    skipped_missing_game_pks: list[str] = []
    skipped_game_type_pks: list[str] = []
    skipped_neutral_or_alt_site_pks: list[str] = []

    for row in detail_rows:
        game_pk = str(row["game_pk"])
        game = games.get(game_pk)
        if game is None:
            skipped_missing_game += 1
            skipped_missing_game_pks.append(game_pk)
            continue
        if allowed_game_types and game.game_type.upper() not in allowed_game_types:
            skipped_game_type += 1
            skipped_game_type_pks.append(game_pk)
            continue
        season_hr_total += int(row.get("result") == "home_run")
        row_team = _team_for_row(row, player_type, play_metadata_by_id or {})
        if row_team is not None and row_team != game.home_team:
            continue
        if game.home_team not in teams:
            continue
        source_savant_code = source_savant_codes[game.home_team]
        if game.savant_park_code != source_savant_code:
            skipped_neutral_or_alt_site += 1
            skipped_neutral_or_alt_site_pks.append(game_pk)
            continue

        home_rows += 1
        actual_home_hr += int(row.get("result") == "home_run")
        source_flag = int(row.get(source_savant_code) or 0)
        source_park_hr += source_flag

        # Count the parks this ball clears before building markers, so every
        # marker can carry the ball's park count. That count is what separates
        # a no-doubt homer from one that only leaves in a handful of parks.
        row_flags = [int(row.get(code) or 0) for code in SAVANT_PARK_CODES]
        ball_park_count = sum(row_flags)
        if ball_park_count == NO_DOUBT_PARK_COUNT:
            no_doubt_hr += 1
        elif ball_park_count == 0:
            dead_balls += 1
        else:
            park_dependent_hr += 1

        ball_source_park_id = TEAM_HOME_PARK_ID[game.home_team]
        metadata = (play_metadata_by_id or {}).get(str(row.get("play_id")))
        home_balls.append(
            _ball_sample(
                row,
                source_park_id=ball_source_park_id,
                park_flags="".join(str(flag) for flag in row_flags),
                park_count=ball_park_count,
                metadata=metadata,
            )
        )
        flag_matrix.append(row_flags)
        source_flags.append(source_flag)

        for index, (savant_code, park_id) in enumerate(SAVANT_PARK_CODES.items()):
            clears_park = row_flags[index]
            totals[park_id] += clears_park
            if clears_park:
                if ball_park_count < NO_DOUBT_PARK_COUNT:
                    park_dependent_by_park[park_id] += 1
                if ball_park_count <= BORDERLINE_PARK_COUNT:
                    borderline_by_park[park_id] += 1
                home_runs_by_park[park_id].append(
                    _home_run_marker(
                        row,
                        game=game,
                        source_park_id=ball_source_park_id,
                        source_park_name=parks[ball_source_park_id].name,
                        metadata=metadata,
                        park_count=ball_park_count,
                    )
                )

    if require_home_rows and home_rows == 0:
        player_name = _player_name_from_row(detail_rows[0], player_type) if detail_rows else "Unknown"
        source_label = "source team" if len(teams) == 1 else "source teams"
        raise NoHomeRowsError(
            f"No home HR-candidate batted balls found for {player_name} "
            f"with {source_label} {', '.join(teams)} "
            f"and game types {', '.join(allowed_game_types)}. "
            "Check that the source team matches the player's team for that "
            "season, or use source_teams/--source-teams for traded players."
        )

    if not totals:
        park_average_hr = 0.0
    else:
        park_average_hr = sum(totals.values()) / len(totals)
    help_hurt = source_park_hr - park_average_hr
    non_source_home_hr = season_hr_total - actual_home_hr

    if player_type == "Pitcher":
        ranked = sorted(
            totals.items(),
            key=lambda item: (
                item[1] - park_average_hr,
                item[1],
                parks[item[0]].name,
            ),
        )
    else:
        ranked = sorted(
            totals.items(),
            key=lambda item: (
                -(item[1] - park_average_hr),
                -item[1],
                parks[item[0]].name,
            ),
        )
    bootstrap = bootstrap_park_totals(
        flag_matrix,
        source_flags,
        list(park_order),
        resamples=bootstrap_resamples,
    )
    park_results = tuple(
        ParkShiftParkResult(
            rank=index,
            park_id=park_id,
            park_name=parks[park_id].name,
            savant_code=PARK_ID_TO_SAVANT_CODE[park_id],
            translated_hr=translated_hr,
            projected_total_hr=non_source_home_hr + translated_hr,
            parkshift_score=translated_hr - park_average_hr,
            home_runs=tuple(home_runs_by_park[park_id]),
            park_dependent_hr=park_dependent_by_park[park_id],
            borderline_hr=borderline_by_park[park_id],
            translated_hr_low=(
                bootstrap.translated_hr[park_id].low
                if park_id in bootstrap.translated_hr
                else None
            ),
            translated_hr_high=(
                bootstrap.translated_hr[park_id].high
                if park_id in bootstrap.translated_hr
                else None
            ),
        )
        for index, (park_id, translated_hr) in enumerate(ranked, start=1)
    )

    first_row = detail_rows[0] if detail_rows else {}
    source_park_names = tuple(parks[park_id].name for park_id in source_park_ids)
    return HomeParkIdentity(
        player_type=player_type,
        player_id=_player_id_from_row(first_row, player_type),
        player_name=_player_name_from_row(first_row, player_type),
        season=_optional_int(first_row.get("year")),
        source_team=",".join(teams),
        source_teams=teams,
        source_park_id=source_park_ids[0] if len(source_park_ids) == 1 else "multiple",
        source_park_ids=source_park_ids,
        source_park_name=source_park_names[0]
        if len(source_park_names) == 1
        else "Multiple source parks",
        source_park_names=source_park_names,
        cat=cat,
        game_types=allowed_game_types,
        home_relevant_batted_balls=home_rows,
        season_hr_total=season_hr_total,
        non_source_home_hr=non_source_home_hr,
        actual_home_hr=actual_home_hr,
        source_park_hr=source_park_hr,
        source_park_matches_actual=source_park_hr == actual_home_hr,
        park_average_hr=park_average_hr,
        help_hurt=help_hurt,
        help_hurt_label=park_effect_label(help_hurt, player_type),
        skipped_missing_game=skipped_missing_game,
        skipped_game_type=skipped_game_type,
        skipped_neutral_or_alt_site=skipped_neutral_or_alt_site,
        skipped_missing_game_pks=tuple(skipped_missing_game_pks),
        skipped_game_type_pks=tuple(skipped_game_type_pks),
        skipped_neutral_or_alt_site_pks=tuple(skipped_neutral_or_alt_site_pks),
        parks=park_results,
        park_order=park_order,
        home_balls=tuple(home_balls),
        no_doubt_hr=no_doubt_hr,
        park_dependent_hr=park_dependent_hr,
        dead_balls=dead_balls,
        source_team_inference=inference_strategy,
        help_hurt_low=bootstrap.help_hurt.low if bootstrap.help_hurt else None,
        help_hurt_high=bootstrap.help_hurt.high if bootstrap.help_hurt else None,
        source_park_hr_low=(
            bootstrap.source_park_hr.low if bootstrap.source_park_hr else None
        ),
        source_park_hr_high=(
            bootstrap.source_park_hr.high if bootstrap.source_park_hr else None
        ),
        bootstrap_resamples=bootstrap.resamples,
        bootstrap_confidence=bootstrap.confidence if bootstrap.resamples else 0.0,
    )


def help_hurt_label(value: float) -> str:
    if value >= 3.0:
        return "Strong Help"
    if value >= 1.0:
        return "Help"
    if value <= -3.0:
        return "Strong Hurt"
    if value <= -1.0:
        return "Hurt"
    return "Neutral"


def park_effect_label(value: float, player_type: str) -> str:
    if normalize_player_type(player_type) != "Pitcher":
        return help_hurt_label(value)
    if value >= 3.0:
        return "Strong Added"
    if value >= 1.0:
        return "Added"
    if value <= -3.0:
        return "Strong Saved"
    if value <= -1.0:
        return "Saved"
    return "Neutral"


def normalize_player_type(player_type: str | None) -> str:
    normalized = str(player_type or "Batter").strip().lower()
    if normalized in {"pitcher", "pitchers", "p"}:
        return "Pitcher"
    return "Batter"


def _normalize_team(team: str) -> str:
    normalized = team.upper()
    if normalized == "ARI":
        return "AZ"
    if normalized == "ATH":
        return "OAK"
    return normalized


def _normalize_source_teams(
    *, source_team: str | None, source_teams: tuple[str, ...] | None
) -> tuple[str, ...]:
    if source_team and source_teams:
        raise ValueError("Pass source_team or source_teams, not both.")
    raw_teams = source_teams if source_teams is not None else (source_team,)
    teams = tuple(_normalize_team(team) for team in raw_teams if team)
    if not teams:
        raise ValueError("At least one source team is required.")
    return tuple(dict.fromkeys(teams))


def _resolve_source_teams(
    detail_rows: list[dict],
    games: dict[str, GameContext],
    *,
    source_team: str | None,
    source_teams: tuple[str, ...] | None,
    allowed_game_types: tuple[str, ...],
    player_type: str,
    play_metadata_by_id: dict[str, dict] | None = None,
) -> tuple[tuple[str, ...], str]:
    """Resolve the player's home-park team(s) and report how it was determined."""
    if source_team or source_teams is not None:
        return (
            _normalize_source_teams(
                source_team=source_team,
                source_teams=source_teams,
            ),
            "explicit",
        )

    inferred = _infer_source_teams(
        detail_rows,
        games,
        allowed_game_types=allowed_game_types,
        player_type=player_type,
        play_metadata_by_id=play_metadata_by_id,
    )
    if inferred:
        return inferred, "detail_rows"

    from_schedule = infer_teams_from_schedule(
        detail_rows,
        games,
        allowed_game_types=allowed_game_types,
    )
    if from_schedule:
        return from_schedule, "schedule"

    raise SourceTeamInferenceError(
        "Could not infer source team from Savant detail rows or the schedule. "
        "Detail rows must include player-team fields, game feed metadata, or "
        "enough games to identify the player's club from home/away matchups. "
        "Known fields include "
        f"{', '.join(dict.fromkeys((*DETAIL_ROW_TEAM_FIELDS, *PITCHER_DETAIL_ROW_TEAM_FIELDS)))}. "
        "Pass --source-team for one home-team slice or --source-teams to combine "
        "multiple home-team slices."
    )


def infer_teams_from_schedule(
    detail_rows: list[dict],
    games: dict[str, GameContext],
    *,
    allowed_game_types: tuple[str, ...] = ("R",),
) -> tuple[str, ...]:
    """Infer the player's home-park team(s) from schedule matchups alone.

    Savant's live detail rows do not carry a player-team field, and the previous
    fallback simply trusted the season leaderboard team. That silently picks the
    wrong park for anyone traded mid-season.

    Every game the player appears in has exactly two clubs, and the player was on
    one of them. A club that appears in *all* of a player's games is the only
    club he can have played for. Traded players resolve to a small set of clubs
    that together cover every game, so this greedily picks the club covering the
    most remaining games until every game is accounted for.

    Returns only the teams the player actually had home games with, ordered by
    first appearance, since those are the ones that contribute a source park.
    """
    appearances: list[tuple[str, str, GameContext]] = []
    seen_game_pks: set[str] = set()
    for index, row in enumerate(detail_rows):
        game_pk = str(row.get("game_pk") or "")
        game = games.get(game_pk)
        if game is None:
            continue
        if allowed_game_types and game.game_type.upper() not in allowed_game_types:
            continue
        if game_pk in seen_game_pks:
            continue
        seen_game_pks.add(game_pk)
        appearances.append((_optional_str(row.get("game_date")) or "", f"{index:06d}", game))

    if not appearances:
        return ()

    remaining = list(appearances)
    covering_teams: list[str] = []
    # Cap the number of clubs. A player with more than a few mid-season moves is
    # past the point where this inference is trustworthy, and guessing there is
    # worse than asking the caller for an explicit team.
    while remaining and len(covering_teams) < 4:
        game_sets: dict[str, set[str]] = {}
        for _, _, game in remaining:
            for team in (game.home_team, game.away_team):
                if team in TEAM_HOME_PARK_ID:
                    game_sets.setdefault(team, set()).add(game.game_pk)
        if not game_sets:
            return ()

        best_count = max(len(games_for) for games_for in game_sets.values())
        leaders = sorted(
            team for team, games_for in game_sets.items() if len(games_for) == best_count
        )
        if len(leaders) > 1 and not _leaders_are_disjoint(leaders, game_sets):
            # The tied clubs share games, so these matchups cannot say which one
            # the player was on. A traded player's clubs never share a game, so
            # that case stays resolvable while a genuine coin flip does not.
            return ()

        best_team = leaders[0]
        covering_teams.append(best_team)
        covered = game_sets[best_team]
        remaining = [item for item in remaining if item[2].game_pk not in covered]

    if remaining:
        return ()

    home_teams: dict[str, tuple[str, str]] = {}
    for date, order, game in appearances:
        if game.home_team not in covering_teams:
            continue
        source_park_id = TEAM_HOME_PARK_ID.get(game.home_team)
        if source_park_id is None:
            continue
        if game.savant_park_code != PARK_ID_TO_SAVANT_CODE[source_park_id]:
            continue
        home_teams.setdefault(game.home_team, (date, order))

    return tuple(
        team for team, _ in sorted(home_teams.items(), key=lambda item: (item[1], item[0]))
    )


def _infer_source_teams(
    detail_rows: list[dict],
    games: dict[str, GameContext],
    *,
    allowed_game_types: tuple[str, ...],
    player_type: str,
    play_metadata_by_id: dict[str, dict] | None = None,
) -> tuple[str, ...]:
    inferred: dict[str, tuple[str, int]] = {}
    play_metadata_by_id = play_metadata_by_id or {}
    for index, row in enumerate(detail_rows):
        team = _team_for_row(row, player_type, play_metadata_by_id)
        if team is None or team not in TEAM_HOME_PARK_ID:
            continue
        game = games.get(str(row.get("game_pk")))
        if game is None:
            continue
        if allowed_game_types and game.game_type.upper() not in allowed_game_types:
            continue
        if game.home_team != team:
            continue
        source_park_id = TEAM_HOME_PARK_ID[team]
        if game.savant_park_code != PARK_ID_TO_SAVANT_CODE[source_park_id]:
            continue
        inferred.setdefault(team, (_optional_str(row.get("game_date")) or "", index))
    return tuple(
        team
        for team, _ in sorted(
            inferred.items(),
            key=lambda item: (item[1][0], item[1][1], item[0]),
        )
    )


def _leaders_are_disjoint(leaders: list[str], game_sets: dict[str, set[str]]) -> bool:
    """True when no two tied clubs appear in the same game.

    Tied clubs that share games are opponents, and nothing in the schedule says
    which side the player was on. Tied clubs with no game in common are the
    signature of a mid-season trade, where both clubs are part of the answer.
    """
    for index, team in enumerate(leaders):
        for other in leaders[index + 1 :]:
            if game_sets[team] & game_sets[other]:
                return False
    return True


def _team_for_row(
    row: dict, player_type: str, play_metadata_by_id: dict[str, dict]
) -> str | None:
    team = _team_from_detail_row(row, player_type)
    if team is not None:
        return team
    return _team_from_play_metadata(row, player_type, play_metadata_by_id)


def _team_from_detail_row(row: dict, player_type: str) -> str | None:
    fields = (
        PITCHER_DETAIL_ROW_TEAM_FIELDS
        if normalize_player_type(player_type) == "Pitcher"
        else DETAIL_ROW_TEAM_FIELDS
    )
    for field in fields:
        value = row.get(field)
        if value not in (None, ""):
            return _normalize_team(str(value))
    return None


def _team_from_play_metadata(
    row: dict, player_type: str, play_metadata_by_id: dict[str, dict]
) -> str | None:
    play_id = row.get("play_id")
    if play_id in (None, ""):
        return None
    metadata = play_metadata_by_id.get(str(play_id)) or {}
    key = "pitching_team" if normalize_player_type(player_type) == "Pitcher" else "batting_team"
    team = metadata.get(key)
    if team in (None, ""):
        return None
    return _normalize_team(str(team))


def _player_id_from_row(row: dict, player_type: str) -> str | None:
    field = "pitcher_id" if normalize_player_type(player_type) == "Pitcher" else "batter_id"
    return _optional_str(row.get(field))


def _player_name_from_row(row: dict, player_type: str) -> str | None:
    field = "pitcher_name" if normalize_player_type(player_type) == "Pitcher" else "batter_name"
    return _optional_str(row.get(field))


def _ball_sample(
    row: dict,
    *,
    source_park_id: str,
    park_flags: str,
    park_count: int,
    metadata: dict | None = None,
) -> ParkShiftBall:
    metadata = metadata or {}
    return ParkShiftBall(
        play_id=_optional_str(row.get("play_id")),
        game_pk=str(row.get("game_pk")),
        game_date=_optional_str(row.get("game_date")),
        result=_optional_str(row.get("result")),
        source_park_id=source_park_id,
        park_flags=park_flags,
        park_count=park_count,
        distance_ft=_optional_int(row.get("hr_distance"))
        or _optional_int(metadata.get("distance_ft")),
        launch_angle=_optional_int(row.get("launch_angle"))
        or _optional_int(metadata.get("launch_angle")),
        exit_velocity=_optional_float(row.get("exit_velocity"))
        or _optional_float(metadata.get("exit_velocity")),
        spray_angle_deg=_optional_float(metadata.get("spray_angle_deg")),
    )


def _home_run_marker(
    row: dict,
    *,
    game: GameContext,
    source_park_id: str,
    source_park_name: str,
    metadata: dict | None = None,
    park_count: int | None = None,
) -> ParkShiftHomeRunMarker:
    metadata = metadata or {}
    spray_angle = _optional_float(metadata.get("spray_angle_deg"))
    coord_x = _optional_float(metadata.get("coord_x"))
    coord_y = _optional_float(metadata.get("coord_y"))
    return ParkShiftHomeRunMarker(
        play_id=_optional_str(row.get("play_id")),
        game_pk=str(row.get("game_pk")),
        game_date=_optional_str(row.get("game_date")),
        result=_optional_str(row.get("result")),
        source_park_id=source_park_id,
        source_park_name=source_park_name or game.venue_name,
        distance_ft=_optional_int(row.get("hr_distance"))
        or _optional_int(metadata.get("distance_ft")),
        launch_angle=_optional_int(row.get("launch_angle"))
        or _optional_int(metadata.get("launch_angle")),
        exit_velocity=_optional_float(row.get("exit_velocity"))
        or _optional_float(metadata.get("exit_velocity")),
        spray_angle_deg=spray_angle,
        coord_x=coord_x,
        coord_y=coord_y,
        coordinate_source="mlb_statsapi" if spray_angle is not None else None,
        park_count=park_count,
    )


def _safe_play_metadata(detail_rows: list[dict], *, use_cache: bool) -> dict[str, dict]:
    game_pks = [
        str(row.get("game_pk"))
        for row in detail_rows
        if row.get("game_pk") and row.get("play_id")
    ]
    if not game_pks:
        return {}
    try:
        return get_play_metadata_by_id(game_pks, use_cache=use_cache)
    except Exception:
        return {}


def _optional_str(value: object) -> str | None:
    if value in (None, ""):
        return None
    return str(value)


def _optional_int(value: object) -> int | None:
    if value in (None, ""):
        return None
    return int(value)


def _optional_float(value: object) -> float | None:
    if value in (None, ""):
        return None
    return float(value)
