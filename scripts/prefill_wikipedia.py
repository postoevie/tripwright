"""Prefill staged attractions from Wikipedia page summaries.

Only the staging table is written. All Wikipedia access goes through
`fetch_summary`, so tests can replace it with fixtures.
"""

import argparse
import json
import re
import sqlite3
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import replace
from pathlib import Path

USER_AGENT = "TripwrightAttractionsBot/1.0 (tripwright@example.com)"
SUPPORTED_LANGS = {"sr", "en"}
MAX_ATTEMPTS = 3
RETRY_STATUS = {429} | set(range(500, 600))
TIMEOUT_SECONDS = 10
DESCRIPTION_SENTENCES = 3
DESCRIPTION_CHARS = 300
IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
HOURS_PATTERN = re.compile(
  r"\b\d{1,2}:\d{2}\s*(?:-|–|—|to)\s*\d{1,2}:\d{2}\b",
  re.IGNORECASE,
)

ROW_FIELDS = (
  "id",
  "wikipedia_lang",
  "wikipedia_title",
  "description",
  "name_en",
  "tourism_tag",
  "city",
  "country",
  "wikidata_id",
  "opening_hours",
)


class InvalidPageError(Exception):
  """The API response does not describe the staged attraction."""


def _normalize_text(value) -> str:
  return " ".join(str(value or "").split())


def build_api_url(lang: str, title: str) -> str:
  if lang not in SUPPORTED_LANGS:
    raise ValueError(f"Unsupported Wikipedia language: {lang}")
  params = {
    "action": "query",
    "prop": "extracts|pageprops|langlinks",
    "exintro": "1",
    "explaintext": "1",
    "lllang": "en",
    "titles": _normalize_text(title),
    "format": "json",
  }
  return f"https://{lang}.wikipedia.org/w/api.php?{urllib.parse.urlencode(params)}"


def fetch_summary(
  lang: str,
  title: str,
  *,
  opener=None,
  sleep=None,
  timeout: int = TIMEOUT_SECONDS,
) -> dict:
  opener = opener or urllib.request.urlopen
  sleep = sleep or time.sleep
  url = build_api_url(lang, title)
  request = urllib.request.Request(
    url,
    headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
  )

  for attempt in range(MAX_ATTEMPTS):
    try:
      with opener(request, timeout=timeout) as response:
        return json.load(response)
    except urllib.error.HTTPError as exc:
      try:
        if exc.code in RETRY_STATUS and attempt < MAX_ATTEMPTS - 1:
          sleep(1 + attempt)
          continue
        raise
      finally:
        exc.close()

  raise RuntimeError("unreachable retry loop")


def _sentences(text: str) -> list[str]:
  return [part for part in re.split(r"(?<=[.!?])\s+", text) if part]


def _trim_description(text: str) -> str:
  if len(text) <= DESCRIPTION_CHARS:
    return text
  return text[:DESCRIPTION_CHARS].rsplit(" ", 1)[0] + "..."


def _article(word: str) -> str:
  return "an" if word[:1].lower() in {"a", "e", "i", "o", "u"} else "a"


def condense_extract(
  extract: str,
  *,
  lang: str,
  title: str,
  name_en: str,
  tourism_tag: str,
  city: str,
  country: str,
) -> str:
  """Return a short English description; never return the raw extract.

  Assumption: for non-English extracts a factual English sentence is built
  from the staged English name, tourism tag and location. The raw extract is
  used only as a validity signal. Inject a different summarizer to use a
  translator or LLM instead.
  """
  text = _normalize_text(extract)
  if not text:
    raise InvalidPageError("empty extract")

  if lang == "en":
    return _trim_description(" ".join(_sentences(text)[:DESCRIPTION_SENTENCES]))

  label = _normalize_text(name_en) or _normalize_text(title)
  if not label:
    raise InvalidPageError("no English label for non-English extract")

  kind = _normalize_text(tourism_tag).replace("_", " ")
  place = ", ".join(
    part for part in (_normalize_text(city), _normalize_text(country)) if part
  )
  if kind and place:
    return f"{label} is {_article(kind)} {kind} in {place}."
  if kind:
    return f"{label} is {_article(kind)} {kind}."
  if place:
    return f"{label} is located in {place}."
  return f"{label} is a point of interest."


