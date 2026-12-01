---
name: enrich
description: Infer missing fields for staged attractions and apply them to one staging table
color: cyan
---

# Enrich Attractions

Fills only the four missing enrichment columns for staged attractions, using data already present in the staging table. It does not fetch external data, create candidate lists, write the shared `attractions` table, or make a git commit.

## 0. Inputs from the caller

The invocation supplies four concrete values. Use them verbatim; do not derive, rename or guess them:

- `database` — the staging SQLite file path.
- `table` — the staging table to update.
- `run_id` — the run identifier.
- `values` — the exact output JSON file path.
- `allowed_root` — optional artifact root; defaults to `tmp`.

If any required value is missing, report the error and halt. All created files must stay inside `<allowed_root>`. In the commands below, replace `<database>`, `<table>`, `<values>` and `<allowed_root>` with those exact values; replace `<needs_enrichment>` with the count printed by preflight.

## 1. Preflight

Run:

```sh
python3 .agents/skills/enrich/scripts/check_enrichment_needed.py --db <database> --table <table> --allowed-root <allowed_root>
```

It prints one JSON object:

- `action: run` — continue; `rows` contains only staged rows with an empty `importance`, `ave_visiting_time`, `topics` or `weather_tags`. Use `needs_enrichment` as the expected row count for apply.
- `action: skip` or `action: halt` — report that there is nothing to do and stop.

The `rows` array is the complete and only work list. Preflight emits only the eight inference inputs: `id`, `name`, `name_en`, `description`, `tourism_tag`, `opening_hours`, `city` and `country`; no other staged columns are in context. Do not query the database yourself, do not list or search artifact directories, and do not create any file other than `<values>`.

## 2. Infer

Fill only these fields from staged data. The first two fields need a short, bounded judgment; the last two are lookups. Decide in one pass — no browsing, no re-reading the database:

| Field | Rule |
|-------|------|
| `importance` | Judge from `name_en` + `description` and what that object actually is; `tourism_tag` is only a tie-breaker when the text is inconclusive. `3` = must-see landmark (e.g. the Eiffel Tower and the Louvre in Paris, Red Square and the Bolshoi Theatre in Moscow); `2` = notable attraction (e.g. the Pushkin Museum or a city planetarium); `1` = local place (e.g. a neighborhood fountain). When the tag and the description disagree, trust the description and the object's identity. |
| `ave_visiting_time` | `tourism_tag` sets a baseline anchor, then `name_en` + `description` adjust it. Anchors are guidance, not fixed outputs: museum/gallery ~`90`, park/garden ~`60`, monument ~`20`, viewpoint/church ~`30`, market ~`45`, neighborhood/historic site ~`90`, zoo/aquarium ~`120`, beach ~`90`, amusement park ~`240`; other or empty tag → `30`. Raise by `30`–`60` (up to `150`) when the text suggests a large park or an extensive or major central gallery/museum; lower to `10`–`20` for a single small object such as a fountain, obelisk or plaque. Keep the result between `10` and `240`. For example, a large city park → `120`, a small decorative fountain → `10`–`15`. |
| `topics` | Closed vocabulary, in this order: `art`, `architecture`, `culture`, `history`, `nature`, `nightlife`, `science`, `technology`, `transport`. Take the words from that list that appear as whole words (case-insensitive) in `name_en` or `description`, keeping the vocabulary order and at most 3 values. If none match, use the tag fallback: museum/gallery → `art,culture`; park/garden/zoo/aquarium/beach → `nature`; monument/viewpoint → `history,architecture`; market → `culture`; anything else → `culture`. Never invent a topic outside the list. |
| `weather_tags` | Inputs are `tourism_tag` and `description`; `name_en`, `opening_hours`, `city` and `country` are secondary evidence only. Apply in this order: (1) `tourism_tag`: museum/gallery → `indoor`; park/garden/monument/viewpoint → `outdoor`; other or empty tag → no tag-derived value. (2) Add `covered` if `description` explicitly mentions a roof or covered area, or `shade` if it explicitly mentions trees or shade. (3) If neither step produced a value, use `rain_ok`. Never combine `indoor` with `rain_ok`. No external weather lookup. |

Skip a row only when both `description` and `tourism_tag` are empty. Every other row must be filled with the rules above, including their fallbacks. A skipped entry contains only `result: "skipped"` and a short `reason`.

Never change `description`, `name_en`, `opening_hours`, `wikidata_id`, `source_links` or any other staged column.

## 3. Write values

Traverse `rows` once, in the order preflight printed them: infer one row, append its entry to the result, then move to the next id. The database is not read again. After the last id, write the whole result with a single `write` call to the exact `<values>` path. Include one entry for every id in `rows` — enriched or skipped. No incremental edits, no other files, no directory browsing.

Each entry is keyed by the staged row `id`:

- `enriched` entry: `result` plus exactly `importance`, `ave_visiting_time`, `topics` and `weather_tags`.
- `skipped` entry: only `result: "skipped"` and `reason`.

```json
{
  "osm:100": {
    "result": "enriched",
    "importance": 2,
    "ave_visiting_time": 90,
    "topics": "art,culture",
    "weather_tags": "indoor"
  },
  "osm:101": {
    "result": "skipped",
    "reason": "Both description and tourism_tag are empty."
  }
}
```

`ave_visiting_time` is stored as minutes, so `90` means 1.5 hours.

## 4. Apply and verify

Run:

```sh
python3 .agents/skills/enrich/scripts/apply_enrichment.py --db <database> --table <table> --values <values> --expected-rows <needs_enrichment> --allowed-root <allowed_root>
```

The script checks the ids against the preflight selection, updates only `<table>` in one transaction, leaves `skipped` rows untouched, preserves prefilled values when they are omitted, and verifies that the shared `attractions` row count is unchanged. On success it prints JSON with `updated`, `skipped` and `remaining_incomplete_rows`. On any error it rolls back; fix `<values>` and rerun.
