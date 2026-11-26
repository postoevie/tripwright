# Open questions and risks

## Resolved

| # | Question | Decision |
|---|----------|----------|
| 1 | Use Google Maps data? | No: its terms restrict storing results and it has no offline transit. Manual reference only when checking results by hand |
| 2 | Is there a GTFS feed for Belgrade? | Yes: city feed on data.gov.rs, indexed by Transitland (licence and freshness to confirm, see U3) |
| 3 | Routing engine | OpenTripPlanner: walking and GTFS transit in one query (see architecture.md) |
| 4 | Attractions store | One shared SQLite table; Extract → Enrich → Commit in staging, no per-city store (see architecture.md) |
| 5 | Weather input | Derived from the date via Open-Meteo, not entered by the user |
| 6 | Already visited | Omitted from request and filters for now |
| 7 | LLM scope | Rerank returns ids only; Critic reviews only; source descriptions stay out of prompts |

## Unresolved

| # | Risk or question | Why it matters | Next step |
|---|------------------|----------------|-----------|
| U1 | Coverage of landmarks, opening hours and enrichment metadata for the chosen city | Fallbacks will be applied though |
| U3 | Licence and freshness of the Belgrade GTFS feed | Reuse and correct timetables | Read data.gov.rs licence; check feed dates |
| U4 | Licence obligations: OSM (ODbL), Wikipedia/Wikivoyage (CC BY-SA), Open-Meteo terms | Affects what can be published | Read each licence |
| U5 | Do offline map apps (Organic Maps, OsmAnd) import the exported GPX/KML as expected? | The offline export depends on it | Test with a sample file |
| U6 | Place names mix Cyrillic and Latin in Serbian data | Matching places across sources can fail | Test name matching |
| U7 | Limits for each pace level (candidate N, day length, stops, walking distance) | Candidate cut and checker need exact numbers | Set initial values and tune on test queries |
| U8 | OpenTripPlanner matrix latency for top-N candidates | A 3-day plan must return within 60 seconds; matrix calls may dominate | Benchmark the matrix for N from each pace level with the saved graph |
| U9 | Duplicate landmarks across OSM and traveltype | Commit upsert may keep two ids for one place, skewing scores and the route | Test dedupe on the Belgrade overlap using osm/traveltype ids |
| U10 | Value of the optional LLM rerank | Extra call adds latency and cost; it may not improve the shortlist over the deterministic score | A/B in eval with rerank on and off |
