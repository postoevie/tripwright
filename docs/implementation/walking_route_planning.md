# Walking route planning

Implementation plan for the second pipeline stage: select candidate attractions, compute walking routes, and produce a checked day-by-day plan. This phase covers **walking only**; public transport/GTFS/OTP transit legs are out of scope.

## Scope

- In scope: candidate snapshot, deterministic scoring, optional LLM rerank (ids only), walking travel-time matrix, day route optimization, plan checker, and structured plan output.
- Out of scope: bus/transit routing, web UI/SSE, GPX/KML/PDF export, critic agent, Open-Meteo live integration beyond a narrow weather-input interface, deployment.

## Requirements mapping

| Requirement | Plan coverage | Notes |
|-------------|---------------|-------|
| F1 | Request input contract | City, dates 1-5, start point, topics, pace; weather not user-entered. |
| F2 | Plan output contract | One route per day, ordered stops with planned arrival/departure times. |
| F3 | Walking legs only | **Deviation from full requirement:** no public transport legs in this phase. Each leg has mode `walk`, duration, distance. |
| F5 | Deterministic topic match | Same request with different topics yields different score/snapshot. |
| F6 | Checker | Opening hours at arrival, leg fits between visits, day within pace limits. |
| F7 | Weather-fit interface | Score uses stored `weather_tags` against forecast input; unknown/out-of-range forecast marked as unknown. Bad-weather warnings in plan output. Live Open-Meteo fetch can be a later adapter. |
| F8 | No broken plan | Return structured failure with failed constraint/day, not partial invalid route. |
| N2 | Facts from stored/computed data | Rerank returns ids only; route facts come from SQLite, routing adapter, forecast input. |
| N3 | Code checks | Checker is deterministic code, not LLM. |
| N7 | Bounded candidate set | SQLite hard-filter + deterministic top-N before any rerank. |

## Inputs and contracts

### Plan request

```json
{
  "city": "Belgrade",
  "country": "Serbia",
  "dates": ["2026-06-01", "2026-06-02"],
  "start_point": {"lat": 44.8125, "lon": 20.4612, "label": "Hotel"},
  "pace": "moderate",
  "topics": ["history", "architecture"],
  "weather": [
    {"date": "2026-06-01", "precip_probability": 10, "precip_mm": 0, "temp_max_c": 24, "temp_min_c": 15, "wind_kmh": 12}
  ]
}
```

- `pace`: `relaxed | moderate | intensive`; maps to day budget and candidate N in config.
- `weather`: optional injected forecast for tests/offline runs; adapter interface allows Open-Meteo later. Missing/unknown date => weather unknown, no weather-fit bonus/penalty beyond neutral.

### Weather-fit interface

Implemented in `scripts/weather_fit.py`. It converts one day's forecast into a weather assessment and a deterministic fit score for a candidate's stored `weather_tags`.

Forecast input fields:

```python
date: date
precip_probability: float | None
precip_mm: float | None
temp_max_c: float | None
temp_min_c: float | None
wind_kmh: float | None
```

Assessment output fields:

```python
date: date
status: "known" | "unknown"
bad_weather: bool
warnings: list[str]
fit_by_tags: dict[str, float]
```

Functions:

```python
forecast_for(day: date, forecasts: list[Forecast]) -> Forecast | None
assess_weather(day: date, forecasts: list[Forecast], config: PlanningConfig) -> WeatherAssessment
weather_fit(weather_tags: str, assessment: WeatherAssessment) -> float
weather_warning(weather_tags: str, assessment: WeatherAssessment) -> str | None
```

Rules:

