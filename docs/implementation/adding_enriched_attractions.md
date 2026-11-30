# Adding enriched attractions

This is the implementation and verification record for the staging pipeline:

`extract → prefill → staging insert → enrich → defaults → upsert`

Wikipedia summaries are fetched during prefill, before staging insert. Enrich runs afterwards on staged rows only: it fills the missing classification fields using data already present in the same row. It does not fetch external data, create candidate files, or rewrite prefilled fields.

Set the run id and table once for all commands below:

```sh
RUN_ID=<id>
TABLE=staging_$RUN_ID
```

## Verification checklist

Tick an item only when its check passes.

### B. Extract OSM tags

- [X] B1. `Attraction` in `scripts/attractions_providers.py` has optional fields `wikipedia`, `tourism`, `opening_hours`, `wikidata`, all defaulting to empty.
- [X] B2. A node without a non-empty `wikipedia` tag is skipped before append; the skip is counted.
- [X] B3. `wikipedia=sr:Железнички музеј Србије` parses to `wikipedia_lang = sr`, `wikipedia_title = Железнички музеј Србије` by splitting on the first `:`.
- [X] B4. Only the exact tag key `wikidata` is read; `species:wikidata` is ignored.
- [X] B5. `python3 scripts/attractions_providers.py tmp/attractions.xml` shows at least one row with non-empty `wikipedia`, `tourism` and `opening_hours`.

### C. Staging schema and insert

- [X] C1. `create_db()` / `_get_table_create_sql()` is unchanged: `PRAGMA table_info(attractions)` has none of `wikipedia_lang`, `wikipedia_title`, `tourism_tag`.
- [X] C2. `create_staging_table()` uses a staging-specific CREATE that adds `wikipedia_lang TEXT`, `wikipedia_title TEXT`, `tourism_tag TEXT`.
- [X] C3. `insert_staging_db()` writes those three columns; SQL check on `$TABLE`: `count(*) WHERE wikipedia_title <> ''` is greater than zero.
- [X] C4. `upsert_attractions()` column list is unchanged; no staging-only column appears in it.

### D. Prefill from Wikipedia summary

- [X] D1. `scripts/prefill_wikipedia.py` exists with `--db` / `--table` flags and a callable `fill_from_wikipedia(conn, table)`.
- [X] D1a. D1 reshape to prefill before insert: `prefill_attractions()` filters extracted rows, and `main.py` calls it between `extract_from_osm()` and `insert_staging_db()`, so only rows with a summary reach staging.
- [X] D2. Request uses `https://{lang}.wikipedia.org/w/api.php`, `prop=extracts|pageprops|langlinks`, `exintro=1`, `explaintext=1`, `lllang=en`, URL-encoded `titles`, and User-Agent `TripwrightAttractionsBot/1.0 (tripwright@example.com)`.
- [X] D3. One summary request per row with a Wikipedia title; retries only on 429/5xx with a bounded attempt count.
- [X] D4. Run `python3 scripts/prefill_wikipedia.py --db tmp/attractions.sqlite --table "$TABLE"`; output is one JSON object with `staged`, `summaries_fetched`, `skipped_no_wikipedia`, `skipped_invalid_page`, `failed`.
- [X] D5. SQL check on `$TABLE`: for a known tagged row, `description`, `wikidata_id`, `source_links`, `wikipedia_title` and `tourism_tag` are non-empty.
- [X] D6. `opening_hours` equals the OSM tag when present; it is empty when neither OSM nor the extract states hours.
- [X] D7. `description` is a short English paraphrase (1–3 sentences), not a raw Wikipedia extract.
- [X] D8. A tagged node whose page is `missing` or clearly mismatched is not staged, and increments `skipped_invalid_page`.
- [X] D9. `main.py::populate_db_from_osm()` calls prefill after `extract_from_osm()` and before `insert_staging_db()` and the enrich step.

### E. Enrich skill scope

Goal: infer only the four missing columns from data already staged. No fetching, no candidate files, no rewriting of prefilled fields.

