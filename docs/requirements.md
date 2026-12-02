# Requirements

Crucial requirements only.

## Functional

| ID | Requirement |
|----|-------------|
| F1 | In a web app, the user enters city, dates, a start point (where they stay), topics and pace (relaxed, moderate, intensive). A trip is 1 to 5 days. Weather is not entered by the user. |
| F2 | The web app shows a plan with one route per day on a map: landmarks in visiting order with planned arrival and departure times. |
| F3 | Each leg between stops is on foot or by public transport; transit legs show line, boarding stop and departure time. |
| F4 | Each landmark has a short description with a link to its source record. |
| F5 | Landmarks are chosen to match the selected topics; the same request with different topics gives a different plan. |
| F6 | A day is accepted only if every landmark with known working hours is open at its planned time, every leg fits between visits, and the day stays within the pace limits. |
| F7 | Weather is derived from the date via Open-Meteo. The candidate score includes weather fit from stored `weather_tags`, so outdoor landmarks are preferred on good-weather days; if they do not fit, they stay in the plan with a warning. Every day shows its forecast, and outdoor landmarks on bad-weather days get a warning. A day has bad weather if precipitation probability is 60% or more, precipitation is 5 mm or more, maximum temperature is 35 °C or more, minimum temperature is -35 °C or less, or wind is 50 km/h or more (initial values, set in config). For dates beyond the forecast range the plan states that weather is unknown. |
| F8 | If no plan satisfies the constraints, the system says which constraint failed instead of returning a broken plan. |
| F9 | Each day's route can be exported as GPX/KML and PDF. |
| F10 | Each day starts and ends at the user's start point. |
| F11 | A plan cannot be edited; to change it, the user changes the input and generates a new plan. |
| F12 | The plan is in English. Place names use the English or Latin name when the source has one, otherwise the original. |
| F13 | Each landmark shows its working hours when they are known, with a note that they may be outdated and should be checked before the visit. |

## Non-functional

| ID | Requirement |
|----|-------------|
| N1 | Only open data sources are used, and their licence attribution is shown. |
| N2 | Every fact in the plan comes from SQLite, OpenTripPlanner or Open-Meteo; the LLM rerank returns ids only and the critic returns feedback only. |
| N3 | Constraint checks run in code in the Optimize route step, not in the LLM. |
| N4 | The full evaluation query set runs by command and reports the metrics in concept.md, with and without the critic. CI runs checker unit tests and a few queries against saved routing responses on every change. |
| N5 | The exported files open in at least one offline map app (Organic Maps or OsmAnd). |
| N6 | A plan for a 3-day trip is returned within 60 seconds, with progress shown while it is generated. |
| N7 | Before any LLM call, stored rows are filtered to the requested city and cut to top-N, where N comes from pace; an optional rerank sees only shortlist rows with id, name, importance, topics, average time, weather tags and area. |
| N8 | Attractions are stored once; rows enter only after staging and enrichment, deduped by osm/traveltype ids in one transactional upsert. |
