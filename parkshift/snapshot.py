"""Pin a season's upstream data to disk so ParkShift can run without the network.

Savant's Home Run Tracker detail endpoint is undocumented and unversioned. It is
used by Savant's own page JavaScript, which means it can change shape or start
refusing traffic without notice, and every ParkShift number depends on it.

A snapshot is a directory holding the leaderboard rows, the MLB schedule, and
per-player detail rows for one season, plus a manifest describing what was
captured and when. Once written, a snapshot makes runs reproducible: the same
snapshot always produces the same identity, regardless of what upstream does
later. It also backs the static site build, which needs to precompute many
players without hammering the live endpoint.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from parkshift.cache import write_json
from parkshift.savant_hr import get_details, get_leaderboard
from parkshift.schedule import get_schedule


SNAPSHOT_FORMAT_VERSION = "1.0"
MANIFEST_NAME = "manifest.json"
LEADERBOARD_NAME = "leaderboard.json"
SCHEDULE_NAME = "schedule.json"
DETAILS_DIR = "details"


class SnapshotError(ValueError):
    pass


@dataclass(frozen=True)
class SnapshotManifest:
    format_version: str
    year: int
    cat: str
    player_type: str
    created_at: str
    leaderboard_rows: int
    detail_players: int
    detail_rows: int
    failed_players: tuple[str, ...]

    def to_dict(self) -> dict:
        return {
            "format_version": self.format_version,
            "year": self.year,
            "cat": self.cat,
            "player_type": self.player_type,
            "created_at": self.created_at,
            "leaderboard_rows": self.leaderboard_rows,
            "detail_players": self.detail_players,
            "detail_rows": self.detail_rows,
            "failed_players": list(self.failed_players),
        }

    @classmethod
    def from_dict(cls, data: dict) -> SnapshotManifest:
        return cls(
            format_version=str(data.get("format_version", "")),
            year=int(data.get("year", 0)),
            cat=str(data.get("cat", "")),
            player_type=str(data.get("player_type", "")),
            created_at=str(data.get("created_at", "")),
            leaderboard_rows=int(data.get("leaderboard_rows", 0)),
            detail_players=int(data.get("detail_players", 0)),
            detail_rows=int(data.get("detail_rows", 0)),
            failed_players=tuple(str(item) for item in data.get("failed_players", [])),
        )


@dataclass(frozen=True)
class Snapshot:
    """A pinned season bundle read from disk. No network access."""

    root: Path
    manifest: SnapshotManifest

    @property
    def year(self) -> int:
        return self.manifest.year

    def leaderboard(self) -> list[dict]:
        return json.loads((self.root / LEADERBOARD_NAME).read_text())

    def schedule(self) -> dict:
        return json.loads((self.root / SCHEDULE_NAME).read_text())

    def details_path(self, player_id: int | str) -> Path:
        return self.root / DETAILS_DIR / f"{player_id}.json"

    def has_details(self, player_id: int | str) -> bool:
        return self.details_path(player_id).exists()

    def details(self, player_id: int | str) -> list[dict]:
        path = self.details_path(player_id)
        if not path.exists():
            raise SnapshotError(
                f"Snapshot {self.root} has no detail rows for player {player_id}. "
                "Rebuild the snapshot with a larger --top, or pass --player-ids."
            )
        return json.loads(path.read_text())

    def player_ids(self) -> tuple[str, ...]:
        details_dir = self.root / DETAILS_DIR
        if not details_dir.exists():
            return ()
        return tuple(sorted(path.stem for path in details_dir.glob("*.json")))


def load_snapshot(root: str | Path) -> Snapshot:
    path = Path(root)
    manifest_path = path / MANIFEST_NAME
    if not manifest_path.exists():
        raise SnapshotError(f"No snapshot manifest at {manifest_path}.")
    manifest = SnapshotManifest.from_dict(json.loads(manifest_path.read_text()))
    if manifest.format_version != SNAPSHOT_FORMAT_VERSION:
        raise SnapshotError(
            f"Snapshot at {path} uses format {manifest.format_version!r}, "
            f"but this ParkShift build reads {SNAPSHOT_FORMAT_VERSION!r}."
        )
    return Snapshot(root=path, manifest=manifest)


def build_snapshot(
    *,
    year: int,
    output_dir: str | Path,
    cat: str = "xhr",
    player_type: str = "Batter",
    top: int = 50,
    player_ids: tuple[str, ...] | None = None,
    use_cache: bool = True,
    progress: bool = False,
) -> SnapshotManifest:
    """Download a season bundle and write it to `output_dir`.

    Detail fetches go through the throttled fetch path, so a large `top` is slow
    by design rather than a burst of requests at an undocumented endpoint.
    """
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    (root / DETAILS_DIR).mkdir(parents=True, exist_ok=True)

    leaderboard = get_leaderboard(
        year=year, cat=cat, player_type=player_type, use_cache=use_cache
    )
    write_json(root / LEADERBOARD_NAME, leaderboard)
    write_json(root / SCHEDULE_NAME, get_schedule(year, use_cache=use_cache))

    if player_ids:
        targets = [str(value) for value in player_ids]
    else:
        ranked = sorted(
            leaderboard,
            key=lambda row: -int(row.get("hr_total") or 0),
        )
        targets = [str(row.get("player_id")) for row in ranked[:top] if row.get("player_id")]

    detail_rows = 0
    detail_players = 0
    failed: list[str] = []
    for index, target in enumerate(targets, start=1):
        if progress:
            print(f"[{index}/{len(targets)}] details for player {target}")
        try:
            rows = get_details(
                player_id=target,
                year=year,
                cat=cat,
                player_type=player_type,
                use_cache=use_cache,
            )
        except Exception as error:  # noqa: BLE001 - one bad player must not kill the run
            failed.append(target)
            if progress:
                print(f"  failed: {error}")
            continue
        write_json(root / DETAILS_DIR / f"{target}.json", rows)
        detail_players += 1
        detail_rows += len(rows)

    manifest = SnapshotManifest(
        format_version=SNAPSHOT_FORMAT_VERSION,
        year=year,
        cat=cat,
        player_type=player_type,
        created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        leaderboard_rows=len(leaderboard),
        detail_players=detail_players,
        detail_rows=detail_rows,
        failed_players=tuple(failed),
    )
    write_json(root / MANIFEST_NAME, manifest.to_dict())
    return manifest


def identity_from_snapshot(
    snapshot: Snapshot,
    *,
    player_id: int | str,
    source_team: str | None = None,
    source_teams: tuple[str, ...] | None = None,
    game_types: tuple[str, ...] = ("R",),
    require_home_rows: bool = True,
):
    """Build a Home-Park Identity purely from pinned data."""
    from parkshift.identity import calculate_home_park_identity, resolve_player_teams
    from parkshift.savant_hr import find_player_row_by_id
    from parkshift.schedule import game_context_by_pk

    rows = snapshot.details(player_id)
    games = game_context_by_pk(snapshot.schedule())
    leaderboard_team = None
    if source_team is None and source_teams is None:
        try:
            leaderboard_team = str(
                find_player_row_by_id(snapshot.leaderboard(), player_id).get(
                    "team_abbrev"
                )
                or ""
            ) or None
        except Exception:  # noqa: BLE001 - leaderboard team is only a fallback
            leaderboard_team = None

    teams, strategy = resolve_player_teams(
        rows,
        games,
        source_team=source_team,
        source_teams=source_teams,
        player_type=snapshot.manifest.player_type,
        game_types=game_types,
        leaderboard_team=leaderboard_team,
    )
    return calculate_home_park_identity(
        rows,
        games,
        source_teams=teams,
        cat=snapshot.manifest.cat,
        player_type=snapshot.manifest.player_type,
        game_types=game_types,
        require_home_rows=require_home_rows,
        inference_strategy_override=strategy,
    )


def team_fit_from_snapshot(
    snapshot: Snapshot,
    *,
    player_id: int | str,
    source_team: str | None = None,
    source_teams: tuple[str, ...] | None = None,
    game_types: tuple[str, ...] = ("R",),
):
    """Build a team-fit projection purely from pinned data."""
    from parkshift.identity import resolve_player_teams
    from parkshift.savant_hr import find_player_row_by_id
    from parkshift.schedule import game_context_by_pk
    from parkshift.teamfit import project_team_fit

    rows = snapshot.details(player_id)
    games = game_context_by_pk(snapshot.schedule())
    leaderboard_team = None
    if source_team is None and source_teams is None:
        try:
            leaderboard_team = str(
                find_player_row_by_id(snapshot.leaderboard(), player_id).get(
                    "team_abbrev"
                )
                or ""
            ) or None
        except Exception:  # noqa: BLE001 - leaderboard team is only a fallback
            leaderboard_team = None

    teams, _ = resolve_player_teams(
        rows,
        games,
        source_team=source_team,
        source_teams=source_teams,
        player_type=snapshot.manifest.player_type,
        game_types=game_types,
        leaderboard_team=leaderboard_team,
    )
    return project_team_fit(
        rows,
        games,
        current_teams=teams,
        player_type=snapshot.manifest.player_type,
        cat=snapshot.manifest.cat,
        game_types=game_types,
    )