- [X] E1. `.agents/skills/enrich/SKILL.md` describes one flow: run preflight, infer the missing columns from the staged row, write `tmp/enrichment_$RUN_ID.json`, apply it to `$TABLE`. It no longer mentions `wiki_candidates`, `accepted`, `generator=search`, `MAX_PAGES_PER_ATTRACTION`, `ALLOWED_SOURCES` or Wikipedia URLs.
- [X] E2. Preflight (`check_enrichment_needed.py`) selects rows where `importance`, `ave_visiting_time`, `topics` or `weather_tags` is empty and emits only `id`, `name`, `name_en`, `description`, `tourism_tag`, `opening_hours`, `city` and `country`. The LLM uses only those rows and those columns.
- [X] E3. The LLM infers only `importance`, `ave_visiting_time`, `topics` and `weather_tags`. It must not change `description`, `name_en`, `wikidata_id`, `source_links`, `opening_hours` or any other staged column.
- [X] E4. The skill creates `tmp/enrichment_$RUN_ID.json`, keyed by staged id. An `enriched` entry contains `result` plus those four fields; a `skipped` entry contains only `result: "skipped"` and `reason`.
- [X] E5. `apply_enrichment.py --values tmp/enrichment_$RUN_ID.json` updates only `$TABLE`; prefilled columns and the shared `attractions` table stay unchanged.
- [X] E6. Redundant scripts are removed from `.agents/skills/enrich/scripts/`: delete `fetch_wiki_candidates.py` and any other script outside the preflight + apply flow. Keep `check_enrichment_needed.py` and `apply_enrichment.py`.

### F. Enrichment values

- [X] F1. `tmp/enrichment_$RUN_ID.json` is keyed only by ids returned by preflight.
- [X] F2. Each `enriched` entry contains `result` plus exactly `importance`, `ave_visiting_time`, `topics`, `weather_tags`.
- [X] F3. Each `skipped` entry contains only `result: "skipped"` and `reason`.
- [X] F4. The values JSON has no `description`, `opening_hours`, `wikidata_id`, `source_links` or `name_en` keys.
- [X] F5. `ave_visiting_time` uses `tourism_tag` as a baseline anchor (museum/gallery `90`, park/garden `60`, monument `20`, ..., other/empty `30`), adjusted by `description` (`+30`–`60` for large or major sites, `10`–`20` for a single small object) within `10`–`240` minutes.
- [X] F6. `weather_tags` use `tourism_tag` then `description`: museum/gallery → `indoor`, park/garden/monument/viewpoint → `outdoor`, `covered`/`shade` only with explicit description evidence, `rain_ok` when nothing else applies; `indoor` is never combined with `rain_ok`.
- [X] F7. `topics` uses the closed vocabulary from the skill in fixed order, at most 3 values; `importance` is judged from `name_en`, `description` and the object's identity (`3` must-see landmark, `2` notable attraction, `1` local place), with `tourism_tag` only as a tie-breaker.
- [X] F8. The LLM traverses preflight `rows` once in order and writes every id to the supplied `values` path with one `write` call; no extra DB reads, `ls` or incremental edits.
- [X] F9. A row is skipped only when both `description` and `tourism_tag` are empty; all other rows get values from the lookup rules.
- [X] F10. `main.py` passes `run_id` and the exact `values` path to the enrich command; the skill contains no `RUN_ID=<id>` placeholder.

### G. Apply and commit

- [X] G1. Run:

  ```sh
  python3 .agents/skills/enrich/scripts/apply_enrichment.py --db tmp/attractions.sqlite --table "$TABLE" --values tmp/enrichment_$RUN_ID.json --expected-rows <needs_enrichment>
  ```

- [X] G2. Result is `status: ok`, with `updated`, `skipped` and `remaining_incomplete_rows` matching the values JSON.
- [X] G3. Re-check D5: `description`, `opening_hours`, `wikidata_id`, `source_links` are unchanged after apply.
- [X] G4. Shared `attractions` row count is unchanged across apply.
- [X] G5. `upsert_attractions()` copies the staged rows to `attractions`; the main table still has no `wikipedia_lang`, `wikipedia_title` or `tourism_tag`.