- No forecast for a date, or any required forecast value is missing: `status = "unknown"`, `bad_weather = False`, `fit = 0`, no warning.
- Bad weather is true when any configured threshold is met: precip probability `>=`, precip `>=`, `temp_max_c >=`, `temp_min_c <=`, wind `>=`.
- Known good weather: `outdoor` gets a positive fit; `shade` gets a small positive fit; `indoor`, `covered` and `rain_ok` are neutral.
- Known bad weather: `indoor` gets a positive fit; `covered` gets a small positive fit; `rain_ok` is neutral; `outdoor` gets a negative fit and a warning; `shade` gets a small negative fit and a warning.
- `weather_fit()` uses the highest-priority matching tag in the stored comma-separated value rather than summing all tags.
- Weather never hard-excludes a candidate by itself; it only changes score and warnings.

### Candidate snapshot row

Fields needed by scoring/routing (no raw descriptions to rerank): `id`, `name_en|name`, `lat`, `lon`, `importance`, `ave_visiting_time`, `topics`, `weather_tags`, `opening_hours`, `area`, `score`, `score_breakdown`, `work_days`.

`opening_hours` stays the raw OSM string (shown to the user per F13). `work_days` is the parsed form the solver reads: a tuple of `WorkDay(weekday, open_minute, close_minute)`, where `weekday` is 0 for Monday and the minutes are counted from midnight (1440 = end of day). `None` means unknown hours and must be kept with a warning, never treated as closed.

### Plan output

```json
{
  "status": "ok",
  "days": [
    {
      "date": "2026-06-01",
      "weather": {"status": "known", "warnings": []},
      "stops": [
        {
          "attraction_id": "osm:1",
          "arrival": "09:10",
          "departure": "09:40",
          "warnings": []
        }
      ],
      "legs": [
        {
          "from": "start",
          "to": "osm:1",
          "mode": "walk",
          "duration_min": 10,
          "distance_m": 750
        }
      ]
    }
  ]
}
```

Failure:

```json
{
  "status": "infeasible",
  "constraint": "day_length",
  "day": "2026-06-01",
  "detail": "No route fits within moderate day budget."
}
```

## Proposed modules

| Module | Responsibility |
|--------|----------------|
| `scripts/plan_models.py` | Validate request, normalize dates/pace/topics/start point. |
| `scripts/planning_config.py` | Pace budgets, walking speed, bad-weather thresholds, visit buffer; `load_planning_config()` for JSON overrides. |
| `scripts/weather_fit.py` | Forecast input model, bad-weather rules from config, `weather_fit` and warnings from `weather_tags`. |
| `scripts/candidate_snapshot.py` | `parse_work_days`, SQLite hard filters, deterministic scoring, top-N selection. |
| `scripts/route_solver.py` | Walking matrix (`HaversineWalkingRouter`), the `Router` boundary for OTP pedestrian, and the `GreedyOptimizer` day solver. |
| `scripts/cli/ingest.py` | Catalog flow: OSM → prefill → staging → enrich → defaults → upsert. |
| `scripts/cli/snapshot.py` | Per-date candidate snapshot for the optimizer. |
| `scripts/cli/route.py` | Snapshot → per-day route (reuses the optimizer). |
| `scripts/cli/show.py` | Render a built route as text, joining names and hours from the snapshot. |
| `scripts/cli/defaults.py` | Shared default paths for the CLI. |

Not created yet: a rerank adapter (step D, skipped), a separate checker module (step G, postponed), a planner module (steps H1–H3, postponed).

`main.py` is the CLI entry point (`tripwright` console script) with two subcommands: `ingest` for the catalog and `build-route` for the plan. Command bodies live in `scripts/cli/` (`ingest.py`, `snapshot.py`, `route.py`, `defaults.py`) and are imported lazily, so each run loads only what it needs. `scripts/cli/snapshot.py: create_optimizer_snapshot(db_path, request, snapshot_path=None)` validates the plan request, runs the stage C pipeline once per request date (each date gets its own weather assessment, so the per-date scoring limitation above is resolved here), and writes one JSON payload with `start_point`, `pace`, `budget` (`day_minutes`, `max_stops`), `topics` and `days[]`, where each day carries `date`, `weather` (`status`, `bad_weather`, `warnings`) and the candidate rows with `work_days` serialized as `{weekday, open_minute, close_minute}`. `scripts/cli/route.py: build_route()` reuses that snapshot, solves every day with the optimizer (weekday taken from the date) and writes per-day `stops`/`transfers`. `scripts/cli/show.py: show_route()` renders the result as text, reading names and `opening_hours` from the snapshot by attraction id. Run it with `tripwright build-route --plan-request request.json --snapshot-out tmp/optimizer_snapshot.json --route-out tmp/route.json --db tmp/attractions.sqlite` and then `tripwright show-route`.

