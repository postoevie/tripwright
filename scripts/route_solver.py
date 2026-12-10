"""Walking routing and day route solving for the walking planner.

Stage E of `docs/implementation/walking_route_planning.md` lives here: a walking
travel-time matrix over points, computed from haversine distances and the walking
speed in `scripts/planning_config.py`. Stage F (day route solver) and stage G
(checker) are to be added in this module as well, so the whole route computation
stays in one file.

Only walking is supported in this phase: `mode` accepts `walk` and nothing else,
and no transit mode is ever emitted. A future OTP pedestrian adapter plugs in
behind the same `Router` interface (E3) without changing the matrix contract.
"""

from math import pi, sin, cos, atan2, sqrt
from typing import NamedTuple, Protocol, runtime_checkable

from scripts.candidate_snapshot import MINUTES_PER_DAY
from scripts.planning_config import DEFAULT_PLANNING_CONFIG, PlanningConfig

# Convention shared with the solver: the day start point is passed as the first
# element of `points`, so row/column 0 is "from the start point".
WALK_MODE = "walk"

R = 6371 * 10 ** 3

_Point = tuple[float, float]


class RoutingError(ValueError):
  """Unsupported routing mode or invalid routing parameters."""


class WalkingMatrix(NamedTuple):
  """Square duration and distance matrices, indexed like the input `points`."""

  durations_min: list[list[float]]
  distances_m: list[list[float]]


@runtime_checkable
class Router(Protocol):
  """Routing boundary used by the solver; see `HaversineWalkingRouter`."""

  def matrix(self, points: list[_Point], mode: str = WALK_MODE) -> WalkingMatrix:
    ...


def matrix(
  points: list[_Point],
  mode: str = WALK_MODE,
  config: PlanningConfig = DEFAULT_PLANNING_CONFIG,
  path_factor: float = 1.0,
) -> WalkingMatrix:
  """
  Takes locations list as input and computes walking duration and distance
  matrices between them. Currently, only haversine distances are supported.
  """
  return HaversineWalkingRouter(config=config, path_factor=path_factor).matrix(
    points,
    mode=mode,
  )


class HaversineWalkingRouter:
  """Offline deterministic router for tests and first plans (E2).

  Distance comes from haversine, duration from the configured walking speed.
  `path_factor` scales straight-line distance up to approximate street paths
  (1.0 keeps the pure great-circle distance); it applies to both matrices, so
  durations always match the reported distances.
  """

  def __init__(
    self,
    config: PlanningConfig = DEFAULT_PLANNING_CONFIG,
    path_factor: float = 1.0,
  ):
    if path_factor < 1.0:
      raise RoutingError("path_factor must be 1.0 or greater")
    self.config = config
    self.path_factor = path_factor

  def matrix(self, points: list[_Point], mode: str = WALK_MODE) -> WalkingMatrix:
    """Return walking durations (minutes) and distances (meters) for `points`."""
    if mode != WALK_MODE:
      raise RoutingError(f"unsupported routing mode: {mode}")

    size = len(points)
    # For 'walk' mode, the matrix is symmetric with a zero diagonal, so each pair is measured once.
    # Currently, this is the only supported mode.
    distances_m = [[0.0] * size for _ in range(size)]
    for index, point in enumerate(points):
      for other in range(index + 1, size):
        distance = haversine(point, points[other]) * self.path_factor
        distances_m[index][other] = distance
        distances_m[other][index] = distance

    speed = self.config.walking_speed_m_per_min
    durations_min = [[distance / speed for distance in row] for row in distances_m]

    return WalkingMatrix(durations_min=durations_min, distances_m=distances_m)


def haversine(point1: _Point, point2: _Point) -> float:
  point1 = point_to_rad(point=point1)
  point2 = point_to_rad(point=point2)
  delta_lat = point2[0] - point1[0]
  delta_lon = point2[1] - point1[1]
  a = sin(delta_lat / 2) ** 2 + cos(point1[0]) * cos(point2[0]) * sin(delta_lon / 2) ** 2
  c = 2 * atan2(sqrt(a), sqrt(1 - a))
  return R * c

def point_to_rad(point: _Point) -> _Point:
  return (deg_to_rad(deg=point[0]), deg_to_rad(deg=point[1]))

def deg_to_rad(deg: float) -> float:
  return (deg * pi) / 180


class Route(NamedTuple):
  stops: list[dict]  # Ordered stops with arrival/departure
  transfers: list[dict]  # Walking legs between consecutive points


