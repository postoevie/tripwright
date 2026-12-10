"""Ingest flow: build the attraction catalog from an OSM extract.

Steps: extract from OSM -> Wikipedia prefill -> staging insert -> enrich skill
-> defaults -> upsert into the shared `attractions` table.
"""

import xml.etree.ElementTree as ET
import time
import json
import sqlite3
import subprocess
from pathlib import Path

from scripts.attractions_providers import extract_from_osm
from scripts.attractions_db import (
  create_db,
  create_staging_table,
  insert_staging_db,
  upsert_attractions,
)
from scripts.prefill_wikipedia import prefill_attractions
from scripts.apply_defaults import apply_defaults
from scripts.cli.defaults import DEFAULT_DB_PATH, DEFAULT_RUN_DIR


def populate_db_from_osm(
  city: str,
  country: str,
  osm_filepath: str,
  db_path: str = DEFAULT_DB_PATH,
  run_dir: str = DEFAULT_RUN_DIR,
  run_id: str | None = None,
):
  db_path = Path(db_path)
  run_dir = Path(run_dir)
  run_dir.mkdir(parents=True, exist_ok=True)
  db_path.parent.mkdir(parents=True, exist_ok=True)

  # Extract attractions
  root = ET.parse(osm_filepath).getroot()
  run_id = run_id or f"run_{str(int(time.time() * 1000))}"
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
  values_path = run_dir / f"enrichment_{run_id}.json"
  try:
    proc = subprocess.Popen(
      ["opencode", "run", "--format", "json",
       f"enrich database:{db_path.as_posix()} table:{table} run_id:{run_id} values:{values_path.as_posix()}"],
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
