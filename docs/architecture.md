# Architecture

The core design is the staged attraction pipeline, two-stage candidate retrieval, deterministic route optimization and code-checked rendering. Concrete technologies are implementation choices that support that design; they can be replaced without changing the pipeline stages.

## Technical choices

- Backend/API: Python, FastAPI, server-sent events for progress
- LLM: enrichment is invoked via `opencode run`; OpenAI SDK / schema-bound calls are design targets for later stages
- Attraction store: SQLite; config in YAML
- Routing: OpenTripPlanner; weather: Open-Meteo
- Web map: MapLibre with open vector tiles
- Deployment: Docker Compose with `app` and `otp` services

## Overview

```
               ┌──────── offline, once per city ────────┐
               │ OSM XML / traveltype ─► Extract         │
               │ Wikipedia ─► Prefill (before insert)     │
               │ staged row data ─► Enrich (missing only) │
               │ Commit ─► SQLite                        │
               │ OSM + GTFS ─► OpenTripPlanner graph     │
               └──────────────────────────────────────────┘

 Browser ─► FastAPI ─► Orchestrator
                         │
                         ▼
                  Create candidate snapshot  (SQLite + Open-Meteo)
                         │  optional LLM rerank → ids only
                         ▼
                  Optimize route  (OpenTripPlanner + checker)
                         │
                         ▼
                  Critic agent  (review, no tools)
                         │
                         ▼
                  Renderer ─► plan view, GPX/KML, PDF
                         ▲
                         └──── progress (SSE)
```

## Store attractions (3-stage ETL)

- **Extract:** OSM XML currently; traveltype or manual input are designed sources. Produce rows with name, location, source id, city/country. Prefill Wikipedia summaries before insert to add `name_en`, `description`, `opening_hours`, `wikidata_id` and `source_links`.
- **Enrich:** staged rows only. Fill only the missing `importance`, `ave_visiting_time`, `topics` and `weather_tags` from existing data in the same row; no network fetch and no rewrite of prefilled fields. Defaults fill any remaining empty required field.
- **Commit:** dedupe by source ids (currently `osm`; `traveltype` is reserved), upsert prepared rows in one transaction into the shared SQLite attractions table.

## Build itinerary for user's request

### Create candidate snapshot

Input: prepared attractions table; user input (city, date, pace, topic preferences). Weather is derived from the date via Open-Meteo, not entered by the user.

Actions:

1. Hard-filter in SQLite: city/country plus date/weather-derived constraints (open now, indoor only when raining). Weather suitability comes from precomputed `weather_tags`, not raw descriptions.
2. Add the date-derived weather fit from Open-Meteo, then score deterministically in a temp view/CTE or app code: `score = importance + topic match + weather fit`. No LLM sees the full city table.
3. Cut to top-N with `ORDER BY score DESC LIMIT N`, where N comes from pace. This request-scoped set is the candidate snapshot.
4. If needed, send only compact cards (id, name, importance, topics, avg time, weather_tags, area) to LLM rerank; it returns only `{"keep_ids": [...]}`.
5. Resolve kept ids back to stored rows.

Output: top-N stored attraction rows with scores and coordinates.

### Optimize route

Input: candidate rows with coordinates, visit times, opening hours, scores; date, pace, start point.

Actions:

1. Build a time/distance matrix for the candidate ids with OpenTripPlanner.
2. Set constraints: day length from pace, start point, opening hours, visit time per stop.
3. Select and order stops under those constraints, maximizing the sum of candidate scores. This is the Orienteering Problem with time windows.
4. Run checker: every stop open at arrival, day length within pace limit, all legs use OpenTripPlanner durations.
5. Keep selected ids and ordered legs; mark the rest as closed, no time slot, or outscored.

Output: ordered stops per day with arrival/departure times, leg times, total time/distance.

### Critic agent

A separate OpenAI call that sees the request and final plan, not tools. Returns structured feedback (fit, days to change, why) stored with the plan. It does not call tools or rewrite the route.

### Renderer

Builds the final plan from selected ids and code-computed data only:

- descriptions, working hours and source links come from SQLite
- legs come from OpenTripPlanner
- forecast and weather warnings come from Open-Meteo
- the note that working hours may be outdated is added to every landmark with hours

All facts come from stored records; the LLM cannot invent them (N2). Exports GPX/KML and PDF from the same data.

### Web app

FastAPI serves a single page: a form (city, dates, start point, topics, pace) and the plan on a MapLibre map with open vector tiles. Progress arrives over server-sent events.

## Data

| Store | Contents |
|-------|----------|
| SQLite | Attractions, metadata, `weather_tags`, source links, plan results, traces |
| OpenTripPlanner graph | Street network and timetables |
| Config (YAML) | Topic mapping, pace limits, weather thresholds, model names |

## Cross-cutting

- **Untrusted text:** downstream LLM calls see only curated ids, names, topics and scores. Source descriptions are used only by the enrichment skill to infer the four staged fields and stay out of later prompts.
- **Tracing:** every LLM call and tool call is logged with input, output, tokens, cost and time. Used for debugging, the 60-second target (N6) and the eval report.
- **Evaluation:** `tripwright eval` runs the full query set by hand, computes the metrics from concept.md and writes a report. It can run with the critic switched off to compare plan quality with and without it.
- **CI:** runs on every change without a routing graph: checker unit tests with deliberately broken plans, plus a few queries against saved OpenTripPlanner responses.

## Deployment

Docker Compose runs the `app` and `otp` services. The OpenAI API key is passed as an environment variable.
