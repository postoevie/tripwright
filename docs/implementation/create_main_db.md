Document describes the shape of the shared database with attractions. Empty `TEXT` values mean the source has no value for that field.

| Field | Type | Possible values | Short description |
|-------|------|-----------------|-------------------|
| `id` | TEXT | Stable string, e.g. `osm:123`, `traveltype:abc` | Internal key used by candidate snapshots and saved plans. |
| `source` | TEXT | `osm`, `traveltype`, `manual` | Adapter that supplied the row. |
| `osm_id` | TEXT | OSM node id or empty | Source id used for deduplication and OSM links. |
| `traveltype_id` | TEXT | Traveltype id or empty | Source id used for deduplication. |
| `name` | TEXT | Local name as written in the source | Original attraction name. |
| `name_en` | TEXT | English or Latin name, or empty | Name used in the English plan when available. |
| `city` | TEXT | City name | Hard-filter key for candidate selection. |
| `country` | TEXT | Country name or code | Hard-filter key for candidate selection. |
| `area` | TEXT | District or neighborhood, or empty | Area shown in compact candidate rows. |
| `lat` | REAL | `-90` to `90` | Latitude. |
| `lon` | REAL | `-180` to `180` | Longitude. |
| `importance` | INTEGER | `1` local, `2` notable, `3` must-see | Deterministic priority signal. |
| `opening_hours` | TEXT | Opening-hours string or empty | Hours checked by the route checker. |
| `ave_visiting_time` | INTEGER | Minutes: `20`, `30`, `45`, `60`, `90`, `120`, `240` | Expected visit duration. |
| `topics` | TEXT | CSV, max 5; `history`, `science`, `architecture`, `technology`, `art`, `nightlife`, `culture`, or custom values | Topic-match input. |
| `weather_tags` | TEXT | CSV of `indoor`, `covered`, `rain_ok`, `shade`, `outdoor` | Weather-fit input. |
| `wikidata_id` | TEXT | Wikidata `Q...` id or empty | Wikidata identifier from the Wikipedia summary. |
| `description` | TEXT | Short text or empty | Brief “what it is and why to visit” text. |
| `source_links` | TEXT | CSV of URLs | Source records used for the row. |


Note: `create_db` from `scripts/attractions_db.py`