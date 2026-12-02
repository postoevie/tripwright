import json
import tempfile
import unittest
from pathlib import Path

from scripts.planning_config import (
  DEFAULT_PLANNING_CONFIG,
  BadWeatherThresholds,
  PaceBudget,
  PlanningConfig,
  PlanningConfigError,
  load_planning_config,
)


class PlanningConfigTests(unittest.TestCase):
  def test_defaults_cover_all_paces(self):
    for pace in ("relaxed", "moderate", "intensive"):
      budget = DEFAULT_PLANNING_CONFIG.budget_for(pace)
      self.assertIsInstance(budget, PaceBudget)
      self.assertGreater(budget.day_minutes, 0)
      self.assertGreater(budget.max_stops, 0)
      self.assertGreater(budget.top_n, 0)

  def test_unknown_pace_is_rejected(self):
    with self.assertRaises(PlanningConfigError):
      DEFAULT_PLANNING_CONFIG.budget_for("fast")

  def test_config_requires_all_paces(self):
    with self.assertRaises(PlanningConfigError):
      PlanningConfig(
        pace={"relaxed": PaceBudget(300, 4, 24)},
        walking_speed_m_per_min=80,
      )

  def test_loads_json_config(self):
    raw = {
      "pace": {
        "relaxed": {"day_minutes": 240, "max_stops": 3, "top_n": 12},
        "moderate": {"day_minutes": 360, "max_stops": 5, "top_n": 24},
        "intensive": {"day_minutes": 480, "max_stops": 7, "top_n": 36},
      },
      "walking_speed_m_per_min": 75,
      "bad_weather": {
        "precip_probability": 50,
        "precip_mm": 4,
        "temp_max_c": 30,
        "temp_min_c": -20,
        "wind_kmh": 40,
      },
      "visit_buffer_minutes": 5,
    }
    with tempfile.TemporaryDirectory() as tmp:
      path = Path(tmp) / "planning.json"
      path.write_text(json.dumps(raw))

      config = load_planning_config(path)

    self.assertEqual(config.budget_for("moderate"), PaceBudget(360, 5, 24))
    self.assertEqual(config.walking_speed_m_per_min, 75)
    self.assertEqual(config.bad_weather.precip_probability, 50)
    self.assertEqual(config.bad_weather.temp_min_c, -20)
    self.assertEqual(config.visit_buffer_minutes, 5)

  def test_default_bad_weather_includes_min_temperature(self):
    self.assertEqual(DEFAULT_PLANNING_CONFIG.bad_weather.temp_min_c, -35)

  def test_rejects_min_temperature_above_max_temperature(self):
    with self.assertRaises(PlanningConfigError):
      PlanningConfig(
        pace={
          "relaxed": PaceBudget(300, 4, 24),
          "moderate": PaceBudget(420, 6, 36),
          "intensive": PaceBudget(540, 8, 48),
        },
        walking_speed_m_per_min=80,
        bad_weather=BadWeatherThresholds(temp_max_c=10, temp_min_c=20),
      )

  def test_rejects_invalid_json(self):
    with tempfile.TemporaryDirectory() as tmp:
      path = Path(tmp) / "planning.json"
      path.write_text("{not json")

      with self.assertRaises(PlanningConfigError):
        load_planning_config(path)