Config lives in `scripts/planning_config.py` as `DEFAULT_PLANNING_CONFIG` (pace day budgets, `max_stops`, `top_n`, walking speed, bad-weather thresholds, visit buffer) with JSON overrides through `load_planning_config(path)`.

## Implementation steps

### A. Request and config

- [X] A1. Add request dataclasses/schema validation for city, country, dates (1-5, ISO), start point lat/lon, pace enum, topics list.
- [X] A2. Add planning config with pace budgets (`relaxed/moderate/intensive`), candidate `top_n`, walking speed m/min, bad-weather thresholds, visit buffer minutes.
- [X] A3. Reject invalid requests with structured errors before DB/routing work.

### B. Weather-fit interface

- [X] B1. Define forecast input model and `unknown` state for missing/out-of-range dates.
- [X] B2. Implement bad-weather predicate from config thresholds (precip prob/mm, temp max, temp min, wind).
- [X] B3. Implement `weather_fit` from stored `weather_tags`: outdoor penalized/warned on bad weather; indoor/covered/rain_ok neutral or positive; unknown forecast => neutral fit, explicit unknown status.
- [X] B4. Unit tests cover good, bad, unknown weather and tag combinations.

### C. Candidate snapshot

- [X] C1. Query SQLite attractions by city/country; exclude rows missing required routing fields (`lat`, `lon`, `ave_visiting_time`).
- [X] C2. Apply hard filters: opening-hours/date compatibility where parseable; weather hard-filter only when policy/config requires it (default: no hard exclusion, use score/warning).
- [X] C3. Compute deterministic score: `importance + topic_match + weather_fit`; store breakdown.
- [X] C4. Cut to top-N by pace with stable ordering (`score desc`, then `importance desc`, then `id asc`).
- [X] C5. Return snapshot rows with only fields needed downstream; no full description.
- [X] C6. Tests: same DB+request => same snapshot; different topics => different ordering/score.

C3 details (`scripts/candidate_snapshot.py: score_candidates`):

- `score` is the raw sum `importance + topic_match + weather_fit`; `score_breakdown` stores the three components and the `total`.
- `topic_match` is the share of requested topics found in the candidate's stored topics (case-insensitive), in `[0, 1]`.
- Missing/non-numeric `importance` counts as 0. `weather_fit` comes from `scripts/weather_fit.py`.
- **Temporary limitation:** scoring takes one `WeatherAssessment`, i.e. weather is evaluated for a single date for the whole request. Per-date scoring arrives with the day solver (step F); the snapshot contract will then gain a per-day score or a per-day snapshot.

C4-C6 details (`scripts/candidate_snapshot.py: build_candidate_snapshot`):

- One call runs the full stage C pipeline: fetch → hard filters → score → top-N cut → contract projection.
- `top_n` comes from the pace budget in `planning_config.py` (`relaxed`/`moderate`/`intensive`); fewer rows are returned when the candidate pool is smaller.
- Cut ordering is `score desc`, then `importance desc`. The `id asc` tie-breaker is satisfied implicitly: fetch returns rows ordered by `id` and Python's `sorted` is stable, so rows tied on score and importance keep their `id` order without an explicit id key.
- Snapshot rows expose exactly `SNAPSHOT_ROW_FIELDS` (stored `SNAPSHOT_COLUMNS` plus `score`, `score_breakdown`); descriptions, source links, city/country and filter metadata never reach the snapshot.
- **Temporary limitation:** the orchestrator takes a single `target_date`/`WeatherAssessment` for the whole request; per-date snapshots arrive with step F.

