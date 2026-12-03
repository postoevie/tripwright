import unittest
from dataclasses import replace

from scripts.planning_config import DEFAULT_PLANNING_CONFIG
from scripts.route_solver import (
  HaversineWalkingRouter,
  Router,
  RoutingError,
  WALK_MODE,
  WalkingMatrix,
  haversine,
  matrix,
)


START = (44.8176, 20.4532)
FORTRESS = (44.8160, 20.4519)
TEMPLE = (44.7959, 20.4759)

# One degree of latitude on the haversine sphere used by the router.
ONE_DEGREE_M = 111194.92664455873


class MatrixTests(unittest.TestCase):
  def test_returns_named_matrices(self):
    result = matrix([START, FORTRESS])

    self.assertIsInstance(result, WalkingMatrix)
    durations, distances = result
    self.assertIs(durations, result.durations_min)
    self.assertIs(distances, result.distances_m)

  def test_matrices_are_symmetric_with_zero_diagonal(self):
    points = [START, FORTRESS, TEMPLE]
    result = matrix(points)

    for index, row in enumerate(result.distances_m):
      self.assertAlmostEqual(row[index], 0.0)
      for other in range(index + 1, len(row)):
        self.assertAlmostEqual(row[other], result.distances_m[other][index])
        self.assertAlmostEqual(
          result.durations_min[index][other],
          result.durations_min[other][index],
        )

  def test_duration_matches_distance_and_walking_speed(self):
    result = matrix([(0.0, 0.0), (1.0, 0.0)])

    self.assertAlmostEqual(result.distances_m[0][1], ONE_DEGREE_M, places=4)
    speed = DEFAULT_PLANNING_CONFIG.walking_speed_m_per_min
    self.assertAlmostEqual(result.durations_min[0][1], ONE_DEGREE_M / speed, places=6)

  def test_start_point_is_included_as_first_index(self):
    points = [START, FORTRESS, TEMPLE]
    result = matrix(points)

    self.assertEqual(len(result.distances_m), len(points))
    self.assertEqual(len(result.durations_min), len(points))
    # Row 0 is travel time from the start point to every other point.
    self.assertAlmostEqual(result.durations_min[0][0], 0.0)
    self.assertGreater(result.durations_min[0][2], result.durations_min[0][1])

  def test_single_and_empty_point_lists(self):
    self.assertEqual(matrix([START]).distances_m, [[0.0]])
    self.assertEqual(matrix([START]).durations_min, [[0.0]])
    self.assertEqual(matrix([]).distances_m, [])
    self.assertEqual(matrix([]).durations_min, [])

  def test_mode_defaults_to_walk(self):
    points = [START, FORTRESS]

    self.assertEqual(matrix(points).distances_m, matrix(points, mode=WALK_MODE).distances_m)


class HaversineWalkingRouterTests(unittest.TestCase):
  def test_transit_modes_are_rejected(self):
    router = HaversineWalkingRouter()

    for mode in ("transit", "bus", "car", "bike", "walk "):
      with self.subTest(mode=mode):
        with self.assertRaises(RoutingError) as ctx:
          router.matrix([START, FORTRESS], mode=mode)
        self.assertIn("unsupported routing mode", str(ctx.exception))

  def test_custom_walking_speed_changes_duration_only(self):
    points = [START, FORTRESS]
    slower_config = replace(DEFAULT_PLANNING_CONFIG, walking_speed_m_per_min=40.0)

    baseline = matrix(points)
    slower = matrix(points, config=slower_config)

    self.assertEqual(baseline.distances_m, slower.distances_m)
    self.assertAlmostEqual(baseline.durations_min[0][1] * 2, slower.durations_min[0][1])

  def test_path_factor_scales_distance_and_duration(self):
    points = [START, FORTRESS]
    straight = matrix(points)
    detoured = matrix(points, path_factor=1.3)

    self.assertAlmostEqual(straight.distances_m[0][1] * 1.3, detoured.distances_m[0][1])
    self.assertAlmostEqual(
      straight.durations_min[0][1] * 1.3,
      detoured.durations_min[0][1],
    )

  def test_path_factor_below_one_is_rejected(self):
    with self.assertRaises(RoutingError):
      HaversineWalkingRouter(path_factor=0.9)

  def test_matches_haversine_pairwise(self):
    points = [START, FORTRESS, TEMPLE]
    result = matrix(points)

    for index, point in enumerate(points):
      for other, other_point in enumerate(points):
        self.assertAlmostEqual(
          result.distances_m[index][other],
          haversine(point, other_point),
        )

  def test_is_a_router(self):
    self.assertIsInstance(HaversineWalkingRouter(), Router)


if __name__ == "__main__":
  unittest.main()
