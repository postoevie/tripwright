"""Display flow: render a built route as readable text.

The route file only stores attraction ids, so names and opening hours are read
from the optimizer snapshot that produced it and joined by id.
"""

import json
from datetime import date
from pathlib import Path

WEEKDAYS = (
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
)


def load_json(path: str | Path) -> dict:
  return json.loads(Path(path).read_text())


def _candidates_by_id(snapshot: dict) -> dict[str, dict]:
  """Index snapshot candidates by id across all days."""
  index: dict[str, dict] = {}
  for day in snapshot.get("days", []):
    for candidate in day.get("candidates", []):
      index[candidate["id"]] = candidate
  return index


def _hours_label(candidate: dict | None) -> str:
  """Opening hours as stored, or an explicit unknown marker."""
  if not candidate:
    return "hours unknown"
  raw = candidate.get("opening_hours")
  if raw:
    return f"hours: {raw}"
  return "hours unknown"


def _name(candidate: dict | None, attraction_id: str) -> str:
  if not candidate:
    return attraction_id
  return candidate.get("name_en") or candidate.get("name") or attraction_id


def format_route(route: dict, snapshot: dict) -> str:
  """Render the route as text, joining names and hours from the snapshot."""
  candidates = _candidates_by_id(snapshot)
  start = route.get("start_point", {})
  city = route.get("city", "?")
  country = route.get("country", "?")
  pace = route.get("pace", "?")
  topics = ", ".join(route.get("topics", [])) or "-"
  start_lat = start.get("lat")
  start_lon = start.get("lon")

  lines = [
    f"{city}, {country} | pace: {pace} | topics: {topics}",
    f"start point: {start_lat}, {start_lon}",
  ]

  for day in route.get("days", []):
    day_iso = day["date"]
    day_date = date.fromisoformat(day_iso)
    weekday = WEEKDAYS[day_date.weekday()]
    status = day.get("weather", {}).get("status", "unknown")

    lines.append("")
    lines.append(f"=== {day_iso} ({weekday}) ===")
    lines.append(f"weather: {status}")

    if not day.get("stops"):
      lines.append("  (no stops fit the day budget)")
      continue

    lines.append("  Start")
    for stop, transfer in zip(day["stops"], day["transfers"]):
      candidate = candidates.get(stop["attraction_id"])
      duration = transfer["duration_min"]
      distance = transfer["distance_m"]
      arrival = stop["arrival"]
      departure = stop["departure"]
      name = _name(candidate, stop["attraction_id"])

      lines.append(f"    -> walk {duration} min / {distance} m")
      lines.append(f"  {arrival}-{departure}  {name}")
      lines.append(f"     {_hours_label(candidate)}")
      for warning in stop.get("warnings", []):
        lines.append(f"     ! {warning}")

  return "\n".join(lines)


def show_route(
  route_path: str | Path,
  snapshot_path: str | Path,
) -> str:
  """Print the rendered route and return the text."""
  text = format_route(load_json(route_path), load_json(snapshot_path))
  print(text)
  return text
