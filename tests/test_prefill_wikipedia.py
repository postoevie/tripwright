import io
import json
import sqlite3
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest.mock import patch

from scripts.attractions_db import create_db, create_staging_table, insert_staging_db
from scripts.attractions_providers import Attraction
from scripts.prefill_wikipedia import (
  USER_AGENT,
  build_api_url,
  fetch_summary,
  fill_from_wikipedia,
  prefill_attractions,
  run,
)

FIXTURES = Path(__file__).parent / "fixtures" / "wiki"


def load_fixture(name: str) -> dict:
  return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def attraction(**kwargs) -> Attraction:
  values = dict(
    id="42",
    lat="44.8",
    lon="20.5",
    name="Test place",
    name_en="Test place EN",
    city="Belgrade",
    country="Serbia",
  )
  values.update(kwargs)
  return Attraction(**values)


class FixtureFetcher:
  def __init__(self, responses):
    self.responses = responses
    self.calls = []

  def __call__(self, lang, title):
    self.calls.append((lang, title))
    value = self.responses[title]
    if isinstance(value, Exception):
      raise value
    return value


class PrefillWikipediaTests(unittest.TestCase):
  def setUp(self):
    self.conn = sqlite3.connect(":memory:")
    create_staging_table(self.conn, "run_1")

  def tearDown(self):
    self.conn.close()

  def test_build_api_url_encodes_title_and_required_params(self):
    url = build_api_url("sr", "Железнички музеј Србије")
    parsed = urllib.parse.urlparse(url)

    self.assertEqual(parsed.scheme, "https")
    self.assertEqual(parsed.netloc, "sr.wikipedia.org")
    self.assertEqual(parsed.path, "/w/api.php")
    params = urllib.parse.parse_qs(parsed.query)
    self.assertEqual(params["action"], ["query"])
    self.assertEqual(params["prop"], ["extracts|pageprops|langlinks"])
    self.assertEqual(params["exintro"], ["1"])
    self.assertEqual(params["explaintext"], ["1"])
    self.assertEqual(params["lllang"], ["en"])
    self.assertEqual(params["titles"], ["Железнички музеј Србије"])
    self.assertEqual(params["format"], ["json"])
    self.assertIn("%", url)

  def test_fetch_summary_retries_500_then_succeeds(self):
    payload = load_fixture("sr_railway_museum.json")
    requests = []
    responses = [
      urllib.error.HTTPError(
        "https://sr.wikipedia.org/w/api.php", 500, "boom", None, io.BytesIO(b"")
      ),
      io.BytesIO(json.dumps(payload).encode("utf-8")),
    ]

    def opener(request, timeout=None):
      requests.append(request)
      value = responses.pop(0)
      if isinstance(value, Exception):
        raise value
      return value

    with patch("scripts.prefill_wikipedia.urllib.request.urlopen", opener):
      result = fetch_summary(
        "sr",
        "Железнички музеј Србије",
        sleep=lambda _: None,
      )

    self.assertEqual(result, payload)
    self.assertEqual(len(requests), 2)
    self.assertEqual(requests[0].get_header("User-agent"), USER_AGENT)
    self.assertEqual(
      urllib.parse.urlparse(requests[0].full_url).netloc,
      "sr.wikipedia.org",
    )

  def test_fetch_summary_does_not_retry_404(self):
    requests = []
    sleeps = []

    def opener(request, timeout=None):
      requests.append(request)
      raise urllib.error.HTTPError(
        request.full_url, 404, "missing", None, io.BytesIO(b"")
      )

    with patch("scripts.prefill_wikipedia.urllib.request.urlopen", opener):
      with self.assertRaises(urllib.error.HTTPError):
        fetch_summary("sr", "Не постоји", sleep=sleeps.append)

    self.assertEqual(len(requests), 1)
    self.assertEqual(sleeps, [])

  def test_fill_maps_serbian_summary(self):
    insert_staging_db(
      self.conn,
      "run_1",
      "osm",
      [
        attraction(
          wikipedia="sr:Железнички музеј Србије",
          wikipedia_lang="sr",
          wikipedia_title="Железнички музеј Србије",
          tourism="museum",
          opening_hours="10:00-18:00",
          wikidata="Q000",
        )
      ],
    )
    fetcher = FixtureFetcher({
      "Железнички музеј Србије": load_fixture("sr_railway_museum.json")
    })

    stats = fill_from_wikipedia(self.conn, "staging_run_1", fetcher=fetcher)

    self.assertEqual(stats, {
      "staged": 1,
      "summaries_fetched": 1,
      "skipped_no_wikipedia": 0,
      "skipped_invalid_page": 0,
      "failed": 0,
    })
    self.assertEqual(fetcher.calls, [("sr", "Железнички музеј Србије")])

    row = self.conn.execute(
      """
      SELECT description, name_en, wikidata_id, source_links,
             wikipedia_title, tourism_tag, opening_hours
      FROM staging_run_1
      """
    ).fetchone()
    self.assertEqual(row[0], "Serbian Railway Museum is a museum in Belgrade, Serbia.")
    self.assertNotIn("Железнички", row[0])
    self.assertEqual(row[1], "Serbian Railway Museum")
    self.assertEqual(row[2], "Q123")
    self.assertEqual(
      urllib.parse.unquote(row[3]),
      "https://sr.wikipedia.org/wiki/Железнички_музеј_Србије",
    )
    self.assertEqual(row[4], "Железнички музеј Србије")
    self.assertEqual(row[5], "museum")
    self.assertEqual(row[6], "10:00-18:00")

  def test_fill_uses_extract_hours_and_condenses_english_extract(self):
    insert_staging_db(
      self.conn,
      "run_1",
      "osm",
      [
        attraction(
          name="Museum of Calendars",
          name_en="Museum of Calendars",
          wikipedia="en:Museum of Calendars",
          wikipedia_lang="en",
          wikipedia_title="Museum of Calendars",
          tourism="museum",
        )
      ],
    )
    fetcher = FixtureFetcher({
      "Museum of Calendars": load_fixture("en_calendar_museum.json")
    })

    fill_from_wikipedia(self.conn, "staging_run_1", fetcher=fetcher)

    row = self.conn.execute(
      "SELECT description, opening_hours, wikidata_id FROM staging_run_1"
    ).fetchone()
    self.assertEqual(
      row[0],
      "The Museum of Calendars is a museum in Belgrade. "
      "It displays calendars from many centuries. Visitors can see rare editions.",
    )
    self.assertNotIn("The museum is open daily", row[0])
    self.assertEqual(row[1], "10:00–18:00")
    self.assertEqual(row[2], "Q456")

  def test_missing_and_mismatched_pages_are_skipped(self):
    insert_staging_db(
      self.conn,
      "run_1",
      "osm",
      [
        attraction(
          id="1",
          wikipedia="sr:Не постоји",
          wikipedia_lang="sr",
          wikipedia_title="Не постоји",
        ),
        attraction(
          id="2",
          wikipedia="sr:Погрешно место",
          wikipedia_lang="sr",
          wikipedia_title="Погрешно место",
        ),
      ],
    )
    fetcher = FixtureFetcher({
      "Не постоји": load_fixture("missing_page.json"),
      "Погрешно место": load_fixture("mismatched_page.json"),
    })

    stats = fill_from_wikipedia(self.conn, "staging_run_1", fetcher=fetcher)

    self.assertEqual(stats, {
      "staged": 2,
      "summaries_fetched": 0,
      "skipped_no_wikipedia": 0,
      "skipped_invalid_page": 2,
      "failed": 0,
    })
    descriptions = self.conn.execute(
      "SELECT description FROM staging_run_1 ORDER BY id"
    ).fetchall()
    self.assertEqual(descriptions, [("",), ("",)])

  def test_failed_fetch_is_counted(self):
    insert_staging_db(
      self.conn,
      "run_1",
      "osm",
      [
        attraction(
          wikipedia="sr:Грешка",
          wikipedia_lang="sr",
          wikipedia_title="Грешка",
        )
      ],
    )
    fetcher = FixtureFetcher({"Грешка": RuntimeError("network down")})

    stats = fill_from_wikipedia(self.conn, "staging_run_1", fetcher=fetcher)

    self.assertEqual(stats["failed"], 1)
    self.assertEqual(stats["summaries_fetched"], 0)

  def test_rows_without_wikipedia_are_counted_and_not_fetched(self):
    insert_staging_db(self.conn, "run_1", "osm", [attraction()])
    fetcher = FixtureFetcher({})

    stats = fill_from_wikipedia(self.conn, "staging_run_1", fetcher=fetcher)

    self.assertEqual(stats["skipped_no_wikipedia"], 1)
    self.assertEqual(fetcher.calls, [])

  def test_wikidata_falls_back_to_osm_tag(self):
    insert_staging_db(
      self.conn,
      "run_1",
      "osm",
      [
        attraction(
          wikipedia="en:Fallback Place",
          wikipedia_lang="en",
          wikipedia_title="Fallback Place",
          wikidata="Q000",
        )
      ],
    )
    fetcher = FixtureFetcher({
      "Fallback Place": load_fixture("no_wikidata.json")
    })

    fill_from_wikipedia(self.conn, "staging_run_1", fetcher=fetcher)

    wikidata_id = self.conn.execute(
      "SELECT wikidata_id FROM staging_run_1"
    ).fetchone()[0]
    self.assertEqual(wikidata_id, "Q000")

  def test_fill_does_not_write_shared_table(self):
    create_db(self.conn)
    insert_staging_db(
      self.conn,
      "run_1",
      "osm",
      [
        attraction(
          wikipedia="en:Fallback Place",
          wikipedia_lang="en",
          wikipedia_title="Fallback Place",
        )
      ],
    )
    fetcher = FixtureFetcher({
      "Fallback Place": load_fixture("no_wikidata.json")
    })

    fill_from_wikipedia(self.conn, "staging_run_1", fetcher=fetcher)

    count = self.conn.execute("SELECT count(*) FROM attractions").fetchone()[0]
    self.assertEqual(count, 0)

  def test_fill_ignores_rows_that_already_have_description(self):
    insert_staging_db(
      self.conn,
      "run_1",
      "osm",
      [
        attraction(
          wikipedia="sr:Железнички музеј Србије",
          wikipedia_lang="sr",
          wikipedia_title="Железнички музеј Србије",
        )
      ],
    )
    self.conn.execute(
      "UPDATE staging_run_1 SET description = 'already filled'"
    )
    fetcher = FixtureFetcher({})

    stats = fill_from_wikipedia(self.conn, "staging_run_1", fetcher=fetcher)

    self.assertEqual(stats["staged"], 0)
    self.assertEqual(fetcher.calls, [])

  def test_run_prints_single_json_object(self):
    insert_staging_db(
      self.conn,
      "run_1",
      "osm",
      [
        attraction(
          wikipedia="sr:Железнички музеј Србије",
          wikipedia_lang="sr",
          wikipedia_title="Железнички музеј Србије",
          tourism="museum",
        )
      ],
    )
    fetcher = FixtureFetcher({
      "Железнички музеј Србије": load_fixture("sr_railway_museum.json")
    })
    out = io.StringIO()

    stats = run(self.conn, "staging_run_1", fetcher=fetcher, out=out)

    self.assertEqual(json.loads(out.getvalue()), stats)
    self.assertEqual(len(out.getvalue().strip().splitlines()), 1)

  def test_prefill_attractions_returns_only_rows_with_summary(self):
    valid = attraction(
      wikipedia="sr:Железнички музеј Србије",
      wikipedia_lang="sr",
      wikipedia_title="Железнички музеј Србије",
      tourism="museum",
      opening_hours="10:00-18:00",
      wikidata="Q000",
    )
    missing = attraction(
      id="2",
      wikipedia="sr:Не постоји",
      wikipedia_lang="sr",
      wikipedia_title="Не постоји",
    )
    untagged = attraction(id="3")
    fetcher = FixtureFetcher({
      "Железнички музеј Србије": load_fixture("sr_railway_museum.json"),
      "Не постоји": load_fixture("missing_page.json"),
    })

    prefilled, stats = prefill_attractions(
      [valid, missing, untagged],
      fetcher=fetcher,
    )

    self.assertEqual(stats, {
      "staged": 1,
      "summaries_fetched": 1,
      "skipped_no_wikipedia": 1,
      "skipped_invalid_page": 1,
      "failed": 0,
    })
    self.assertEqual([a.id for a in prefilled], ["42"])
    row = prefilled[0]
    self.assertEqual(
      row.description,
      "Serbian Railway Museum is a museum in Belgrade, Serbia.",
    )
    self.assertEqual(row.name_en, "Serbian Railway Museum")
    self.assertEqual(row.wikidata, "Q123")
    self.assertEqual(row.opening_hours, "10:00-18:00")
    self.assertTrue(row.source_links.startswith("https://sr.wikipedia.org/wiki/"))
    self.assertEqual(valid.description, "")
    self.assertEqual(fetcher.calls, [
      ("sr", "Железнички музеј Србије"),
      ("sr", "Не постоји"),
    ])

  def test_prefill_attractions_with_no_input(self):
    prefilled, stats = prefill_attractions([], fetcher=FixtureFetcher({}))

    self.assertEqual(prefilled, [])
    self.assertEqual(stats, {
      "staged": 0,
      "summaries_fetched": 0,
      "skipped_no_wikipedia": 0,
      "skipped_invalid_page": 0,
      "failed": 0,
    })


if __name__ == "__main__":
  unittest.main()