def extract_opening_hours(extract: str, existing: str = "") -> str:
  if _normalize_text(existing):
    return _normalize_text(existing)
  match = HOURS_PATTERN.search(_normalize_text(extract))
  return match.group(0).replace(" to ", "-") if match else ""


def build_source_link(lang: str, title: str) -> str:
  slug = _normalize_text(title).replace(" ", "_")
  return f"https://{lang}.wikipedia.org/wiki/{urllib.parse.quote(slug, safe='()_')}"


def _normalize_title(value) -> str:
  return unicodedata.normalize("NFKC", _normalize_text(value)).replace("_", " ").casefold()


def _page_from_payload(payload: dict, lang: str, title: str) -> dict:
  if not isinstance(payload, dict):
    raise InvalidPageError("invalid response")
  query = payload.get("query") or {}
  pages = query.get("pages") or {}
  if not isinstance(pages, dict) or not pages:
    raise InvalidPageError("no page in response")

  wanted = {_normalize_title(title)}
  for redirect in query.get("redirects") or []:
    if isinstance(redirect, dict) and _normalize_title(redirect.get("from")) in wanted:
      wanted.add(_normalize_title(redirect.get("to")))

  page = next(
    (
      candidate
      for candidate in pages.values()
      if isinstance(candidate, dict) and _normalize_title(candidate.get("title")) in wanted
    ),
    None,
  )
  if page is None:
    raise InvalidPageError("mismatched page")
  if "missing" in page:
    raise InvalidPageError("missing page")
  return page


def map_summary(payload: dict, lang: str, title: str, row: dict, *, summarizer=condense_extract) -> dict:
  page = _page_from_payload(payload, lang, title)
  extract = _normalize_text(page.get("extract"))
  if not extract:
    raise InvalidPageError("empty extract")

  page_title = _normalize_text(page.get("title")) or title
  en_title = ""
  if lang == "en":
    en_title = page_title
  else:
    for link in page.get("langlinks") or []:
      if isinstance(link, dict) and link.get("lang") == "en":
        en_title = _normalize_text(link.get("*") or link.get("title"))
        if en_title:
          break

  wikidata_id = _normalize_text((page.get("pageprops") or {}).get("wikibase_item"))
  return {
    "description": summarizer(
      extract,
      lang=lang,
      title=page_title,
      name_en=en_title or row["name_en"],
      tourism_tag=row["tourism_tag"],
      city=row["city"],
      country=row["country"],
    ),
    "name_en": en_title or row["name_en"],
    "wikidata_id": wikidata_id or row["wikidata_id"],
    "source_links": build_source_link(lang, page_title),
    "opening_hours": extract_opening_hours(extract, row["opening_hours"]),
  }


def prefill_attractions(
  attractions,
  *,
  fetcher=fetch_summary,
  summarizer=condense_extract,
):
  """Prefill extracted attractions; return only rows with a valid summary."""
  prefilled = []
  stats = {
    "staged": 0,
    "summaries_fetched": 0,
    "skipped_no_wikipedia": 0,
    "skipped_invalid_page": 0,
    "failed": 0,
  }

  for attraction in attractions:
    lang = _normalize_text(attraction.wikipedia_lang)
    title = _normalize_text(attraction.wikipedia_title)
    if not lang or not title:
      stats["skipped_no_wikipedia"] += 1
      continue
    if lang not in SUPPORTED_LANGS:
      stats["failed"] += 1
      continue

    row = {
      "name_en": attraction.name_en,
      "tourism_tag": attraction.tourism,
      "city": attraction.city,
      "country": attraction.country,
      "wikidata_id": attraction.wikidata,
      "opening_hours": attraction.opening_hours,
    }
    try:
      payload = fetcher(lang, title)
      mapped = map_summary(payload, lang, title, row, summarizer=summarizer)
    except InvalidPageError:
      stats["skipped_invalid_page"] += 1
      continue
    except Exception:
      stats["failed"] += 1
      continue

    stats["summaries_fetched"] += 1
    prefilled.append(replace(
      attraction,
      description=mapped["description"],
      name_en=mapped["name_en"],
      wikidata=mapped["wikidata_id"],
      source_links=mapped["source_links"],
      opening_hours=mapped["opening_hours"],
    ))

  stats["staged"] = len(prefilled)
  return prefilled, stats


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
  return {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}


