"""Project a player's season onto a different club's schedule.

Home-Park Identity answers "which park fits this player's home batted balls."
The question people actually ask about a trade or a signing is bigger than that:
moving clubs changes the road slate too. A Yankee who signs with Boston does not
just swap Yankee Stadium for Fenway; he also stops playing 81 games at Yankee
Stadium and starts visiting it thirteen times a year.

Savant's detail rows carry a 0/1 flag for all 30 parks on *every* HR-candidate
ball, home and away. Home-Park Identity only consumes the home half. This module
uses both halves plus the destination club's real venue distribution from the
MLB schedule.

The model:

- Home balls are re-scored against the destination club's home park. A club
  plays its whole home schedule in one venue, so this is a direct substitution.
- Road balls are re-scored against the destination club's actual road venue
  distribution for that season, weighted by how many games the club plays at
  each venue. A ball's road contribution is its probability-weighted average
  across the venues the destination club actually visits.

Road balls therefore produce a fractional expectation rather than a whole
number, which is honest: we know how often the club visits Coors, not which of
this player's specific balls would have landed there.
"""

from __future__ import annotations

from dataclasses import dataclass

from parkshift.mlb import TEAM_HOME_PARK_ID
from parkshift.parks import load_parks
from parkshift.savant_hr import SAVANT_PARK_CODES
from parkshift.schedule import GameContext


PARK_ID_TO_SAVANT_CODE = {park_id: code for code, park_id in SAVANT_PARK_CODES.items()}
TEAM_FIT_CONTRACT_VERSION = "1.0"

# Canonical abbreviation for clubs that ParkShift maps under more than one code.
TEAM_ALIASES = {"ARI": "AZ", "ATH": "OAK"}
DESTINATION_TEAMS = tuple(
    sorted({TEAM_ALIASES.get(team, team) for team in TEAM_HOME_PARK_ID})
)


class TeamFitError(ValueError):
    pass


@dataclass(frozen=True)
class TeamFitProjection:
    team: str
    park_id: str
    park_name: str
    is_current_team: bool
    home_balls: int
    road_balls: int
    projected_home_hr: float
    projected_road_hr: float
    projected_total_hr: float
    actual_total_hr: int
    delta_vs_actual: float
    home_venue_games: int
    road_venue_games: int

    def to_dict(self) -> dict:
        return {
            "team": self.team,
            "park_id": self.park_id,
            "park_name": self.park_name,
            "is_current_team": self.is_current_team,
            "home_balls": self.home_balls,
            "road_balls": self.road_balls,
            "projected_home_hr": round(self.projected_home_hr, 2),
            "projected_road_hr": round(self.projected_road_hr, 2),
            "projected_total_hr": round(self.projected_total_hr, 2),
            "actual_total_hr": self.actual_total_hr,
            "delta_vs_actual": round(self.delta_vs_actual, 2),
            "home_venue_games": self.home_venue_games,
            "road_venue_games": self.road_venue_games,
        }


@dataclass(frozen=True)
class TeamFitReport:
    contract_version: str
    player_type: str
    player_id: str | None
    player_name: str | None
    season: int | None
    cat: str
    game_types: tuple[str, ...]
    current_teams: tuple[str, ...]
    actual_total_hr: int
    home_balls: int
    road_balls: int
    unmapped_road_balls: int
    projections: tuple[TeamFitProjection, ...]

    @property
    def best(self) -> TeamFitProjection | None:
        return self.projections[0] if self.projections else None

    def team(self, team: str) -> TeamFitProjection:
        normalized = normalize_team(team)
        for projection in self.projections:
            if projection.team == normalized:
                return projection
        raise KeyError(team)

    def to_dict(self) -> dict:
        return {
            "contract_version": self.contract_version,
            "player_type": self.player_type,
            "player_id": self.player_id,
            "player_name": self.player_name,
            "season": self.season,
            "cat": self.cat,
            "game_types": list(self.game_types),
            "current_teams": list(self.current_teams),
            "actual_total_hr": self.actual_total_hr,
            "home_balls": self.home_balls,
            "road_balls": self.road_balls,
            "unmapped_road_balls": self.unmapped_road_balls,
            "projections": [projection.to_dict() for projection in self.projections],
        }


def normalize_team(team: str) -> str:
    normalized = str(team or "").strip().upper()
    return TEAM_ALIASES.get(normalized, normalized)


