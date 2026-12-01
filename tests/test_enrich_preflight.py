import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / ".agents/skills/enrich/scripts/check_enrichment_needed.py"
)
INPUT_COLUMNS = (
    "id", "name", "name_en", "description", "tourism_tag",
    "opening_hours", "city", "country",
)
INPUT_FIELDS = set(INPUT_COLUMNS)
COLUMNS = (
    *INPUT_COLUMNS,
    "source_links",
    "importance", "ave_visiting_time", "topics", "weather_tags",
)


class CheckEnrichmentNeededTests(unittest.TestCase):
    def setUp(self):
        self.original_cwd = os.getcwd()
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.addCleanup(os.chdir, self.original_cwd)
        root = Path(self.tempdir.name)
        (root / "tmp").mkdir()
        os.chdir(root)

        self.conn = sqlite3.connect(root / "tmp" / "test.sqlite")
        self.addCleanup(self.conn.close)
        self.conn.execute(
            f'CREATE TABLE staging_run_1 ({", ".join(f"{column} text" for column in COLUMNS)})'
        )
        self.conn.executemany(
            f'INSERT INTO staging_run_1 ({", ".join(COLUMNS)}) '
            f'VALUES ({", ".join("?" for _ in COLUMNS)})',
            [
                (
                    "osm:1", "Gallery", "Gallery", "A gallery", "gallery",
                    "", "Belgrade", "Serbia", "source-url", None, None, None, None,
                ),
                (
                    "osm:2", "Museum", "Museum", "A museum", "museum",
                    "", "Belgrade", "Serbia", "other-url", 2, 90, "art", "indoor",
                ),
            ],
        )
        self.conn.commit()

    def run_preflight(self):
        result = subprocess.run(
            [
                sys.executable, str(SCRIPT),
                "--db", "tmp/test.sqlite",
                "--table", "staging_run_1",
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_emits_only_inference_inputs_for_incomplete_rows(self):
        payload = self.run_preflight()

        self.assertEqual(payload["action"], "run")
        self.assertEqual(payload["needs_enrichment"], 1)
        self.assertEqual(len(payload["rows"]), 1)
        row = payload["rows"][0]
        self.assertEqual(set(row), INPUT_FIELDS)
        self.assertEqual(row["id"], "osm:1")
        self.assertEqual(row["description"], "A gallery")
        self.assertEqual(row["tourism_tag"], "gallery")

    def test_skips_when_all_enrichment_fields_are_filled(self):
        self.conn.execute(
            "UPDATE staging_run_1 "
            "SET importance = 1, ave_visiting_time = 30, topics = 'culture', "
            "weather_tags = 'rain_ok' WHERE id = 'osm:1'"
        )
        self.conn.commit()

        payload = self.run_preflight()

        self.assertEqual(payload["action"], "skip")
        self.assertEqual(payload["needs_enrichment"], 0)
        self.assertEqual(payload["rows"], [])

    def test_accepts_allowed_root_outside_tmp(self):
        root = Path.cwd() / "data"
        root.mkdir()
        db_path = root / "test.sqlite"
        conn = sqlite3.connect(db_path)
        conn.execute(f'CREATE TABLE staging_run_1 ({", ".join(f"{column} text" for column in COLUMNS)})')
        conn.commit()
        conn.close()

        result = subprocess.run(
            [
                sys.executable, str(SCRIPT),
                "--db", str(db_path),
                "--table", "staging_run_1",
                "--allowed-root", str(root),
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["action"], "halt")


if __name__ == "__main__":
    unittest.main()
