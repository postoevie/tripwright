import sqlite3
import re
from .attractions_providers import Attraction

def create_staging_table(conn: sqlite3.Connection, run_id: str):
  if not re.fullmatch(r"[A-Za-z0-9_]+", run_id):
    raise ValueError("Invalid Run ID")
  conn.execute(f"""
  DROP TABLE IF EXISTS staging_{run_id}
  """)
  conn.execute(_get_staging_table_create_sql(table_name=f"staging_{run_id}"))

def create_db(conn: sqlite3.Connection):
  conn.execute(_get_table_create_sql(table_name="attractions"))
  conn.execute("""
  CREATE UNIQUE INDEX IF NOT EXISTS attractions_id ON attractions(id)
  """)

def _get_table_create_sql(table_name: str) -> str:
  return f"""
  CREATE TABLE IF NOT EXISTS {table_name} (
    id text,
    source text,
    osm_id text,
    traveltype_id text,
    name text,
    name_en text,
    city text,
    country text,
    area text,
    lat real,
    lon real,
    importance integer,
    opening_hours text,
    ave_visiting_time integer,
    topics text,
    weather_tags text,
    wikidata_id text,
    description text,
    source_links text
  )
  """

def _get_staging_table_create_sql(table_name: str) -> str:
  return f"""
  CREATE TABLE IF NOT EXISTS {table_name} (
    id text,
    source text,
    osm_id text,
    traveltype_id text,
    name text,
    name_en text,
    city text,
    country text,
    area text,
    lat real,
    lon real,
    importance integer,
    opening_hours text,
    ave_visiting_time integer,
    topics text,
    weather_tags text,
    wikidata_id text,
    description text,
    source_links text,
    wikipedia_lang TEXT,
    wikipedia_title TEXT,
    tourism_tag TEXT
  )
  """

def insert_staging_db(
  conn: sqlite3.Connection,
  run_id: str,
  src: str,
  attractions: list[Attraction],
):
  if not attractions:
    return
  if not re.fullmatch(r"[A-Za-z0-9_]+", run_id):
    raise ValueError("Invalid Run ID")
  if src not in {"osm", "traveltype", "manual"}:
    raise ValueError("Invalid source")

  rows = []
  for a in attractions:
    rows.append((
      f"{src}:{a.id}",
      src,
      a.id if src == "osm" else None,
      a.id if src == "traveltype" else None,
      a.name,
      a.name_en,
      a.city,
      a.country,
      None,
      a.lat,
      a.lon,
      a.opening_hours,
      a.wikidata,
      a.description,
      a.source_links,
      a.wikipedia_lang,
      a.wikipedia_title,
      a.tourism,
    ))

  conn.executemany(
    f"""
    INSERT INTO staging_{run_id} (
      id, source, osm_id, traveltype_id, name, name_en, city, country,
      area, lat, lon, opening_hours, wikidata_id, description, source_links,
      wikipedia_lang, wikipedia_title, tourism_tag
    )
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """,
    rows,
  )

def upsert_attractions(conn: sqlite3.Connection, run_id: str):
  if not re.fullmatch(r"[A-Za-z0-9_]+", run_id):
    raise ValueError("Invalid Run ID")
  conn.execute(f"""
  insert into attractions (
    id, source, osm_id, traveltype_id, name, name_en, city, country,
    area, lat, lon, importance, opening_hours, ave_visiting_time,
    topics, weather_tags, wikidata_id, description, source_links
  )
  select
    id, source, osm_id, traveltype_id, name, name_en, city, country,
    area, lat, lon, importance, opening_hours, ave_visiting_time,
    topics, weather_tags, wikidata_id, description, source_links
  from staging_{run_id}
  where true
  on conflict(id) do update set
    source=excluded.source,
    osm_id=excluded.osm_id,
    traveltype_id=excluded.traveltype_id,
    name=excluded.name,
    name_en=excluded.name_en,
    city=excluded.city,
    country=excluded.country,
    area=excluded.area,
    lat=excluded.lat,
    lon=excluded.lon,
    importance=excluded.importance,
    opening_hours=excluded.opening_hours,
    ave_visiting_time=excluded.ave_visiting_time,
    topics=excluded.topics,
    weather_tags=excluded.weather_tags,
    wikidata_id=excluded.wikidata_id,
    description=excluded.description,
    source_links=excluded.source_links
  """)
  conn.execute(f"drop table staging_{run_id}")

if __name__ == "__main__":
  import sys
  try:
    with sqlite3.connect(str(sys.argv[1])) as conn:
      create_db(conn)
  except IndexError:
    print("Enter database path please")