def fill_from_wikipedia(
  conn: sqlite3.Connection,
  table: str,
  *,
  fetcher=fetch_summary,
  summarizer=condense_extract,
) -> dict:
  """Fetch one summary per unfilled staged row and write mapped columns."""
  if not IDENTIFIER.fullmatch(table):
    raise ValueError("Invalid table name")
  columns = _table_columns(conn, table)
  if not columns:
    raise ValueError(f"Table not found: {table}")
  missing = sorted(set(ROW_FIELDS) - columns)
  if missing:
    raise ValueError("Missing columns: " + ", ".join(missing))

  rows = [
    dict(zip(ROW_FIELDS, values))
    for values in conn.execute(
      f'SELECT {", ".join(ROW_FIELDS)} FROM "{table}" '
      "WHERE trim(coalesce(description, '')) = ''"
    )
  ]

  stats = {
    "staged": len(rows),
    "summaries_fetched": 0,
    "skipped_no_wikipedia": 0,
    "skipped_invalid_page": 0,
    "failed": 0,
  }

  with conn:
    for row in rows:
      lang = _normalize_text(row["wikipedia_lang"])
      title = _normalize_text(row["wikipedia_title"])
      if not lang or not title:
        stats["skipped_no_wikipedia"] += 1
        continue
      if lang not in SUPPORTED_LANGS:
        stats["failed"] += 1
        continue

      try:
        payload = fetcher(lang, title)
        mapped = map_summary(payload, lang, title, row, summarizer=summarizer)
      except InvalidPageError:
        stats["skipped_invalid_page"] += 1
        continue
      except Exception:
        stats["failed"] += 1
        continue

      stats["summaries_fetched"] += 1
      conn.execute(
        f'UPDATE "{table}" SET description = ?, name_en = ?, wikidata_id = ?, '
        "source_links = ?, opening_hours = ? WHERE id = ?",
        (
          mapped["description"],
          mapped["name_en"],
          mapped["wikidata_id"],
          mapped["source_links"],
          mapped["opening_hours"],
          row["id"],
        ),
      )

  return stats


def run(
  conn: sqlite3.Connection,
  table: str,
  *,
  fetcher=fetch_summary,
  summarizer=condense_extract,
  out=None,
) -> dict:
  stats = fill_from_wikipedia(conn, table, fetcher=fetcher, summarizer=summarizer)
  print(json.dumps(stats, ensure_ascii=False), file=out or sys.stdout)
  return stats


def main(argv=None) -> int:
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("--db", required=True, help="staging SQLite file")
  parser.add_argument("--table", required=True, help="staging table name")
  args = parser.parse_args(argv)

  if not IDENTIFIER.fullmatch(args.table):
    print(json.dumps(
      {"status": "error", "error": "invalid table name", "table": args.table},
      ensure_ascii=False,
    ))
    return 2

  try:
    with sqlite3.connect(Path(args.db).expanduser()) as conn:
      exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (args.table,),
      ).fetchone()
      if not exists:
        raise ValueError(f"table not found: {args.table}")
      run(conn, args.table)
  except (sqlite3.Error, ValueError) as exc:
    print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False))
    return 2
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
