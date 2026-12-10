"""Snapshot flow: turn a plan request into the optimizer input JSON."""

import json
import sqlite3
from pathlib import Path

from scripts.candidate_snapshot import build_candidate_snapshot
from scripts.plan_models import validate_plan_input
from scripts.planning_config import PlanningConfig, load_planning_config
from scripts.weather_fit import Forecast, assess_weather


def _snapshot_row(row: dict) -> dict:
  """Make one snapshot row JSON-serializable for the optimizer input file."""
  work_days = row.get("work_days")
  return {
    **row,
    "work_days": (
      None
      if work_days is None
      else [
        {
          "weekday": window.weekday,
          "open_minute": window.open_minute,
          "close_minute": window.close_minute,
        }
        for window in work_days
      ]
    ),
  }


def create_optimizer_snapshot(
  db_path: str | Path,
  request: dict,
  snapshot_path: str | Path | None = None,
  config: PlanningConfig | None = None,
  forecasts: list[Forecast] | None = None,
) -> dict:
  """Build the optimizer input: one candidate snapshot per request date.

  Validates the plan request (stage A), then for every date runs the stage C
  pipeline (`build_candidate_snapshot`) with that date's weather assessment,
  so each day gets its own scored and hard-filtered candidates. The result
  also carries the start point and the pace budget the solver must respect.

  Weather is unknown until an Open-Meteo adapter exists: with no `forecasts`
  every day is scored with a neutral weather fit.

  Writes the payload as JSON when `snapshot_path` is given and returns it.
  """
  plan = validate_plan_input(request)
  config = config or load_planning_config()
  forecasts = forecasts or []
  budget = config.budget_for(plan.pace)

  conn = sqlite3.connect(db_path)
  try:
    days = []
    for day in plan.dates:
      assessment = assess_weather(day, forecasts, config)
      candidates = build_candidate_snapshot(
        conn,
        plan.city,
        plan.country,
        day,
        plan.topics,
        plan.pace,
        assessment,
        config=config,
      )
      days.append(
        {
          "date": day.isoformat(),
          "weather": {
            "status": assessment.status,
            "bad_weather": assessment.bad_weather,
            "warnings": assessment.warnings,
          },
          "candidates": [_snapshot_row(row) for row in candidates],
        }
      )
  finally:
    conn.close()

  payload = {
    "city": plan.city,
    "country": plan.country,
    "start_point": {"lat": plan.start_lat, "lon": plan.start_lon},
    "pace": plan.pace,
    "budget": {"day_minutes": budget.day_minutes, "max_stops": budget.max_stops},
    "topics": plan.topics,
    "days": days,
  }

  if snapshot_path is not None:
    path = Path(snapshot_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")

  print(
    json.dumps(
      {
        "snapshot_path": None if snapshot_path is None else str(snapshot_path),
        "days": len(days),
        "candidates": [len(day["candidates"]) for day in days],
      }
    )
  )
  return payload