### D. Optional rerank — skipped

- [~] D1. Define rerank adapter interface: `rerank(cards, request) -> keep_ids`.
- [~] D2. Compact cards contain only `id`, `name`, `importance`, `topics`, `ave_visiting_time`, `weather_tags`, `area`, `score`.
- [~] D3. Validate rerank output: ids subset of snapshot; unknown ids rejected; empty/invalid response falls back to deterministic snapshot.
- [~] D4. Default path is deterministic (no LLM). LLM adapter is optional and off in unit tests.

### E. Walking matrix

- [X] E1. Define routing interface: `matrix(points, mode="walk") -> durations_min, distances_m`.
- [X] E2. Implement `HaversineWalkingRouter` for offline deterministic tests (distance by haversine, duration by configurable walking speed, optional path factor).
- [X] E3. Add adapter boundary for future OTP pedestrian profile (`/otp/routers/default/plan` or matrix endpoint) without adding transit.
- [X] E4. Tests: symmetric/expected durations, start point included, no transit mode emitted.

E1–E4 details (`scripts/route_solver.py`):

- The module holds the whole walking route computation: the `matrix()` function, `HaversineWalkingRouter` and the `Router` adapter boundary. Steps F–G (day solver, checker) are added in this same module.
- `matrix(points, mode="walk", config=..., path_factor=1.0)` returns `WalkingMatrix(durations_min, distances_m)`; both are square and indexed like `points`.
- Convention for the solver: the day start point is passed as `points[0]`, so row/column 0 is travel from the start point.
- Distance is haversine scaled by `path_factor` (default `1.0`, rejected below `1.0`); duration is `distance / walking_speed_m_per_min` from `scripts/planning_config.py`, so durations always match the reported distances.
- E3 boundary: `Router` is a `Protocol` with the same `matrix` signature; an OTP pedestrian adapter implements it without the solver or checker knowing the difference.
- Only `mode="walk"` is accepted; any other mode raises `RoutingError`, so no transit mode can be emitted.

### F. Route solver

- [X] F1. Model day as route starting at the start point with an arbitrary end point and with visit windows from opening hours and `ave_visiting_time`.
- [X] F2. Implement baseline solver for small N: greedy insertion or bounded search optimizing total score, respecting day budget and opening windows.
- [~] F3. Split across dates: attractions used on earlier day are not reused unless explicitly allowed (default: no reuse). (Postponed)
- [X] F4. Produce ordered stops and walk legs with arrival/departure times computed from matrix durations and visit times.
- [ ] F5. If no feasible plan, return F8-style failure with constraint and day/detail.

F1–F4 details (`scripts/route_solver.py: GreedyOptimizer`):

- `optimize_route(start_point, snapshot, day_minutes, start_of_day, max_stops=None, weekday=None, config=...)` returns `Route(stops, transfers)`.
- `stops` carry `attraction_id`, `arrival`, `departure` (`"HH:MM"`) and `warnings`; `transfers` carry `from`, `to`, `mode`, `duration_min`, `distance_m`, chaining `start` → first stop → … .
- Selection is greedy on value per minute: `score / (travel + visit + buffer)`, with a deterministic tie-break on `score` and input order.
- Constraints applied per candidate: closed at arrival (skipped), arrival before opening (wait, the wait costs budget), visit overrunning the deadline (skipped), `max_stops` (stop the loop).
- Unknown `work_days` (`None`) is kept with an `opening hours unknown` warning. A parsed weekday list without the planned `weekday` means closed.
- The caller's snapshot list is never mutated; the day end point is arbitrary (no return leg).
- The day start time is a parameter (`start_of_day`, default 08:00) and is **not** yet part of the plan request or the snapshot payload.
- `weekday` must be supplied by the caller (`build_route` derives it from `days[].date`); with `weekday=None` opening hours are treated as unknown.
- The matrix is built for every snapshot row before any budget filtering, so rows that are later dropped still cost a routing computation (relevant once the OTP adapter replaces haversine).
- **Not implemented yet:** F5 infeasible-plan reporting — an empty route is returned when nothing fits.
- **Multi-day behaviour:** days are solved independently, so an attraction may appear on more than one date of the same request. F3 (no reuse across dates) is postponed.

