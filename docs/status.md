# Current project status

As of 2026-12-02, Tripwright is a working prototype of the attraction catalog pipeline, with the first building blocks of the walking route planning stage in place. It is not a complete trip planner yet.

## Implemented

- **OSM extraction:** `scripts/attractions_providers.py` reads OSM XML and keeps attractions with a Wikipedia tag and English name.
- **Wikipedia prefill:** `scripts/prefill_wikipedia.py` fetches one short summary per attraction before staging insert.
- **Staging storage:** `scripts/attractions_db.py` creates per-run staging tables with the extra `wikipedia_lang`, `wikipedia_title` and `tourism_tag` columns. The main `attractions` table is unchanged.
- **Enrichment skill:** `.agents/skills/enrich/` fills only `importance`, `ave_visiting_time`, `topics` and `weather_tags` from data already present in the staged row.
- **Defaults and upsert:** `scripts/apply_defaults.py` fills any remaining empty enrichment fields, then `upsert_attractions()` commits the staged rows into `attractions`.
- **Orchestration:** `main.py` runs `extract → prefill → staging insert → enrich → defaults → upsert` and streams the enrich agent's JSON-lines output.
- **Planning request validation:** `scripts/plan_models.py` validates plan input (city, country, dates 1–5, start point, pace enum, topics) with structured errors.
- **Planning config:** `scripts/planning_config.py` defines pace budgets (`relaxed`/`moderate`/`intensive`), bad-weather thresholds, walking speed, and `load_planning_config()` for JSON overrides.
- **Weather-fit scoring:** `scripts/weather_fit.py` converts a daily forecast into a `WeatherAssessment` (known/unknown/bad-weather) and maps it to a deterministic `weather_fit` score and optional warning from stored `weather_tags`.
- **Candidate snapshot:** `scripts/candidate_snapshot.py` queries SQLite for attractions with valid `lat`/`lon`/`ave_visiting_time`, expands basic OSM `opening_hours` weekday rules, applies hard filters (closed-on-weekday) while preserving unknown hours, scores deterministically (`importance + topic_match + weather_fit` with breakdown), and `build_candidate_snapshot()` cuts to the pace `top_n` (`score desc`, then `importance desc`, `id asc` tie-break) returning only the snapshot contract fields. Temporary limitation: one weather assessment for a single date for the whole request (per-date scoring arrives with the step F solver).
- **Tests:** 104 tests and 14 subtests pass with pytest.

## Not implemented yet

- LLM reranking of shortlisted attractions (step D).
- Walking travel-time matrix and routing adapter (haversine baseline, OTP pedestrian later).
- Day route solver, plan checker and planner orchestration (the walking-only planner pipeline, steps D–H).
- Live weather forecast retrieval (Open-Meteo adapter); forecasts are injected via the `Forecast` interface only.
- GPX/KML/PDF export.
- Web UI or API layer.
- CI pipeline and release packaging.

## Runtime assumptions and limitations

- Python 3.10+; the Python runtime uses only the standard library **for the catalog pipeline**. The planning request validation module (`scripts/plan_models.py`) imports `pydantic` at runtime; it is declared as a dev dependency in `pyproject.toml` and must be installed in the venv.
- `pytest` is a declared development dependency; install it with `python3 -m pip install --group dev`.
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
2. Implement the walking pipeline end to end: rerank interface, haversine routing matrix, day solver, checker and planner orchestration (steps D–H).
3. Add export (GPX/KML/PDF) and transit routing behind stable interfaces later.
