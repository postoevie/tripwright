# 1. Create snapshot db creation script - Done. (`create_staging_table` in `attractions_db.py`)
# 2. Explore osm pbf and create extraction script - Done. (`extract_from_osm` from `attractions_providers.py`)
# 3. Create script to insert extracted attractions into staging table - Done.  (`insert_staging_db` from `attractions_db.py`)
# 4. Create staging table enrichment script - Done. (skill - `Enrich`) 
# 5. Create script which upserts staging table into the main one - Done. (`upsert_attractions` from `attractions_db.py`)

import xml.etree.ElementTree as ET
import time
import json
import sqlite3
import subprocess
from scripts.attractions_providers import extract_from_osm
from scripts.attractions_db import create_db, create_staging_table, insert_staging_db, upsert_attractions
from scripts.prefill_wikipedia import prefill_attractions
from scripts.apply_defaults import apply_defaults

db_path = "tmp/attractions.sqlite"

def populate_db_from_osm(city: str, country: str, osm_filepath: str):

  # Extract attractions
  root = ET.parse(osm_filepath).getroot()
  run_id = f"run_{str(int(time.time() * 1000))}"
  extraction_stats = {}
  attractions = extract_from_osm(root, city, country, stats=extraction_stats)

  # Prefill before insert so only rows with a valid summary reach staging.
  attractions, prefill_stats = prefill_attractions(attractions)

  # Create staging table
  conn = sqlite3.connect(db_path)
  try:
    create_db(conn=conn)
    create_staging_table(conn=conn, run_id=run_id)
    insert_staging_db(conn=conn, run_id=run_id, src="osm", attractions=attractions)
    conn.commit()
  except Exception as err:
    print(f"Database exception {err=}, {type(err)=}")
    return
  finally:
    conn.close()

  print(
    f"Staging db created for run id {run_id}; "
    f"skipped_no_wikipedia={extraction_stats.get('skipped_no_wikipedia', 0)}; "
    f"prefill={json.dumps(prefill_stats, ensure_ascii=False)}"
  )
  
  # Enrich stage: the skill fills the four classification columns from staged data.
  table = f"staging_{run_id}"
  values_path = f"tmp/enrichment_{run_id}.json"
  try:
    proc = subprocess.Popen(
      ["opencode", "run", "--format", "json",
       f"enrich database:{db_path} table:{table} run_id:{run_id} values:{values_path}"],
      stdout=subprocess.PIPE,
      text=True
    )
    # Stream the agent's JSON-lines output so the run is visible as it happens.
    for line in proc.stdout:
      print(line, end="", flush=True)
    proc.wait()
    if proc.returncode != 0:
      print(f"Enrich stage failed with exit code {proc.returncode}")
  except OSError as err:
    print(f"Enrich stage could not start: {err}")

  # Guarantee: any field the enrich skill left empty gets a safe default,
  # then copy the finished staging rows into the shared table and drop staging.
  conn = sqlite3.connect(db_path)
  try:
    updated = apply_defaults(conn, table)
    upsert_attractions(conn, run_id)
    conn.commit()
    main_rows = conn.execute("SELECT COUNT(*) FROM attractions").fetchone()[0]
  finally:
    conn.close()
  print(json.dumps({"defaults_applied": updated, "table": table, "attractions_rows": main_rows}))


if __name__ == "__main__":
  import argparse
  parser = argparse.ArgumentParser()
  parser.add_argument("--city", required=True)
  parser.add_argument("--country", required=True)
  parser.add_argument("--osm_filepath", required=True)
  args = parser.parse_args()
  populate_db_from_osm(args.city, args.country, args.osm_filepath)