def get_team_fit(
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
    destinations: tuple[str, ...] | None = None,
    use_cache: bool = True,
) -> TeamFitReport:
    """Fetch a player's season and project it onto every club's schedule."""
    from parkshift.identity import (
        load_identity_inputs,
        normalize_player_type,
        resolve_player_teams,
    )

    player_type = normalize_player_type(player_type)
    rows, games, leaderboard_team = load_identity_inputs(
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
    current_teams, _ = resolve_player_teams(
        rows,
        games,
        source_team=source_team,
        source_teams=source_teams,
        player_type=player_type,
        game_types=game_types,
        leaderboard_team=leaderboard_team,
    )
    return project_team_fit(
        rows,
        games,
        current_teams=current_teams,
        player_type=player_type,
        cat=cat,
        game_types=game_types,
        destinations=destinations,
    )


def team_venue_distribution(
    games: dict[str, GameContext],
    team: str,
    *,
    game_types: tuple[str, ...] = ("R",),
) -> tuple[dict[str, int], int]:
    """Count a club's road games at each park, and its home game count.

    Neutral and alternate sites (London, Mexico City, spring venues) have no
    Savant park flag, so they are left out of the weighting rather than being
    silently folded into some other park.
    """
    normalized = normalize_team(team)
    allowed = tuple(game_type.upper() for game_type in game_types)
    road_games: dict[str, int] = {}
    home_games = 0
    for game in games.values():
        if allowed and game.game_type.upper() not in allowed:
            continue
        if normalize_team(game.home_team) == normalized:
            if game.savant_park_code == PARK_ID_TO_SAVANT_CODE.get(
                TEAM_HOME_PARK_ID.get(normalized, "")
            ):
                home_games += 1
            continue
        if normalize_team(game.away_team) != normalized:
            continue
        if not game.savant_park_code:
            continue
        park_id = SAVANT_PARK_CODES.get(game.savant_park_code)
        if not park_id:
            continue
        road_games[park_id] = road_games.get(park_id, 0) + 1
    return road_games, home_games


def project_team_fit(
    detail_rows: list[dict],
    games: dict[str, GameContext],
    *,
    current_teams: tuple[str, ...],
    player_type: str = "Batter",
    cat: str = "xhr",
    game_types: tuple[str, ...] = ("R",),
    destinations: tuple[str, ...] | None = None,
) -> TeamFitReport:
    """Project the player's season onto every destination club's schedule."""
    from parkshift.identity import (
        _optional_int,
        _optional_str,
        _player_id_from_row,
        _player_name_from_row,
        normalize_player_type,
    )

    player_type = normalize_player_type(player_type)
    allowed = tuple(game_type.upper() for game_type in game_types)
    current = tuple(dict.fromkeys(normalize_team(team) for team in current_teams if team))
    if not current:
        raise TeamFitError("At least one current team is required to project team fit.")

    park_order = tuple(SAVANT_PARK_CODES.values())
    home_flag_rows: list[list[int]] = []
    road_flag_rows: list[list[int]] = []
    actual_total_hr = 0
    unmapped_road_balls = 0

    for row in detail_rows:
        game = games.get(str(row.get("game_pk") or ""))
        if game is None:
            continue
        if allowed and game.game_type.upper() not in allowed:
            continue
        actual_total_hr += int(row.get("result") == "home_run")
        if not game.savant_park_code:
            # Neutral site: it belongs to neither the home nor the road slate of
            # any club's normal schedule.
            unmapped_road_balls += 1
            continue
        flags = [int(row.get(code) or 0) for code in SAVANT_PARK_CODES]
        if normalize_team(game.home_team) in current:
            home_flag_rows.append(flags)
        else:
            road_flag_rows.append(flags)

    if not home_flag_rows and not road_flag_rows:
        raise TeamFitError(
            "No batted balls matched the schedule for the requested game types, "
            "so there is nothing to project onto another club."
        )

    parks = load_parks()
    park_index = {park_id: index for index, park_id in enumerate(park_order)}
    targets = destinations or DESTINATION_TEAMS
    projections: list[TeamFitProjection] = []

    for team in targets:
        normalized = normalize_team(team)
        park_id = TEAM_HOME_PARK_ID.get(normalized)
        if park_id is None or park_id not in park_index:
            continue
        road_games, home_games = team_venue_distribution(
            games, normalized, game_types=game_types
        )
        road_total = sum(road_games.values())

        home_index = park_index[park_id]
        projected_home = float(sum(flags[home_index] for flags in home_flag_rows))

        if road_total:
            weights = [0.0] * len(park_order)
            for road_park_id, count in road_games.items():
                index = park_index.get(road_park_id)
                if index is not None:
                    weights[index] = count / road_total
            projected_road = sum(
                sum(flag * weight for flag, weight in zip(flags, weights))
                for flags in road_flag_rows
            )
        else:
            projected_road = 0.0

        projected_total = projected_home + projected_road
        projections.append(
            TeamFitProjection(
                team=normalized,
                park_id=park_id,
                park_name=parks[park_id].name,
                is_current_team=normalized in current,
                home_balls=len(home_flag_rows),
                road_balls=len(road_flag_rows),
                projected_home_hr=projected_home,
                projected_road_hr=projected_road,
                projected_total_hr=projected_total,
                actual_total_hr=actual_total_hr,
                delta_vs_actual=projected_total - actual_total_hr,
                home_venue_games=home_games,
                road_venue_games=road_total,
            )
        )

    # A pitcher wants the club whose schedule yields the fewest home runs
    # allowed, so the better fit is the smaller projection.
    reverse = player_type != "Pitcher"
    projections.sort(
        key=lambda projection: (
            -projection.projected_total_hr if reverse else projection.projected_total_hr,
            projection.park_name,
        )
    )

    first_row = detail_rows[0] if detail_rows else {}
    return TeamFitReport(
        contract_version=TEAM_FIT_CONTRACT_VERSION,
        player_type=player_type,
        player_id=_player_id_from_row(first_row, player_type),
        player_name=_player_name_from_row(first_row, player_type),
        season=_optional_int(first_row.get("year")),
        cat=cat,
        game_types=allowed,
        current_teams=current,
        actual_total_hr=actual_total_hr,
        home_balls=len(home_flag_rows),
        road_balls=len(road_flag_rows),
        unmapped_road_balls=unmapped_road_balls,
        projections=tuple(projections),
    )