class RouteOptimizer(Protocol):

  def optimize_route(self, start_point: _Point, snapshot: list[dict]) -> Route:
    """Build a day route from the candidate snapshot and the start point."""
    ...


# A weekday missing from parsed hours means the attraction is closed that day;
# `parse_work_days` only returns windows for open weekdays.
CLOSED_WINDOW = (MINUTES_PER_DAY, MINUTES_PER_DAY)


class GreedyOptimizer:
  """Baseline solver: repeatedly take the best value-per-minute candidate.

  The day starts at `start_of_day` and must end by `start_of_day + day_minutes`.
  A candidate is skipped when it is closed at the arrival time or when its visit
  would overrun the deadline. Unknown `work_days` (None) is kept with a warning,
  never treated as closed.

  Waiting is allowed: arriving before opening means waiting until the window
  opens, and that wait costs budget. `weekday` is the weekday of the planned day
  (0 = Monday); when it is None the hours cannot be checked, so they are treated
  as unknown.
  """

  def optimize_route(
    self,
    start_point: _Point,
    snapshot: list[dict],
    day_minutes: int = 8 * 60,
    start_of_day: int = 8 * 60,
    max_stops: int | None = None,
    weekday: int | None = None,
    config: PlanningConfig = DEFAULT_PLANNING_CONFIG,
  ) -> Route:
    if not snapshot:
      raise ValueError("Empty candidate list")

    remaining = list(snapshot)  # local copy: the caller's list is never mutated
    points = [start_point] + [(c["lat"], c["lon"]) for c in remaining]
    walking = matrix(points, config=config)
    durations = walking.durations_min
    distances = walking.distances_m
    index_by_id = {c["id"]: index + 1 for index, c in enumerate(remaining)}

    deadline = start_of_day + day_minutes
    buffer = config.visit_buffer_minutes

    stops: list[dict] = []
    transfers: list[dict] = []
    clock = start_of_day
    current_index = 0  # matrix index of the current point; 0 is the start point
    current_id = "start"

    while remaining and (max_stops is None or len(stops) < max_stops):
      best = None
      best_key = None

      for position, candidate in enumerate(remaining):
        matrix_index = index_by_id[candidate["id"]]
        travel = durations[current_index][matrix_index]
        arrival = clock + travel

        warnings: list[str] = []
        window = _opening_window(candidate.get("work_days"), weekday)
        if window is None:
          warnings.append("opening hours unknown")
        else:
          open_minute, close_minute = window
          if arrival < open_minute:
            arrival = open_minute  # wait for opening; the wait costs budget
          if arrival >= close_minute:
            continue  # closed when we would arrive

        departure = arrival + candidate["ave_visiting_time"]
        if departure > deadline:
          continue  # visit would overrun the day budget

        cost = departure + buffer - clock
        vpm = candidate["score"] / cost if cost > 0 else float("inf")
        # Higher value per minute wins; ties break on score, then on input order.
        key = (vpm, candidate["score"], -position)
        if best_key is None or key > best_key:
          best_key = key
          best = (
            candidate,
            travel,
            distances[current_index][matrix_index],
            arrival,
            departure,
            warnings,
          )

      if best is None:
        break  # nothing left fits the remaining budget

      candidate, travel, distance, arrival, departure, warnings = best
      matrix_index = index_by_id[candidate["id"]]

      stops.append(
        {
          "attraction_id": candidate["id"],
          "arrival": _format_minute(arrival),
          "departure": _format_minute(departure),
          "warnings": warnings,
        }
      )
      transfers.append(
        {
          "from": current_id,
          "to": candidate["id"],
          "mode": WALK_MODE,
          "duration_min": round(travel, 1),
          "distance_m": round(distance, 1),
        }
      )

      remaining.remove(candidate)
      clock = departure + buffer
      current_index = matrix_index
      current_id = candidate["id"]

    return Route(stops=stops, transfers=transfers)


def _opening_window(
  work_days,
  weekday: int | None,
) -> tuple[int, int] | None:
  """Return (open_minute, close_minute) for the weekday, or None if unknown.

  Accepts both serialized rows (`{"weekday": ...}` dicts, as written by
  `main.create_optimizer_snapshot`) and parsed `WorkDay` tuples. A known weekday
  list without this weekday means the attraction is closed that day.
  """
  if work_days is None or weekday is None:
    return None

  for window in work_days:
    if isinstance(window, dict):
      window_weekday = window["weekday"]
      open_minute, close_minute = window["open_minute"], window["close_minute"]
    else:
      window_weekday = window.weekday
      open_minute, close_minute = window.open_minute, window.close_minute
    if window_weekday == weekday:
      return (open_minute, close_minute)

  return CLOSED_WINDOW


