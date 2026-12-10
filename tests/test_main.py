import json
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock, patch

import main
from scripts.attractions_db import create_db
from scripts.attractions_providers import Attraction
from scripts.cli import ingest as ingest_module
from scripts.cli.snapshot import create_optimizer_snapshot
from scripts.plan_models import PlanInputError


def fake_process():
  proc = MagicMock()
  proc.stdout = iter(["{\"type\":\"step\"}\n"])
  proc.returncode = 0
  return proc


class MainOrderTests(unittest.TestCase):
  def test_prefill_runs_before_insert(self):
    calls = []
    extracted = Attraction(
      id="1",
      lat="44.8",
      lon="20.5",
      name="Test",
      name_en="Test EN",
      city="Belgrade",
      country="Serbia",
      wikipedia_lang="sr",
      wikipedia_title="Test",
    )
    prefilled = [replace(extracted, description="Prefilled description")]
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = (0,)

    def record(name):
      def side_effect(*args, **kwargs):
        calls.append(name)
      return side_effect

    def fake_prefill(attractions):
      calls.append("prefill")
      return prefilled, {"staged": 1}

    with patch.object(ingest_module.ET, "parse"), \
         patch.object(ingest_module, "extract_from_osm", return_value=[extracted]), \
         patch.object(ingest_module, "prefill_attractions", side_effect=fake_prefill), \
         patch.object(ingest_module.sqlite3, "connect", return_value=conn), \
         patch.object(ingest_module, "create_db", side_effect=record("create_db")), \
         patch.object(ingest_module, "create_staging_table", side_effect=record("create_staging")), \
         patch.object(ingest_module, "insert_staging_db", side_effect=record("insert")) as insert, \
         patch.object(ingest_module.subprocess, "Popen", return_value=fake_process()), \
         patch.object(ingest_module, "apply_defaults", return_value=0), \
         patch.object(ingest_module, "upsert_attractions"), \
         patch("builtins.print"):
      ingest_module.populate_db_from_osm("Belgrade", "Serbia", "tmp/attractions.xml")

    self.assertEqual(calls, ["prefill", "create_db", "create_staging", "insert"])
    self.assertEqual(insert.call_args.kwargs["attractions"], prefilled)

  def test_defaults_are_applied_after_enrich(self):
    calls = []
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = (0,)

    def record(name):
      def side_effect(*args, **kwargs):
        calls.append(name)
      return side_effect

    def fake_popen(cmd, **kwargs):
      calls.append("enrich")
      return fake_process()

    with patch.object(ingest_module.ET, "parse"), \
         patch.object(ingest_module, "extract_from_osm", return_value=[]), \
         patch.object(ingest_module, "prefill_attractions", return_value=([], {})), \
         patch.object(ingest_module.sqlite3, "connect", return_value=conn), \
         patch.object(ingest_module, "create_db"), \
         patch.object(ingest_module, "create_staging_table"), \
         patch.object(ingest_module, "insert_staging_db"), \
         patch.object(ingest_module.subprocess, "Popen", side_effect=fake_popen) as popen, \
         patch.object(ingest_module, "apply_defaults", return_value=0, side_effect=record("defaults")) as defaults, \
         patch.object(ingest_module, "upsert_attractions", side_effect=record("upsert")) as upsert, \
         patch("builtins.print"):
      ingest_module.populate_db_from_osm("Belgrade", "Serbia", "tmp/attractions.xml")

    self.assertEqual(calls, ["enrich", "defaults", "upsert"])
    table = defaults.call_args.args[1]
    self.assertTrue(table.startswith("staging_run_"))
    cmd = popen.call_args.args[0]
    self.assertIn("--format", cmd)
    self.assertIn("json", cmd)
    self.assertIn(f"table:{table}", cmd[-1])
    run_id = table.replace("staging_", "", 1)
    self.assertIn(f"run_id:{run_id}", cmd[-1])
    self.assertIn(f"values:tmp/enrichment_{run_id}.json", cmd[-1])
    self.assertIn(f"database:tmp/attractions.sqlite", cmd[-1])
    self.assertIs(popen.call_args.kwargs["stdout"], ingest_module.subprocess.PIPE)
    self.assertTrue(popen.call_args.kwargs["text"])
    self.assertEqual(upsert.call_args.args[1], table.replace("staging_", "", 1))

  def test_uses_configured_paths_and_creates_run_dir(self):
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = (0,)

    with patch.object(ingest_module.ET, "parse"), \
         patch.object(ingest_module, "extract_from_osm", return_value=[]), \
         patch.object(ingest_module, "prefill_attractions", return_value=([], {})), \
         patch.object(ingest_module.sqlite3, "connect", return_value=conn) as connect, \
         patch.object(ingest_module, "create_db"), \
         patch.object(ingest_module, "create_staging_table"), \
         patch.object(ingest_module, "insert_staging_db"), \
         patch.object(ingest_module.subprocess, "Popen", return_value=fake_process()) as popen, \
         patch.object(ingest_module, "apply_defaults", return_value=0), \
         patch.object(ingest_module, "upsert_attractions"), \
         patch.object(ingest_module.Path, "mkdir") as mkdir, \
         patch("builtins.print"):
      ingest_module.populate_db_from_osm(
        "Belgrade",
        "Serbia",
        "tmp/attractions.xml",
        db_path="data/custom.sqlite",
        run_dir="data/runs/run-1",
        run_id="run_custom",
      )

    mkdir.assert_any_call(parents=True, exist_ok=True)
    connect.assert_called_with(ingest_module.Path("data/custom.sqlite"))
    cmd = popen.call_args.args[0][-1]
    self.assertIn("database:data/custom.sqlite", cmd)
    self.assertIn("run_id:run_custom", cmd)
    self.assertIn("values:data/runs/run-1/enrichment_run_custom.json", cmd)


