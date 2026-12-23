"""Precompute identity and team-fit JSON so the static site works without a backend.

The GitHub Pages deployment serves `web/` as plain files. Without precomputed
data the published site can only ever show the bundled demo player, which makes
the public URL a mockup rather than the product.

This writes one JSON file per player/season into `web/data/`, plus an index the
frontend loads at startup. With those files present the static site answers real
questions with no API and no network calls to Savant.

Usage:

    python scripts/build_static_site_data.py --year 2024 --top 50
    python scripts/build_static_site_data.py --year 2024 --top 50 --player-type Pitcher
    python scripts/build_static_site_data.py --snapshot snapshots/2024 --top 50
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from parkshift.api import identity_payload, parks_payload  # noqa: E402
from parkshift.cache import write_json  # noqa: E402
from parkshift.identity import IdentityError  # noqa: E402
from parkshift.savant_hr import SavantHomeRunError, get_leaderboard  # noqa: E402
from parkshift.schedule import get_schedule  # noqa: E402
from parkshift.snapshot import load_snapshot  # noqa: E402
from parkshift.teamfit import TeamFitError, project_team_fit  # noqa: E402


DATA_DIR = ROOT / "web" / "data"
INDEX_NAME = "index.json"
STATIC_DATA_VERSION = "1.0"


def entry_key(player_id: str, year: int, cat: str, player_type: str) -> str:
    return f"{player_id}_{year}_{cat}_{player_type.lower()}"


def slim_payload(payload: dict) -> dict:
    """Drop data the browser can rebuild itself.

    Every ball appears once per park it clears in `parks[].home_runs`, so a
    player with 40 balls carries roughly 600 duplicated marker objects. The same
    information is already in `home_balls`, where each ball appears once with a
    30-character flag string. Dropping the duplicates cuts a player file by
    about 90% and keeps the static site small enough to serve from Pages.
    """
    slimmed = dict(payload)
    slimmed["parks"] = [
        {key: value for key, value in park.items() if key != "home_runs"}
        for park in payload.get("parks", [])
    ]
    for key in ("source_park_result", "source_park_results"):
        value = payload.get(key)
        if isinstance(value, dict):
            slimmed[key] = {k: v for k, v in value.items() if k != "home_runs"}
        elif isinstance(value, list):
            slimmed[key] = [
                {k: v for k, v in item.items() if k != "home_runs"} for item in value
            ]
    slimmed["home_runs_omitted"] = True
    return slimmed


def build_entry(
    *,
    player_id: str,
    player_name: str,
    team_abbrev: str,
    year: int,
    cat: str,
    player_type: str,
    leaderboard_rows: list[dict],
    detail_rows: list[dict] | None,
    schedule: dict,
    hr_total: int,
    slim: bool = True,
) -> tuple[dict, dict]:
    """Return (index_row, payload) for one player/season."""
    payload = identity_payload(
        player_id=player_id,
        year=year,
        cat=cat,
        player_type=player_type,
        leaderboard_rows=leaderboard_rows,
        detail_rows=detail_rows,
        schedule=schedule,
        view="full",
    )

    team_fit = None
    try:
        from parkshift.identity import load_identity_inputs, resolve_player_teams
        from parkshift.schedule import game_context_by_pk

        rows = detail_rows
        if rows is None:
            rows, _, _ = load_identity_inputs(
                player_id=player_id,
                year=year,
                cat=cat,
                player_type=player_type,
                leaderboard_rows=leaderboard_rows,
                schedule=schedule,
                need_leaderboard_team=False,
            )
        games = game_context_by_pk(schedule)
        teams, _ = resolve_player_teams(
            rows,
            games,
            player_type=player_type,
            leaderboard_team=team_abbrev or None,
        )
        team_fit = project_team_fit(
            rows,
            games,
            current_teams=teams,
            player_type=player_type,
            cat=cat,
        ).to_dict()
    except (IdentityError, TeamFitError, SavantHomeRunError, ValueError) as error:
        # A missing team-fit projection should not cost us the identity payload.
        print(f"    team-fit unavailable: {error}")

    payload["team_fit"] = team_fit
    if slim:
        payload = slim_payload(payload)

    index_row = {
        "key": entry_key(player_id, year, cat, player_type),
        "player_id": player_id,
        "player": payload.get("player_name") or player_name,
        "team_abbrev": payload.get("source_team") or team_abbrev,
        "season": year,
        "cat": cat,
        "player_type": player_type,
        "hr_total": payload.get("season_hr_total", hr_total),
        "help_hurt": payload.get("help_hurt"),
        "help_hurt_label": payload.get("help_hurt_label"),
        "help_hurt_is_significant": payload.get("help_hurt_is_significant"),
        "source_park_name": payload.get("source_park_name"),
        "has_team_fit": team_fit is not None,
    }
    return index_row, payload


def load_index() -> dict:
    index_path = DATA_DIR / INDEX_NAME
    if not index_path.exists():
        return {
            "version": STATIC_DATA_VERSION,
            "generated_at": "",
            "seasons": [],
            "players": [],
        }
    data = json.loads(index_path.read_text())
    if data.get("version") != STATIC_DATA_VERSION:
        return {
            "version": STATIC_DATA_VERSION,
            "generated_at": "",
            "seasons": [],
            "players": [],
        }
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, help="Season to build.")
    parser.add_argument("--cat", default="adj_xhr", choices=["xhr", "adj_xhr"])
    parser.add_argument(
        "--player-type", default="Batter", choices=["Batter", "Pitcher"]
    )
    parser.add_argument("--top", type=int, default=50)
    parser.add_argument("--player-ids", nargs="+")
    parser.add_argument(
        "--snapshot",
        help="Build from a pinned snapshot directory instead of the live endpoints.",
    )
    parser.add_argument(
        "--full",
        action="store_true",
        help="Keep per-park home_runs arrays. Much larger files.",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Discard the existing index instead of merging into it.",
    )
    args = parser.parse_args()

    snapshot = load_snapshot(args.snapshot) if args.snapshot else None
    year = args.year or (snapshot.year if snapshot else None)
    if year is None:
        parser.error("--year is required unless --snapshot is given")

    cat = snapshot.manifest.cat if snapshot else args.cat
    player_type = snapshot.manifest.player_type if snapshot else args.player_type

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    leaderboard = (
        snapshot.leaderboard()
        if snapshot
        else get_leaderboard(year=year, cat=cat, player_type=player_type)
    )
    schedule = snapshot.schedule() if snapshot else get_schedule(year)

    if args.player_ids:
        wanted = {str(value) for value in args.player_ids}
        targets = [row for row in leaderboard if str(row.get("player_id")) in wanted]
    else:
        targets = sorted(leaderboard, key=lambda row: -int(row.get("hr_total") or 0))
        targets = targets[: args.top]

    index = {
        "version": STATIC_DATA_VERSION,
        "generated_at": "",
        "seasons": [],
        "players": [],
    } if args.reset else load_index()
    players_by_key = {row["key"]: row for row in index.get("players", [])}

    written = 0
    failed: list[str] = []
    for position, row in enumerate(targets, start=1):
        player_id = str(row.get("player_id") or "")
        if not player_id:
            continue
        player_name = str(row.get("player") or player_id)
        print(f"[{position}/{len(targets)}] {player_name} ({player_id})")

        detail_rows = None
        if snapshot:
            if not snapshot.has_details(player_id):
                print("    no snapshot details, skipping")
                failed.append(player_id)
                continue
            detail_rows = snapshot.details(player_id)

        try:
            index_row, payload = build_entry(
                player_id=player_id,
                player_name=player_name,
                team_abbrev=str(row.get("team_abbrev") or ""),
                year=year,
                cat=cat,
                player_type=player_type,
                leaderboard_rows=leaderboard,
                detail_rows=detail_rows,
                schedule=schedule,
                hr_total=int(row.get("hr_total") or 0),
                slim=not args.full,
            )
        except (IdentityError, SavantHomeRunError, ValueError) as error:
            print(f"    skipped: {error}")
            failed.append(player_id)
            continue

        write_json(DATA_DIR / f"{index_row['key']}.json", payload)
        players_by_key[index_row["key"]] = index_row
        written += 1

    index["players"] = sorted(
        players_by_key.values(),
        key=lambda item: (
            -int(item["season"]),
            item["player_type"],
            -int(item.get("hr_total") or 0),
            item["player"],
        ),
    )
    index["seasons"] = sorted(
        {int(item["season"]) for item in index["players"]}, reverse=True
    )
    index["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    write_json(DATA_DIR / INDEX_NAME, index)

    # The ball map needs wall contours. Without an API the page has nowhere else
    # to get them, so ship the same payload /parks serves.
    write_json(DATA_DIR / "parks.json", parks_payload())

    print()
    print(f"Wrote {written} player files to {DATA_DIR}")
    print(f"Index now holds {len(index['players'])} entries across {index['seasons']}")
    if failed:
        print(f"Failed or skipped: {', '.join(failed)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
