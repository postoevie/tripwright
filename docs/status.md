# Current project status

As of 2026-11-30, Tripwright is a working prototype of the attraction catalog pipeline. It is not a complete trip planner yet.

## Implemented

- **OSM extraction:** `scripts/attractions_providers.py` reads OSM XML and keeps attractions with a Wikipedia tag and English name.
- **Wikipedia prefill:** `scripts/prefill_wikipedia.py` fetches one short summary per attraction before staging insert.
- **Staging storage:** `scripts/attractions_db.py` creates per-run staging tables with the extra `wikipedia_lang`, `wikipedia_title` and `tourism_tag` columns. The main `attractions` table is unchanged.
- **Enrichment skill:** `.agents/skills/enrich/` fills only `importance`, `ave_visiting_time`, `topics` and `weather_tags` from data already present in the staged row.
- **Defaults and upsert:** `scripts/apply_defaults.py` fills any remaining empty enrichment fields, then `upsert_attractions()` commits the staged rows into `attractions`.
- **Orchestration:** `main.py` runs `extract → prefill → staging insert → enrich → defaults → upsert` and streams the enrich agent's JSON-lines output.
- **Tests:** 37 tests and 4 subtests pass with pytest.

## Not implemented yet

- Candidate snapshot creation and deterministic scoring.
- LLM reranking of shortlisted attractions.
- OpenTripPlanner routing and route optimization.
- Weather forecast retrieval, plan checking, and GPX/KML/PDF export.
- Web UI or API layer.
- CI pipeline and release packaging.

## Runtime assumptions and limitations

- Python 3.10+; the Python runtime uses only the standard library.
- `pytest` is a declared development dependency; install it with `python3 -m pip install --group dev`.
- The `opencode` CLI must be available on `PATH`, with the local `enrich` skill discoverable. It is an external tool, not a Python package.
- Wikipedia prefill requires network access. OSM input is XML; PBF files need an external conversion step.
- Run data is currently written under `./tmp` and paths are hardcoded/current-directory dependent. `tmp/` is gitignored scratch space, not durable project data.
- If enrichment fails, the run reports the failure but still applies defaults and upserts. Incomplete enrichment therefore degrades to default values instead of failing the run.
- Wikipedia requests are sequential and uncached.
- Enrichment classifications are bounded LLM inferences from staged text, not deterministic code.

## Verification history

See [docs/runs/pipeline_run_log.md](runs/pipeline_run_log.md) for recorded runs, timings and changes.

## Near-term next steps

1. Make DB, values and run-output paths configurable and create the run directory automatically.
2. Add a documented quickstart and CI test job.
3. Implement candidate snapshots and deterministic scoring.
4. Add routing, plan checking and export behind stable interfaces.