### G. Checker

- [~] G1. Check every stop has known coordinates/source row and planned arrival/departure. (Postponed)
- [~] G2. Check opening-hours constraint at arrival for stops with known hours; unknown hours allowed with warning, not silent pass. (Postponed)
- [~] G3. Check each walk leg duration matches routing matrix/output used for plan. (Postponed)
- [~] G4. Check day starts at start point and total schedule fits pace day budget. (Postponed)
- [~] G5. Check no attraction reused across days. (Postponed)
- [~] G6. Checker unit tests include deliberately broken plans: closed-at-arrival, over-budget, missing leg, bad leg duration, reused attraction, missing start point. (Postponed)

### H. Planner orchestration

- [~] H1. `plan(request, db, router, forecast=None, reranker=None)` runs full walking pipeline. (Postponed)
- [~] H2. Log/return score breakdown and exclusion reasons for debugging/eval. (Postponed)
- [~] H3. Ensure output contains only stored/computed facts; no LLM text in route facts. (Postponed)
- [X] H4. Add CLI/script entry for local smoke run against SQLite fixture.

## Verification

```sh
python3 -m pytest
```

Targeted:

```sh
python3 -m pytest tests/test_plan_models.py tests/test_planning_config.py \
  tests/test_weather_fit.py tests/test_candidate_snapshot.py \
  tests/test_route_solver.py tests/test_main.py
```

Manual smoke (needs an ingested `tmp/attractions.sqlite`):

```sh
tripwright build-route --plan-request tmp/plan_request.json \
  --snapshot-out tmp/optimizer_snapshot.json --route-out tmp/route.json
tripwright show-route --route tmp/route.json --snapshot tmp/optimizer_snapshot.json
```

The command prints two JSON lines: snapshot summary (`days`, `candidates` per day) and route summary (`days`, `stops` per day).

## Risks / decisions

- **Opening-hours parsing**: OSM opening_hours is complex; phase 1 supports a documented subset and treats unknown/unparseable hours as `unknown` with warning, not false acceptance. `parse_work_days` covers day specs (`Mo`, `Mo-Fr`, `Sa-Mo`, `Mo,We`), time ranges (`09:00-17:00`, `8:00-20:00`, `08-20`, `08:00-24:00`), open-ended ranges (`09:00+`), a day spec without times (all day), `24/7` and `<days> off`. Two limitations are accepted for now: several windows on one day (e.g. a lunch break `Mo 08:00-12:00,14:00-18:00`) and windows crossing midnight (`Mo 18:00-02:00`) parse as unknown instead of being resolved.
- **Routing adapter**: Haversine is deterministic and offline but not map-accurate; OTP pedestrian adapter should replace it before quality claims. Keep interface identical.
- **Solver optimality**: `GreedyOptimizer` is a heuristic baseline — it picks the best value per minute at each step and never revisits earlier choices, so a locally cheap stop can block a better cluster. Held-Karp is the planned replacement; document its optimality limits when it lands.
- **Transit requirement gap**: F3 requires transit legs in full product; this phase explicitly delivers walking-only legs and should be labeled accordingly in status/docs.
- **Weather source**: F7 names Open-Meteo; use injected forecast interface now, add Open-Meteo adapter as follow-up without changing scoring/checker contracts.
