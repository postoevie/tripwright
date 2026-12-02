"""Candidate snapshot operations for the walking planner.

Stage C of `docs/implementation/walking_route_planning.md`: read attraction
rows from SQLite and prepare the candidate set for scoring and routing.
Queries are read-only and deterministic for the same database contents.
"""

from datetime import date
import sqlite3

# Fields needed by scoring/routing downstream; raw descriptions and source
# links stay in the database so they never reach rerank or output stages.
SNAPSHOT_COLUMNS = (
  "id",
  "name",
  "name_en",
  "area",
  "lat",
  "lon",
  "importance",
  "ave_visiting_time",
  "topics",
  "weather_tags",
  "opening_hours",
)


def fetch_routing_candidates(
  conn: sqlite3.Connection,
  city: str,
  country: str,
) -> list[dict]:
  """Return attractions for a city/country that have all routing fields.

  Rows with `lat`, `lon` or `ave_visiting_time` missing (SQL NULL) are
  excluded. Ordering by `id` keeps the result stable for equal inputs.
  """
  columns = ", ".join(SNAPSHOT_COLUMNS)
  rows = conn.execute(
    f"""
    SELECT {columns}
    FROM attractions
    WHERE city = ? AND country = ?
      AND lat IS NOT NULL
      AND lon IS NOT NULL
      AND ave_visiting_time IS NOT NULL
    ORDER BY id
    """,
    (city, country),
  ).fetchall()
  return [dict(zip(SNAPSHOT_COLUMNS, row)) for row in rows]

DAYS_OF_WEEK = ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")


def _expand_day_range(spec: str) -> list[str] | None:
  """Expand a day spec like "Mo-We,Su" into ["Mo","Tu","We","Su"].

  Returns None if any token is not a valid weekday abbreviation.
  """
  result: list[str] = []
  for part in spec.split(","):
    part = part.strip()
    if "-" in part:
      start_s, end_s = part.split("-", 1)
      start_s, end_s = start_s.strip(), end_s.strip()
      if start_s not in DAYS_OF_WEEK or end_s not in DAYS_OF_WEEK:
        return None
      start = DAYS_OF_WEEK.index(start_s)
      end = DAYS_OF_WEEK.index(end_s)
      if start <= end:
        result.extend(DAYS_OF_WEEK[start:end + 1])
      else:
        # wrap-around, e.g. "Sa-Mo" → Sa, Su, Mo
        for i in range(start, end + 8):
          result.append(DAYS_OF_WEEK[i % 7])
    else:
      if part not in DAYS_OF_WEEK:
        return None
      result.append(part)
  return result


def parse_open_weekdays(opening_hours: str | None) -> set[str] | None:
  """Return weekday abbreviations the attraction is open on, or None if unknown.

  Extracts only day-of-week information; time ranges are ignored.
  Returns None for empty/missing/unparseable values (unknown hours).
  Note: overlapping rules for the same day are not resolved; last mention wins.
  """
  if not opening_hours or not opening_hours.strip():
    return None

  open_days: set[str] = set()
  closed_days: set[str] = set()

  for segment in opening_hours.split(";"):
    segment = segment.strip()
    if not segment:
      continue

    parts = segment.split(None, 1)
    if not parts:
      return None

    day_spec = parts[0]
    rest = parts[1].strip() if len(parts) > 1 else ""

    if day_spec == "24/7":
      open_days.update(DAYS_OF_WEEK)
      continue

    days = _expand_day_range(day_spec)
    if days is None:
      return None  # unparseable (e.g. "PH", "Jun", "sunrise")

    if rest.lower() == "off":
      closed_days.update(days)
    else:
      open_days.update(days)

  return open_days - closed_days


def opening_hours_match_date(
  opening_hours: str | None,
  target_date: date,
) -> bool | None:
  """Check whether the attraction is open on target_date's weekday.

  Returns True (open), False (closed), or None (unknown/unparseable).
  """
  weekdays = parse_open_weekdays(opening_hours)
  if weekdays is None:
    return None
  return DAYS_OF_WEEK[target_date.weekday()] in weekdays


def apply_hard_filters(
  candidates: list[dict],
  target_date: date,
) -> tuple[list[dict], list[dict]]:
  """Filter candidates by opening-hours compatibility with a single date.

  Weather never hard-excludes (see weather_fit). Candidates with
  unknown/unparseable opening_hours are kept. Excluded items receive
  a `filter_reason` key.
  """
  kept: list[dict] = []
  excluded: list[dict] = []

  for candidate in candidates:
    result = opening_hours_match_date(
      candidate.get("opening_hours"),
      target_date,
    )
    if result is False:
      item = {**candidate, "filter_reason": "closed_on_weekday"}
      excluded.append(item)
    else:
      # True (open) or None (unknown) → keep
      kept.append(candidate)

  return kept, excluded 