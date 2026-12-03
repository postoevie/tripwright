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
    # The matrix is symmetric with a zero diagonal, so each pair is measured once.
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

if __name__ == "__main__":
  # Kalemegdan (start point), Belgrade Fortress museum, Temple of Saint Sava.
  points = [(44.8176, 20.4532), (44.8160, 20.4519), (44.7959, 20.4759)]
  result = matrix(points)
  print(result.durations_min)
  print(result.distances_m)
