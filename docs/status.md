# Current project status

As of 2026-12-03, Tripwright is a working prototype of the attraction catalog pipeline plus a walking route builder that turns a plan request into a day-by-day route. It is not a complete trip planner yet: there is no independent plan checker, no exports and no web UI.

## Implemented

- **OSM extraction:** `scripts/attractions_providers.py` reads OSM XML and keeps attractions with a Wikipedia tag and English name.
- **Wikipedia prefill:** `scripts/prefill_wikipedia.py` fetches one short summary per attraction before staging insert.
- **Staging storage:** `scripts/attractions_db.py` creates per-run staging tables with the extra `wikipedia_lang`, `wikipedia_title` and `tourism_tag` columns. The main `attractions` table is unchanged.
- **Enrichment skill:** `.agents/skills/enrich/` fills only `importance`, `ave_visiting_time`, `topics` and `weather_tags` from data already present in the staged row.
- **Defaults and upsert:** `scripts/apply_defaults.py` fills any remaining empty enrichment fields, then `upsert_attractions()` commits the staged rows into `attractions`.
- **Orchestration:** `main.py` is the CLI entry point with three subcommands: `ingest` (extract → prefill → staging insert → enrich → defaults → upsert, streams the enrich agent's JSON-lines output), `build-route` (snapshot → per-day route) and `show-route` (text rendering). Each command lives in `scripts/cli/` and is imported lazily.
- **Planning request validation:** `scripts/plan_models.py` validates plan input (city, country, dates 1–5, start point, pace enum, topics) with structured errors.
- **Planning config:** `scripts/planning_config.py` defines pace budgets (`relaxed`/`moderate`/`intensive`), bad-weather thresholds, walking speed, and `load_planning_config()` for JSON overrides.
- **Weather-fit scoring:** `scripts/weather_fit.py` converts a daily forecast into a `WeatherAssessment` (known/unknown/bad-weather) and maps it to a deterministic `weather_fit` score and optional warning from stored `weather_tags`.
- **Candidate snapshot:** `scripts/candidate_snapshot.py` queries SQLite for attractions with valid `lat`/`lon`/`ave_visiting_time`, parses `opening_hours` into per-weekday `work_days` windows (`WorkDay(weekday, open_minute, close_minute)`, minutes from midnight), applies hard filters (closed-on-weekday) while preserving unknown hours, scores deterministically (`importance + topic_match + weather_fit` with breakdown), and `build_candidate_snapshot()` cuts to the pace `top_n` (`score desc`, then `importance desc`, `id asc` tie-break) returning only the snapshot contract fields. `opening_hours` keeps the raw OSM string for display; unknown hours stay `None` with a warning. Parsing limitations: several windows on one day and windows crossing midnight are treated as unknown. `build_candidate_snapshot()` still takes a single weather assessment per call; the per-date loop lives in the CLI snapshot flow.
- **Walking matrix:** `scripts/route_solver.py` computes the walking `durations_min`/`distances_m` matrices over points (start point passed first) from haversine distance and the configured walking speed, with an optional `path_factor` for street detours. `HaversineWalkingRouter` is the offline deterministic adapter behind the `Router` boundary that a future OTP pedestrian profile implements; only `mode="walk"` is accepted and any other mode raises `RoutingError`.
- **Optimizer input:** `scripts/cli/snapshot.py: create_optimizer_snapshot()` validates a plan request, builds the candidate snapshot per request date (own weather assessment per day) and writes one JSON payload with start point, pace budget, topics, per-day weather and candidate rows including serialized `work_days`.
- **Route command:** `tripwright build-route --plan-request request.json` builds the snapshot, then solves each day with `GreedyOptimizer` (weekday from the date) and writes `tmp/route.json` with per-day stops, arrival/departure times and walking legs. `--snapshot-out` and `--route-out` control the two artifacts. Days are solved independently, so an attraction may appear on more than one date of the same request (F3 is postponed).
- **Route display:** `tripwright show-route` renders a built route as text: per day it prints the weekday, weather status, each stop with name and opening hours (or an explicit unknown marker), its warnings, and the walking transfer before it. Names and hours are joined from the snapshot by attraction id, since the route file stores ids only.
- **Greedy route solver:** `scripts/route_solver.py: GreedyOptimizer` builds one day route from the snapshot: greedy value-per-minute selection (`score / (travel + visit + buffer)`) with day budget, `max_stops`, opening-hours windows (wait for opening, skip when closed at arrival), visit buffer and unknown-hours warnings. Returns `Route(stops, transfers)` with arrival/departure times and walking legs. Held-Karp is the planned replacement for the greedy baseline.
- **Tests:** 129 tests and 24 subtests pass with pytest.

## Not implemented yet

- LLM reranking of shortlisted attractions (step D, skipped).
- Infeasible-plan reporting (F5): an empty route is returned when nothing fits the day.
- Multi-day split without reuse (F3, postponed).
- Plan checker (step G, postponed).
- Planner orchestration (steps H1–H3, postponed).
- Live weather forecast retrieval (Open-Meteo adapter); forecasts are injected via the `Forecast` interface only.
- GPX/KML/PDF export.
- Web UI or API layer.
- CI pipeline and release packaging.

## Runtime assumptions and limitations

- Python 3.10+; the Python runtime uses only the standard library **for the catalog pipeline**. The planning request validation module (`scripts/plan_models.py`) imports `pydantic` at runtime; it is declared as a dev dependency in `pyproject.toml` and must be installed in the venv.
- `pytest` is a declared development dependency; install it with `python3 -m pip install --group dev`.
- The `tripwright` console script comes from `[project.scripts]` in `pyproject.toml` and needs an editable install (`python3 -m pip install -e .`). That install needs `setuptools` in the venv, which Python 3.12+ no longer ships by default (`python3 -m pip install setuptools`). Without the install, `python3 main.py <command>` still works.
- The `opencode` CLI must be available on `PATH`, with the local `enrich` skill discoverable. It is an external tool, not a Python package.
- Wikipedia prefill requires network access. OSM input is XML; PBF files need an external conversion step.
- Run data defaults to `./tmp`, but `main.py` accepts `--db`, `--run-dir` and `--run-id`; missing DB parent/run directories are created. Enrich helper scripts allow staging artifacts inside a configurable `--allowed-root` (default `tmp`).
- If enrichment fails, the run reports the failure but still applies defaults and upserts. Incomplete enrichment therefore degrades to default values instead of failing the run.
- Wikipedia requests are sequential and uncached.
- Enrichment classifications are bounded LLM inferences from staged text, not deterministic code.

## Verification history

See [docs/runs/pipeline_run_log.md](runs/pipeline_run_log.md) for recorded runs, timings and changes.

## Near-term next steps

1. Add a documented quickstart and CI test job.
2. Implement the remaining walking pipeline: infeasible-plan reporting, Held-Karp solver, checker and planner orchestration (steps F5, G, H1–H3).
3. Add export (GPX/KML/PDF) and transit routing behind stable interfaces later.