class OptimizerSnapshotTests(unittest.TestCase):
  """Stage C input for the optimizer, built from a real SQLite file."""

  def setUp(self):
    self.tmp = tempfile.TemporaryDirectory()
    self.addCleanup(self.tmp.cleanup)
    self.db_path = Path(self.tmp.name) / "attractions.sqlite"
    conn = sqlite3.connect(self.db_path)
    create_db(conn)
    self._insert(conn, "osm:1", "Mo-Fr 09:00-17:00", importance=5, topics="history")
    self._insert(conn, "osm:2", "24/7", importance=3, topics="art")
    self._insert(conn, "osm:3", "Sa-Su 10:00-18:00", importance=4, topics="history")
    self._insert(conn, "osm:4", "Mo 08:00-12:00,14:00-18:00", importance=4)
    conn.commit()
    conn.close()

  def _insert(self, conn, id, opening_hours, importance, topics="history"):
    conn.execute(
      """INSERT INTO attractions
      (id, source, name, name_en, city, country, area, lat, lon, importance,
       opening_hours, ave_visiting_time, topics, weather_tags, description, source_links)
      VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
      (id, "osm", f"N{id}", f"N{id}", "Belgrade", "Serbia", "a", 44.8, 20.5,
       importance, opening_hours, 30, topics, "outdoor", "d", "l"),
    )

  def _request(self, dates=("2026-06-01", "2026-06-06"), topics=("history",)):
    return {
      "city": "Belgrade",
      "country": "Serbia",
      "dates": list(dates),
      "start_lat": 44.81622,
      "start_lon": 20.46030,
      "pace": "moderate",
      "topics": list(topics),
    }

  def test_builds_one_snapshot_per_date(self):
    payload = create_optimizer_snapshot(self.db_path, self._request())

    self.assertEqual([day["date"] for day in payload["days"]],
                     ["2026-06-01", "2026-06-06"])
    # Monday: weekend-only attraction is hard-filtered out.
    monday_ids = [c["id"] for c in payload["days"][0]["candidates"]]
    self.assertNotIn("osm:3", monday_ids)
    # Saturday: weekday-only attraction is hard-filtered out.
    saturday_ids = [c["id"] for c in payload["days"][1]["candidates"]]
    self.assertNotIn("osm:1", saturday_ids)
    self.assertIn("osm:3", saturday_ids)

  def test_payload_carries_start_point_budget_and_unknown_weather(self):
    payload = create_optimizer_snapshot(self.db_path, self._request())

    self.assertEqual(payload["start_point"], {"lat": 44.81622, "lon": 20.46030})
    self.assertEqual(payload["pace"], "moderate")
    self.assertEqual(payload["budget"], {"day_minutes": 420, "max_stops": 6})
    for day in payload["days"]:
      self.assertEqual(day["weather"]["status"], "unknown")
      self.assertFalse(day["weather"]["bad_weather"])

  def test_work_days_are_serialized_and_unknown_stays_none(self):
    payload = create_optimizer_snapshot(self.db_path, self._request())

    candidates = {c["id"]: c for c in payload["days"][0]["candidates"]}
    self.assertEqual(
      candidates["osm:1"]["work_days"][0],
      {"weekday": 0, "open_minute": 540, "close_minute": 1020},
    )
    # Lunch-break hours are unsupported: kept as unknown, not dropped.
    self.assertIn("osm:4", candidates)
    self.assertIsNone(candidates["osm:4"]["work_days"])

  def test_writes_json_file(self):
    out = Path(self.tmp.name) / "runs" / "snapshot.json"

    payload = create_optimizer_snapshot(self.db_path, self._request(), snapshot_path=out)

    self.assertTrue(out.exists())
    self.assertEqual(json.loads(out.read_text()), payload)

  def test_returns_contract_fields_only(self):
    payload = create_optimizer_snapshot(self.db_path, self._request())

    candidate = payload["days"][0]["candidates"][0]
    for forbidden in ("description", "source_links"):
      self.assertNotIn(forbidden, candidate)

  def test_invalid_request_raises_before_touching_db(self):
    request = self._request()
    request["dates"] = []

    with self.assertRaises(PlanInputError):
      create_optimizer_snapshot(self.db_path, request)


if __name__ == "__main__":
  unittest.main()
