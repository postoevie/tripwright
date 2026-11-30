
This is implementation plan of the "store attractions in db" stage from `../arhictecture.md` 

Prerequisites: main attractions table is created.

Expected behaviour: to map OSM pbf, traveltype or manual input to staged rows with name, location, source id, city/country, save to staging table, enrich and commit to the main db.

Algo: 
1. Create a snapshot db: sql file with same way as main db was created so it has the same shape as the main db. 
2. Extract a list of attractions from data providers (OSM bfs or traveltype API)
3. Fill the snapshot db 
4. Enrich the snapshot 
5. Upsert the snapshot to the main db

Plan:

1. Create snapshot db creation script - Done. (`create_staging_table` in `attractions_db.py`)
2. Explore osm pbf and create extraction script - Done. (`extract_from_osm` from `attractions_providers.py`)
3. Create script to insert extracted attractions into staging table - Done.  (`insert_staging_db` from `attractions_db.py`)
4. Create staging table enrichment script - Done. (skill - `Enrich`) 
5. Create script which upserts staging table into the main one - Done. (`upsert_attractions` from `attractions_db.py`)
6. Build the whole adding-attractions pipeline.

Note: steps 2–4 are revised by [adding_enriched_attractions.md](adding_enriched_attractions.md): Wikipedia lookup moves into prefill, and enrich only classifies staged rows.