"""Candidate snapshot operations for the walking planner.

Stage C of `docs/implementation/walking_route_planning.md`: read attraction
rows from SQLite and prepare the candidate set for scoring and routing.
Queries are read-only and deterministic for the same database contents.
"""

from datetime import date
import sqlite3

from scripts.planning_config import DEFAULT_PLANNING_CONFIG, PlanningConfig
from scripts.weather_fit import WeatherAssessment, weather_fit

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

# Final snapshot row contract (C5): stored columns plus scoring output.
SNAPSHOT_ROW_FIELDS = SNAPSHOT_COLUMNS + ("score", "score_breakdown")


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


def topic_match(candidate_topics: str | None, request_topics: list[str]) -> float:
  """Share of requested topics present in the candidate's CSV topics, in [0, 1].

  Comparison is case-insensitive. No requested topics or empty candidate
  topics gives 0.0.
  """
  if not request_topics:
    return 0.0
  available = set(parse_topics(candidate_topics))
  matched = sum(1 for topic in request_topics if topic.strip().lower() in available)
  return matched / len(request_topics)


def parse_topics(topics: str | None) -> list[str]:
  """Split the stored comma-separated topics into lowercase tokens."""
  return [
    topic.strip().lower()
    for topic in (topics or "").split(",")
    if topic.strip()
  ]


def score_candidates(
  candidates: list[dict],
  request_topics: list[str],
  assessment: WeatherAssessment,
) -> list[dict]:
  """Add `score` and `score_breakdown` to each candidate (C3).

  Deterministic raw sum from the plan: `importance + topic_match +
  weather_fit`. Missing or non-numeric importance counts as 0. Rows are
  copied; the input list is not mutated and the order is preserved.

  Temporary limitation (documented in walking_route_planning.md): one
  weather assessment for a single date is used for the whole request,
  not a per-date breakdown.
  """
  scored: list[dict] = []
  for candidate in candidates:
    try:
      importance = float(candidate.get("importance") or 0)
    except (TypeError, ValueError):
      importance = 0.0
    topics = topic_match(candidate.get("topics"), request_topics)
    weather = weather_fit(candidate.get("weather_tags"), assessment)
    total = importance + topics + weather
    scored.append(
      {
        **candidate,
        "score": total,
        "score_breakdown": {
          "importance": importance,
          "topic_match": topics,
          "weather_fit": weather,
          "total": total,
        },
      }
    )
  return scored


def build_candidate_snapshot(
  conn: sqlite3.Connection,
  city: str,
  country: str,
  target_date: date,
  request_topics: list[str],
  pace: str,
  assessment: WeatherAssessment,
  config: PlanningConfig = DEFAULT_PLANNING_CONFIG,
) -> list[dict]:
  """Run the full stage C pipeline in a single call (C1-C5).

  Fetches routing candidates, applies opening-hours hard filters, scores
  deterministically, then cuts to `top_n` for the pace (C4). Ordering of
  the cut is stable: `score desc`, then `importance desc`; rows that tie
  on both keep the `id asc` order coming from the fetch (Python's sort is
  stable), so no explicit id tie-breaker is applied.

  Returned rows carry only the snapshot contract fields
  (`SNAPSHOT_ROW_FIELDS`, C5): no descriptions, source links or
  filter metadata.

  Temporary limitation (see walking_route_planning.md): one weather
  assessment for a single `target_date` is used for the whole request;
  per-date scoring arrives with the day solver (step F).
  """
  candidates = fetch_routing_candidates(conn, city, country)
  kept, _excluded = apply_hard_filters(candidates, target_date)
  scored = score_candidates(kept, request_topics, assessment)
  ranked = sorted(
    scored,
    key=lambda row: (-row["score"], -row["score_breakdown"]["importance"]),
  )
  top_n = config.budget_for(pace).top_n
  return [
    {key: row.get(key) for key in SNAPSHOT_ROW_FIELDS}
    for row in ranked[:top_n]
  ] 