# Tripwright

Tripwright is a city trip planner that turns a city, dates, a start point, pace and topic preferences into a day-by-day route between landmarks. Every plan is checked in code against opening hours, travel times and date-derived weather before it is shown.

The project is a portfolio prototype for an AI-assisted trip planner: data ingestion, enrichment, deterministic candidate selection and routing, bounded LLM use, code-checked outputs, and evaluation. Facts stay traceable to stored open data; the LLM is limited to optional reranking and feedback.

## Intended workflow

The attraction catalog stage is implemented; the planning and export stages below are the target design. Current implementation details and limitations are in [docs/status.md](docs/status.md). Run the catalog pipeline with `python3 main.py --city <city> --country <country> --osm_filepath <path> [--db <sqlite>] [--run-dir <dir>] [--run-id <id>]`; DB parent and run directories are created automatically.


1. **Build the attraction catalog (offline, once per city).** Rows from OpenStreetMap, traveltype or manual input are staged, enriched from Wikipedia/Wikivoyage, then committed with deduplication into one SQLite store.
2. **Create a candidate snapshot (per request).** SQLite hard-filters rows by city and date-derived weather constraints. Remaining rows are scored deterministically as `importance + topic match + weather fit` and cut to top-N based on pace. An optional LLM rerank sees only shortlisted ids, names, topics, times, weather tags and area, and returns ids only.
3. **Optimize the route.** OpenTripPlanner provides walking and transit times. The solver selects and orders stops under day-length, opening-hours and visit-time constraints; a separate checker rejects invalid plans.
4. **Review and export.** A critic returns structured feedback without changing the route. The renderer builds the plan from stored rows, routing results and forecasts, then exports GPX/KML and PDF.

## Inputs

- City and trip dates (1-5 days)
- Start point, such as the user's accommodation
- Pace: relaxed, moderate or intensive
- Topic preferences, such as history, art or architecture

Weather comes from Open-Meteo for the selected dates, using stored `weather_tags` to match landmarks to forecast conditions.

## Output

For each day, Tripwright shows landmarks in visiting order with planned arrival and departure times, walking or transit legs, short descriptions with links to source records, opening hours when known, forecast conditions and weather warnings. Exports use the same code-computed plan data as the web view.

## Data

Open data only:

- OpenStreetMap: landmarks, locations, tags and opening hours
- Wikipedia/Wikivoyage: descriptions, names and enrichment metadata
- GTFS via OpenTripPlanner: public transport stops, lines and timetables
- Open-Meteo: forecasts

Licence attribution is part of the design; see [docs/risks.md](docs/risks.md) for items still to confirm.

## Documentation

- [Current project status](docs/status.md)
- [Architecture](docs/architecture.md)
- [Requirements](docs/requirements.md)
- [Original idea](docs/concept.md)
- [Risks and open questions](docs/risks.md)
