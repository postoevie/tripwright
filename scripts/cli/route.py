"""Route flow: build the day-by-day walking route for a plan request.

Wraps the snapshot flow: for every request date it builds the candidate
snapshot, then runs the route optimizer on that day's candidates.
"""

import json
from datetime import date
from pathlib import Path

from scripts.cli.snapshot import create_optimizer_snapshot
from scripts.planning_config import PlanningConfig
from scripts.route_solver import GreedyOptimizer, RouteOptimizer
from scripts.weather_fit import Forecast


def build_route(
  db_path: str | Path,
  request: dict,
  snapshot_path: str | Path | None = None,
  route_path: str | Path | None = None,
  config: PlanningConfig | None = None,
  forecasts: list[Forecast] | None = None,
  optimizer: RouteOptimizer | None = None,
) -> dict:
  """Build one walking route per request date.

  Reuses `create_optimizer_snapshot` for candidates, start point and the pace
  budget, then solves each day independently with the route optimizer. The
  weekday comes from the day's date, so opening hours are checked correctly.
  """
  snapshot = create_optimizer_snapshot(
    db_path,
    request,
    snapshot_path=snapshot_path,
    config=config,
    forecasts=forecasts,
  )
  optimizer = optimizer or GreedyOptimizer()

  start = snapshot["start_point"]
  start_point = (start["lat"], start["lon"])
  budget = snapshot["budget"]

  days = []
  for day in snapshot["days"]:
    weekday = date.fromisoformat(day["date"]).weekday()
    route = optimizer.optimize_route(
      start_point=start_point,
      snapshot=day["candidates"],
      day_minutes=budget["day_minutes"],
      max_stops=budget["max_stops"],
      weekday=weekday,
    )
    days.append(
      {
        "date": day["date"],
        "weather": day["weather"],
        "stops": route.stops,
        "transfers": route.transfers,
      }
    )

  payload = {
    "city": snapshot["city"],
    "country": snapshot["country"],
    "start_point": snapshot["start_point"],
    "pace": snapshot["pace"],
    "topics": snapshot["topics"],
    "days": days,
  }

  if route_path is not None:
    path = Path(route_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")

  print(
    json.dumps(
      {
        "route_path": None if route_path is None else str(route_path),
        "days": len(days),
        "stops": [len(day["stops"]) for day in days],
      }
    )
  )
  return payload
