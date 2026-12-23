# ParkShift JSON Contract

This document defines the machine-readable Home-Park Identity contract.

The main contract is produced by:

```bash
parkshift identity --player "Aaron Judge" --year 2024 --format json
```

It is also available from Python:

```python
identity.to_dict()
```

Field names should be treated as stable app/API contract names. Rename or remove
them only as an intentional breaking change.

The current contract version is `1.0`. The full schema is in
[`docs/identity.schema.json`](identity.schema.json).

Use `--view` for smaller product-specific JSON payloads:

```bash
parkshift identity --player "Aaron Judge" --year 2024 --format json --view help-hurt
parkshift identity --player "Aaron Judge" --year 2024 --format json --view parkshift-score
```

## Full Identity Result

Top-level fields:

- `contract_version`: JSON contract version. Current value: `1.0`.
- `player_id`: MLBAM player id as a string, when known.
- `player_name`: Savant player name, when known.
- `season`: season year.
- `source_team`: source team display string, such as `NYY` or `MIA,NYY`.
- `source_teams`: teams whose home games define the slice, such as `["NYY"]`
  or `["MIA", "NYY"]` for a traded player.
- `source_park_id`: ParkShift internal park id for the source park. In
  multi-team mode this is `multiple`.
- `source_park_ids`: source park ids matching `source_teams`.
- `source_park_name`: display name for the source park. In multi-team mode this
  is `Multiple source parks`.
- `source_park_names`: source park display names matching `source_teams`.
- `cat`: Savant Home Run Tracker mode. The app default is `adj_xhr` for
  environment-adjusted translation; `xhr` remains supported for raw wall-only
  comparison.
- `game_types`: included MLB game types, usually `["R"]`.
- `home_hr_candidate_batted_balls`: source-team home rows from Savant's tracker.
- `season_hr_total`: actual full-season HR total for the included game types.
- `non_source_home_hr`: actual HR outside the home split. These HR stay
  fixed when projecting the player's total into another home park.
- `actual_home_hr`: real home runs in that home split.
- `source_park_hr`: translated home runs for the player's actual source home
  environment. In multi-team mode this sums each row against its real source
  home park.
- `source_park_matches_actual`: whether source-park translation matches reality.
- `park_average_hr`: average translated HR across all 30 MLB parks.
- `help_hurt`: source-park HR minus the 30-park average.
- `help_hurt_label`: bucketed label for `help_hurt`.
- `skipped_missing_game`: rows skipped because the schedule had no matching game.
- `skipped_game_type`: rows skipped because the game type was excluded.
- `skipped_neutral_or_alt_site`: rows skipped at neutral or alternate venues.
- `skipped_missing_game_pks`: skipped game ids for missing games.
- `skipped_game_type_pks`: skipped game ids for excluded game types.
- `skipped_neutral_or_alt_site_pks`: skipped game ids for neutral or alternate
  venues.
- `source_park_result`: park result object for the source park, or `null` in
  multi-team mode.
- `source_park_results`: park result objects for all source parks.
- `parks`: ranked list of all park result objects.

Park result fields:

- `rank`: rank in the player-specific park table.
- `park_id`: ParkShift internal park id.
- `park_name`: display name.
- `savant_code`: Savant park flag code.
- `translated_hr`: number of source-slice batted balls gone in that park.
- `projected_total_hr`: full-season HR total if only the home split were
  moved to this park. This equals `non_source_home_hr + translated_hr`.
- `parkshift_score`: `translated_hr` minus `park_average_hr`.
- `home_runs`: source-home batted balls that clear this park. Each marker
  includes `play_id`, `game_pk`, `game_date`, `distance_ft`, `launch_angle`,
  `exit_velocity`, and `spray_angle_deg` when the data is available.

## Product Views

`identity.help_hurt_view()` returns the Help vs Hurt concept only:

- `player_id`
- `player_name`
- `season`
- `source_team`
- `source_teams`
- `source_park_id`
- `source_park_ids`
- `source_park_name`
- `source_park_names`
- `home_hr_candidate_batted_balls`
- `season_hr_total`
- `non_source_home_hr`
- `actual_home_hr`
- `source_park_hr`
- `source_park_matches_actual`
- `park_average_hr`
- `help_hurt`
- `help_hurt_label`