def _format_minute(minute: float) -> str:
  """Format minutes from midnight as "HH:MM" (1440 becomes "24:00")."""
  total = max(0, min(int(round(minute)), MINUTES_PER_DAY))
  return f"{total // 60:02d}:{total % 60:02d}"


from enum import Enum

class OptimizerName(str, Enum):
  greedy = 'greedy'

def make_optimizer(name: OptimizerName) -> RouteOptimizer:
  match name:
    case OptimizerName.greedy:
      return GreedyOptimizer()

if __name__ == "__main__":
  optimizer = make_optimizer(OptimizerName('greedy'))
  center = (44.81622, 20.46030)

  # One day of the optimizer input, as produced by main.create_optimizer_snapshot().
  snapshot = [
    {
      "id": "osm:1",
      "name": "Belgrade Fortress",
      "name_en": "Belgrade Fortress",
      "area": "stari grad",
      "lat": 44.8160,
      "lon": 20.4519,
      "importance": 5,
      "ave_visiting_time": 90,
      "topics": "history",
      "weather_tags": "outdoor",
      "opening_hours": "Mo-Su 00:00-24:00",
      "score": 6.0,
      "score_breakdown": {"importance": 5.0, "topic_match": 1.0, "weather_fit": 0.0, "total": 6.0},
      "work_days": [
        {"weekday": 0, "open_minute": 0, "close_minute": 1440},
        {"weekday": 1, "open_minute": 0, "close_minute": 1440},
        {"weekday": 2, "open_minute": 0, "close_minute": 1440},
        {"weekday": 3, "open_minute": 0, "close_minute": 1440},
        {"weekday": 4, "open_minute": 0, "close_minute": 1440},
        {"weekday": 5, "open_minute": 0, "close_minute": 1440},
        {"weekday": 6, "open_minute": 0, "close_minute": 1440},
      ],
    },
    {
      "id": "osm:2",
      "name": "National Museum",
      "name_en": "National Museum",
      "area": "stari grad",
      "lat": 44.8166,
      "lon": 20.4592,
      "importance": 4,
      "ave_visiting_time": 60,
      "topics": "history,art",
      "weather_tags": "indoor",
      "opening_hours": "Mo-Fr 10:00-18:00",
      "score": 5.0,
      "score_breakdown": {"importance": 4.0, "topic_match": 1.0, "weather_fit": 0.0, "total": 5.0},
      "work_days": [
        {"weekday": 0, "open_minute": 600, "close_minute": 1080},
        {"weekday": 1, "open_minute": 600, "close_minute": 1080},
        {"weekday": 2, "open_minute": 600, "close_minute": 1080},
        {"weekday": 3, "open_minute": 600, "close_minute": 1080},
        {"weekday": 4, "open_minute": 600, "close_minute": 1080},
      ],
    },
    {
      "id": "osm:3",
      "name": "Temple of Saint Sava",
      "name_en": "Temple of Saint Sava",
      "area": "vracar",
      "lat": 44.798100,
      "lon": 20.469116,
      "importance": 3,
      "ave_visiting_time": 45,
      "topics": "architecture",
      "weather_tags": "covered",
      "opening_hours": None,
      "score": 3.0,
      "score_breakdown": {"importance": 3.0, "topic_match": 0.0, "weather_fit": 0.0, "total": 3.0},
      "work_days": None,  # unknown hours: allowed with a warning
    },
  ]

  route = optimizer.optimize_route(
    start_point=center,
    snapshot=snapshot,
    day_minutes=8 * 60,
    start_of_day=8 * 60,
    max_stops=6,
    weekday=0,  # Monday, matching the mock snapshot above
  )

  names = {candidate["id"]: candidate["name"] for candidate in snapshot}
  trail = ["Start"]
  for stop, transfer in zip(route.stops, route.transfers):
    duration = transfer["duration_min"]
    name = names[stop["attraction_id"]]
    arrival = stop["arrival"]
    departure = stop["departure"]
    trail.append(f" --{duration}min--> {name} [{arrival}-{departure}]")
  print("".join(trail))
