import importlib.util
import json
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "build_static_site_data.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("build_static_site_data", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def build_module():
    return _load_module()


def test_entry_key_is_stable_and_disambiguates_player_type(build_module) -> None:
    assert build_module.entry_key("1", 2024, "adj_xhr", "Batter") == "1_2024_adj_xhr_batter"
    assert build_module.entry_key("1", 2024, "adj_xhr", "Pitcher") == "1_2024_adj_xhr_pitcher"
    assert build_module.entry_key("1", 2023, "xhr", "Batter") == "1_2023_xhr_batter"


def test_slim_payload_drops_duplicated_markers_but_keeps_the_ball_set(build_module) -> None:
    payload = {
        "parks": [
            {"park_id": "yankee", "translated_hr": 2, "home_runs": [{"play_id": "a"}]},
            {"park_id": "fenway", "translated_hr": 1, "home_runs": [{"play_id": "a"}]},
        ],
        "source_park_result": {"park_id": "yankee", "home_runs": [{"play_id": "a"}]},
        "source_park_results": [{"park_id": "yankee", "home_runs": [{"play_id": "a"}]}],
        "home_balls": [{"play_id": "a", "park_flags": "1" * 30, "park_count": 30}],
        "park_order": ["yankee", "fenway"],
    }

    slimmed = build_module.slim_payload(payload)

    assert all("home_runs" not in park for park in slimmed["parks"])
    assert "home_runs" not in slimmed["source_park_result"]
    assert all("home_runs" not in item for item in slimmed["source_park_results"])
    assert slimmed["home_runs_omitted"] is True
    # The ball set and park order survive, which is what the browser rebuilds from.
    assert slimmed["home_balls"] == payload["home_balls"]
    assert slimmed["park_order"] == payload["park_order"]
    assert slimmed["parks"][0]["translated_hr"] == 2


def test_slim_payload_does_not_mutate_the_input(build_module) -> None:
    payload = {"parks": [{"park_id": "yankee", "home_runs": [{"play_id": "a"}]}]}

    build_module.slim_payload(payload)

    assert "home_runs" in payload["parks"][0]


def test_static_data_index_matches_the_files_on_disk() -> None:
    """Every index entry must resolve to a file, or the site 404s on click."""
    data_dir = ROOT / "web" / "data"
    index_path = data_dir / "index.json"
    if not index_path.exists():
        pytest.skip("no precomputed data set in this checkout")

    index = json.loads(index_path.read_text())
    assert index["version"]
    assert index["players"]

    for entry in index["players"]:
        payload_path = data_dir / f"{entry['key']}.json"
        assert payload_path.exists(), f"missing payload for {entry['key']}"


def test_static_data_payloads_carry_what_the_frontend_needs() -> None:
    data_dir = ROOT / "web" / "data"
    index_path = data_dir / "index.json"
    if not index_path.exists():
        pytest.skip("no precomputed data set in this checkout")

    index = json.loads(index_path.read_text())
    payload = json.loads((data_dir / f"{index['players'][0]['key']}.json").read_text())

    assert len(payload["park_order"]) == 30
    assert payload["home_balls"]
    assert len(payload["home_balls"][0]["park_flags"]) == 30
    assert "help_hurt" in payload
    assert "team_fit" in payload
    assert len(payload["parks"]) == 30


def test_static_data_ships_park_wall_profiles() -> None:
    """The ball map needs wall contours, and there is no API to ask."""
    parks_path = ROOT / "web" / "data" / "parks.json"
    if not parks_path.exists():
        pytest.skip("no precomputed data set in this checkout")

    parks = json.loads(parks_path.read_text())["parks"]

    assert len(parks) == 30
    sample = parks["yankee"]
    assert sample["park_name"] == "Yankee Stadium"
    assert sample["wall"]
    assert {"angle_deg", "distance_ft", "height_ft"} <= set(sample["wall"][0])
