import sqlite3
import sys
import unittest
from pathlib import Path

from scripts.attractions_db import create_db, create_staging_table, insert_staging_db, upsert_attractions
from scripts.attractions_providers import Attraction

class AttractionsDbTests(unittest.TestCase):
  def setUp(self):
    self.conn = sqlite3.connect(":memory:")

  def tearDown(self):
    self.conn.close()

  def table_names(self) -> set[str]:
    rows = self.conn.execute(
      "SELECT name FROM sqlite_master WHERE type = 'table'"
    ).fetchall()
    return {row[0] for row in rows}

  def index_names(self) -> set[str]:
    rows = self.conn.execute(
      "SELECT name FROM sqlite_master WHERE type = 'index'"
    ).fetchall()
    return {row[0] for row in rows}

  def columns(self, table: str) -> set[str]:
    rows = self.conn.execute(f'PRAGMA table_info("{table}")').fetchall()
    return {row[1] for row in rows}

  def test_create_db_creates_table_and_index(self):
    create_db(self.conn)
    create_db(self.conn)

    self.assertIn("attractions", self.table_names())
    self.assertIn("attractions_id", self.index_names())

  def test_create_db_keeps_main_schema_unchanged(self):
    create_db(self.conn)

    columns = self.columns("attractions")
    for column in ("wikipedia_lang", "wikipedia_title", "tourism_tag"):
      self.assertNotIn(column, columns)

  def test_create_staging_table_creates_run_table(self):
    create_staging_table(self.conn, "run_1")

    self.assertIn("staging_run_1", self.table_names())

  def test_create_staging_table_adds_staging_only_columns(self):
    create_db(self.conn)
    create_staging_table(self.conn, "run_1")

    staging_columns = self.columns("staging_run_1")
    for column in ("wikipedia_lang", "wikipedia_title", "tourism_tag"):
      self.assertIn(column, staging_columns)
      self.assertNotIn(column, self.columns("attractions"))

  def test_create_staging_table_replaces_existing_run_table(self):
    create_staging_table(self.conn, "run_1")
    insert_staging_db(
      self.conn,
      "run_1",
      "osm",
      [
        Attraction(
          id="42",
          lat="44.8",
          lon="20.5",
          name="Test place",
          name_en="Test place",
          city="Belgrade",
          country="Serbia",
        )
      ],
    )

    create_staging_table(self.conn, "run_1")

    count = self.conn.execute(
      "SELECT count(*) FROM staging_run_1"
    ).fetchone()[0]
    self.assertEqual(count, 0)

  def test_create_staging_table_rejects_invalid_run_id(self):
    for run_id in ("", "bad-id", "bad id", "bad;drop"):
      with self.subTest(run_id=run_id):
        with self.assertRaises(ValueError):
          create_staging_table(self.conn, run_id)

  def test_insert_staging_db_inserts_osm_row(self):
    create_staging_table(self.conn, "run_1")
    insert_staging_db(
      self.conn,
      "run_1",
      "osm",
      [
        Attraction(
          id="42",
          lat="44.8",
          lon="20.5",
          name="St. Mark's Church",
          name_en=None,
          city="Belgrade",
          country="Serbia",
          wikipedia="sr:Свети Марко",
          wikipedia_lang="sr",
          wikipedia_title="Свети Марко",
          tourism="church",
          opening_hours="08:00-18:00",
          wikidata="Q123",
          description="Prefilled description",
          source_links="https://sr.wikipedia.org/wiki/Свети_Марко",
        )
      ],
    )

    row = self.conn.execute(
      """
      SELECT id, source, osm_id, traveltype_id, name, name_en,
             city, country, lat, lon, opening_hours, wikidata_id,
             description, source_links, wikipedia_lang, wikipedia_title, tourism_tag
      FROM staging_run_1
      """
    ).fetchone()

    self.assertEqual(
      row,
      (
        "osm:42",
        "osm",
        "42",
        None,
        "St. Mark's Church",
        None,
        "Belgrade",
        "Serbia",
        44.8,
        20.5,
        "08:00-18:00",
        "Q123",
        "Prefilled description",
        "https://sr.wikipedia.org/wiki/Свети_Марко",
        "sr",
        "Свети Марко",
        "church",
      ),
    )

    count = self.conn.execute(
      "SELECT count(*) FROM staging_run_1 WHERE wikipedia_title <> ''"
    ).fetchone()[0]
    self.assertEqual(count, 1)

  def test_insert_staging_db_inserts_traveltype_row(self):
    create_staging_table(self.conn, "run_1")
    insert_staging_db(
      self.conn,
      "run_1",
      "traveltype",
      [
        Attraction(
          id="abc",
          lat="44.8",
          lon="20.5",
          name="Test place",
          name_en="Test place",
          city="Belgrade",
          country="Serbia",
        )
      ],
    )

    row = self.conn.execute(
      """
      SELECT id, source, osm_id, traveltype_id,
             opening_hours, wikidata_id, description, source_links,
             wikipedia_lang, wikipedia_title, tourism_tag
      FROM staging_run_1
      """
    ).fetchone()
    self.assertEqual(
      row,
      ("traveltype:abc", "traveltype", None, "abc", "", "", "", "", "", "", ""),
    )

  def test_insert_staging_db_rejects_invalid_source(self):
    attraction = Attraction(
      id="42",
      lat="44.8",
      lon="20.5",
      name="Test place",
      name_en="Test place",
      city="Belgrade",
      country="Serbia",
    )

    with self.assertRaises(ValueError):
      insert_staging_db(self.conn, "run_1", "google", [attraction])

  def test_insert_staging_db_ignores_empty_input(self):
    insert_staging_db(self.conn, "run_1", "osm", [])
    self.assertNotIn("staging_run_1", self.table_names())

  def test_upsert_staging_db(self):
    create_db(self.conn)
    create_staging_table(self.conn, "run_1")
    insert_staging_db(
      self.conn,
      "run_1",
      "osm",
      [
        Attraction(
          id="42",
          lat="44.8",
          lon="20.5",
          name="St. Mark's Church",
          name_en=None,
          city="Belgrade",
          country="Serbia",
        )
      ],
    )

    # Insert
    upsert_attractions(self.conn, "run_1")

    row = self.conn.execute("select id, source, osm_id, name, city, country, lat, lon from attractions").fetchone()

    self.assertEqual(row, ("osm:42", "osm", "42", "St. Mark's Church", "Belgrade", "Serbia", 44.8, 20.5))

    main_columns = self.columns("attractions")
    for column in ("wikipedia_lang", "wikipedia_title", "tourism_tag"):
      self.assertNotIn(column, main_columns)

    # Update
    create_staging_table(self.conn, "run_1")
    insert_staging_db(
      self.conn,
      "run_1",
      "osm",
      [
        Attraction(
          id="42",
          lat="44.8",
          lon="20.5",
          name="St. Mark's Church",
          name_en=None,
          city="Belgrade",
          country="Serbia",
        )
      ],
    )

    row = self.conn.execute("select id, source, osm_id, name, city, country, lat, lon from attractions").fetchall()

    self.assertEqual(row, [("osm:42", "osm", "42", "St. Mark's Church", "Belgrade", "Serbia", 44.8, 20.5)])

if __name__ == "__main__":
  unittest.main()
