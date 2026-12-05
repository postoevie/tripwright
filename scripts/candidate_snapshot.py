"""Candidate snapshot operations for the walking planner.

Stage C of `docs/implementation/walking_route_planning.md`: read attraction
rows from SQLite and prepare the candidate set for scoring and routing.
Queries are read-only and deterministic for the same database contents.
"""

from datetime import date
import sqlite3
from typing import NamedTuple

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

# Final snapshot row contract (C5): stored columns plus scoring output and the
# parsed opening hours. `opening_hours` keeps the raw OSM string (F13 shows it
# to the user); `work_days` is the parsed form the solver needs.
SNAPSHOT_ROW_FIELDS = SNAPSHOT_COLUMNS + ("score", "score_breakdown", "work_days")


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

MINUTES_PER_DAY = 24 * 60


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


class WorkDay(NamedTuple):
  """One opening window: weekday index (0 = Monday) and minutes from midnight.

  `close_minute` is exclusive; 1440 means the end of the day, so "08:00-24:00"
  is stored as 480..1440 instead of wrapping to 00:00.
  """

  weekday: int
  open_minute: int
  close_minute: int


def parse_work_days(opening_hours: str | None) -> tuple[WorkDay, ...] | None:
  """Parse an OSM `opening_hours` value into per-weekday opening windows.

  Returns a tuple sorted by weekday, or None when the hours are unknown.
  None covers missing, empty and unparseable values (e.g. "PH off",
  "sunrise-sunset"), so callers keep the attraction with a warning instead
  of treating it as closed (C2/G2).

  Supported subset:
  - day specs: "Mo", "Mo-Fr", "Sa-Mo", "Mo,We", "Tu-Th,Sa";
  - time ranges: "09:00-17:00", "8:00-20:00", "08-20", "08:00-24:00";
  - open-ended ranges: "09:00+" (runs to 24:00);
  - a day spec without times ("Mo-Fr") as 00:00-24:00;
  - "24/7" as every day 00:00-24:00;
  - "<days> off" marks those days closed.

  Known limitations (not supported, parsed as None):
  - several windows on one day, e.g. "Mo 08:00-12:00,14:00-18:00" (lunch break);
  - windows crossing midnight, e.g. "Mo 18:00-02:00".
  """

  if not opening_hours or not opening_hours.strip():
    return None

  if opening_hours.strip() == "24/7":
    return tuple(WorkDay(weekday, 0, MINUTES_PER_DAY) for weekday in range(7))

  windows: list[WorkDay] = []
  closed_weekdays: set[int] = set()

  for segment in opening_hours.split(";"):
    segment = segment.strip()
    if not segment:
      continue

    parts = segment.split(None, 1)
    if not parts:
      return None

    day_spec = parts[0]
    rest = parts[1].strip() if len(parts) > 1 else ""

    days = _expand_day_range(day_spec)
    if days is None:
      return None  # unparseable (e.g. "PH", "Jun", "sunrise")

    weekdays = [DAYS_OF_WEEK.index(day) for day in days]

    if rest.lower() == "off":
      closed_weekdays.update(weekdays)
      continue

    window = _parse_window(rest)
    if window is None:
      return None
    open_minute, close_minute = window
    windows.extend(
      WorkDay(weekday, open_minute, close_minute) for weekday in weekdays
    )

  if not windows:
    return None  # only "off" rules: which days stay open is undefined

  return tuple(
    sorted(
      (window for window in windows if window.weekday not in closed_weekdays),
      key=lambda window: (window.weekday, window.open_minute, window.close_minute),
    )
  )


def _parse_window(rest: str) -> tuple[int, int] | None:
  """Return (open_minute, close_minute) for one day, or None if unsupported."""
  if not rest:
    return (0, MINUTES_PER_DAY)  # day spec without times: open all day

  if rest.endswith("+"):
    start = _parse_clock(rest)
    return None if start is None else (start, MINUTES_PER_DAY)

  if rest.count("-") != 1:
    return None  # several windows per day are not supported

  start_s, end_s = rest.split("-", 1)
  start, end = _parse_clock(start_s), _parse_clock(end_s)
  if start is None or end is None:
    return None
  if end <= start:
    return None  # overnight windows are not supported
  return (start, end)


def _parse_clock(token: str) -> int | None:
  """Convert "H", "H:MM" or "HH:MM" (optionally suffixed with "+") to minutes."""
  token = token.strip()
  if token.endswith("+"):
    token = token[:-1].strip()
  if not token:
    return None

  parts = token.split(":")
  if len(parts) > 2:
    return None

  hour_s = parts[0]
  minute_s = parts[1] if len(parts) == 2 else "0"
  if not (hour_s.isdigit() and minute_s.isdigit()):
    return None

  hour, minute = int(hour_s), int(minute_s)
  if minute > 59 or hour > 24:
    return None

  total = hour * 60 + minute
  return total if total <= MINUTES_PER_DAY else None


def opening_hours_match_date(
  work_days: tuple[WorkDay, ...] | None,
  target_date: date,
) -> bool | None:
  """Check whether the attraction is open on target_date's weekday.

  Returns True (open), False (closed), or None (unknown/unparseable hours).
  """
  if work_days is None:
    return None
  weekday = target_date.weekday()
  return any(window.weekday == weekday for window in work_days)


def apply_hard_filters(
  candidates: list[dict],
  target_date: date,
) -> tuple[list[dict], list[dict]]:
  """Filter candidates by opening-hours compatibility with a single date.

  Each candidate must carry parsed `work_days` (see `parse_work_days`);
  missing/unknown hours (`None`) are kept. Weather never hard-excludes
  (see weather_fit). Excluded items receive a `filter_reason` key.
  """
  kept: list[dict] = []
  excluded: list[dict] = []

  for candidate in candidates:
    result = opening_hours_match_date(
      candidate.get("work_days"),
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

  Fetches routing candidates, parses their opening hours into `work_days`,
  applies opening-hours hard filters, scores deterministically, then cuts to
  `top_n` for the pace (C4). Ordering of the cut is stable: `score desc`,
  then `importance desc`; rows that tie on both keep the `id asc` order
  coming from the fetch (Python's sort is stable), so no explicit id
  tie-breaker is applied.

  Returned rows carry only the snapshot contract fields
  (`SNAPSHOT_ROW_FIELDS`, C5): no descriptions, source links or
  filter metadata.

  Temporary limitation (see walking_route_planning.md): one weather
  assessment for a single `target_date` is used for the whole request;
  per-date scoring arrives with the day solver (step F).
  """
  candidates = fetch_routing_candidates(conn, city, country)
  for candidate in candidates:
    candidate["work_days"] = parse_work_days(candidate.get("opening_hours"))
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