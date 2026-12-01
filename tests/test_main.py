import unittest
from dataclasses import replace
from unittest.mock import MagicMock, patch

import main
from scripts.attractions_providers import Attraction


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

    with patch.object(main.ET, "parse"), \
         patch.object(main, "extract_from_osm", return_value=[extracted]), \
         patch.object(main, "prefill_attractions", side_effect=fake_prefill), \
         patch.object(main.sqlite3, "connect", return_value=conn), \
         patch.object(main, "create_db", side_effect=record("create_db")), \
         patch.object(main, "create_staging_table", side_effect=record("create_staging")), \
         patch.object(main, "insert_staging_db", side_effect=record("insert")) as insert, \
         patch.object(main.subprocess, "Popen", return_value=fake_process()), \
         patch.object(main, "apply_defaults", return_value=0), \
         patch.object(main, "upsert_attractions"), \
         patch("builtins.print"):
      main.populate_db_from_osm("Belgrade", "Serbia", "tmp/attractions.xml")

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

    with patch.object(main.ET, "parse"), \
         patch.object(main, "extract_from_osm", return_value=[]), \
         patch.object(main, "prefill_attractions", return_value=([], {})), \
         patch.object(main.sqlite3, "connect", return_value=conn), \
         patch.object(main, "create_db"), \
         patch.object(main, "create_staging_table"), \
         patch.object(main, "insert_staging_db"), \
         patch.object(main.subprocess, "Popen", side_effect=fake_popen) as popen, \
         patch.object(main, "apply_defaults", return_value=0, side_effect=record("defaults")) as defaults, \
         patch.object(main, "upsert_attractions", side_effect=record("upsert")) as upsert, \
         patch("builtins.print"):
      main.populate_db_from_osm("Belgrade", "Serbia", "tmp/attractions.xml")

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
    self.assertIs(popen.call_args.kwargs["stdout"], main.subprocess.PIPE)
    self.assertTrue(popen.call_args.kwargs["text"])
    self.assertEqual(upsert.call_args.args[1], table.replace("staging_", "", 1))

  def test_uses_configured_paths_and_creates_run_dir(self):
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = (0,)

    with patch.object(main.ET, "parse"), \
         patch.object(main, "extract_from_osm", return_value=[]), \
         patch.object(main, "prefill_attractions", return_value=([], {})), \
         patch.object(main.sqlite3, "connect", return_value=conn) as connect, \
         patch.object(main, "create_db"), \
         patch.object(main, "create_staging_table"), \
         patch.object(main, "insert_staging_db"), \
         patch.object(main.subprocess, "Popen", return_value=fake_process()) as popen, \
         patch.object(main, "apply_defaults", return_value=0), \
         patch.object(main, "upsert_attractions"), \
         patch.object(main.Path, "mkdir") as mkdir, \
         patch("builtins.print"):
      main.populate_db_from_osm(
        "Belgrade",
        "Serbia",
        "tmp/attractions.xml",
        db_path="data/custom.sqlite",
        run_dir="data/runs/run-1",
        run_id="run_custom",
      )

    mkdir.assert_any_call(parents=True, exist_ok=True)
    connect.assert_called_with(main.Path("data/custom.sqlite"))
    cmd = popen.call_args.args[0][-1]
    self.assertIn("database:data/custom.sqlite", cmd)
    self.assertIn("run_id:run_custom", cmd)
    self.assertIn("values:data/runs/run-1/enrichment_run_custom.json", cmd)


if __name__ == "__main__":
  unittest.main()