`identity.parkshift_score_view()` returns the ParkShift Score concept:

- `player_id`
- `player_name`
- `season`
- `source_team`
- `source_teams`
- `source_park_id`
- `source_park_ids`
- `source_park_name`
- `source_park_names`
- `season_hr_total`
- `non_source_home_hr`
- `park_average_hr`
- `parks`

`parks` uses the same park result object as the full contract.

## DataFrame Export

`identity.to_dataframe()` returns one row per MLB park for notebook and data
analysis workflows. It includes the park result fields plus:

- `is_source_park`
- `projected_total_hr`
- `park_average_hr`
- `season_hr_total`
- `non_source_home_hr`
- `source_team`
- `source_teams`
- `player_id`
- `player_name`
- `season`

## Ball Set And Park Order

`park_order` is the fixed list of 30 park ids used as the column order for ball
flags. `home_balls` holds one entry per home HR-candidate batted ball:

- `play_id`, `game_pk`, `game_date`, `result`
- `source_park_id` — the park the ball was actually hit in
- `park_flags` — 30 characters of `"1"`/`"0"`, aligned to `park_order`
- `park_count` — how many parks the ball clears
- `distance_ft`, `launch_angle`, `exit_velocity`, `spray_angle_deg`

`home_balls` carries the balls that *fail* in a park as well as the ones that
clear, which `parks[].home_runs` cannot express. A consumer can rebuild every
`parks[].home_runs` list from `home_balls` and `park_order`, so payloads that
omit the per-park markers set `home_runs_omitted: true`. The published static
site and the browser's saved-run storage both do this, since the per-park form
repeats each ball once per park it clears.

## Ball Mix

- `no_doubt_hr` — home balls that clear all 30 parks
- `park_dependent_hr` — home balls that clear between 1 and 29 parks
- `dead_balls` — home balls that clear no park

Per park:

- `park_dependent_hr` — of that park's translated HR, how many were not no-doubt
- `borderline_hr` — how many clear 10 or fewer parks

## Uncertainty

A park change resting on roughly 40 batted balls is not a precise number, so the
contract reports a bootstrap interval next to the point estimate:

- `help_hurt_low`, `help_hurt_high`
- `source_park_hr_low`, `source_park_hr_high`
- `help_hurt_is_significant` — false when the interval includes zero
- `bootstrap_resamples` — 0 when there were too few balls for an interval
- `bootstrap_confidence` — the confidence level of the reported bounds

Per park: `translated_hr_low` and `translated_hr_high`.

Intervals are seeded, so identical input always produces identical bounds and a
cached response never disagrees with a fresh one. Fewer than two balls yields
`null` bounds rather than a fabricated interval.

## Source Team Provenance

`source_team_inference` records how the player's club was determined:

- `explicit` — the caller passed a source team
- `detail_rows` — a per-row team field in the Savant payload
- `schedule` — inferred from `game_pk` home/away matchups
- `leaderboard` — last-resort season-level team, which can be wrong for a player
  traded mid-season

Treat `leaderboard` as a caveat worth surfacing to the reader.

## Team Fit Contract

`parkshift.teamfit.get_team_fit(...).to_dict()` is a separate payload, served by
`GET /team-fit`:

- `contract_version`, `player_type`, `player_id`, `player_name`, `season`, `cat`
- `game_types`, `current_teams`
- `actual_total_hr` — the player's real season HR
- `home_balls`, `road_balls`, `unmapped_road_balls`
- `projections` — one entry per club

Each projection holds:

- `team`, `park_id`, `park_name`, `is_current_team`
- `home_balls`, `road_balls`
- `projected_home_hr` — home balls re-scored against that club's park
- `projected_road_hr` — road balls weighted by that club's road venue
  distribution, so this is an expectation and comes back fractional
- `projected_total_hr`, `delta_vs_actual`
- `home_venue_games`, `road_venue_games`

Projections are ordered best fit first, which means the highest total for a
batter and the lowest for a pitcher.
