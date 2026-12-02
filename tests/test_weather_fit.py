import unittest
from dataclasses import replace
from datetime import date

from scripts.planning_config import (
  DEFAULT_PLANNING_CONFIG,
  BadWeatherThresholds,
  PlanningConfig,
)
from scripts.weather_fit import (
  Forecast,
  assess_weather,
  forecast_for,
  parse_weather_tags,
  weather_fit,
  weather_warning,
)


DAY = date(2026, 6, 1)
GOOD_FORECAST = Forecast(
  date=DAY,
  precip_probability=10,
  precip_mm=0,
  temp_max_c=24,
  temp_min_c=15,
  wind_kmh=12,
)


def config(**thresholds) -> PlanningConfig:
  return replace(
    DEFAULT_PLANNING_CONFIG,
    bad_weather=BadWeatherThresholds(**thresholds),
  )


class WeatherFitTests(unittest.TestCase):
  def test_forecast_for_matches_by_date(self):
    other = replace(GOOD_FORECAST, date=date(2026, 6, 2))

    self.assertIs(forecast_for(DAY, [other, GOOD_FORECAST]), GOOD_FORECAST)
    self.assertIsNone(forecast_for(date(2026, 6, 3), [GOOD_FORECAST]))

  def test_good_weather_is_not_bad(self):
    assessment = assess_weather(DAY, [GOOD_FORECAST], config())

    self.assertEqual(assessment.status, "known")
    self.assertFalse(assessment.bad_weather)
    self.assertEqual(assessment.warnings, [])

  def test_each_bad_weather_threshold_is_applied(self):
    bad_forecasts = [
      replace(GOOD_FORECAST, precip_probability=60),
      replace(GOOD_FORECAST, precip_mm=5),
      replace(GOOD_FORECAST, temp_max_c=35),
      replace(GOOD_FORECAST, temp_min_c=-35),
      replace(GOOD_FORECAST, wind_kmh=50),
    ]

    for forecast in bad_forecasts:
      with self.subTest(forecast=forecast):
        assessment = assess_weather(DAY, [forecast], config())
        self.assertEqual(assessment.status, "known")
        self.assertTrue(assessment.bad_weather)
        self.assertTrue(assessment.warnings)

  def test_missing_forecast_is_unknown(self):
    assessment = assess_weather(DAY, [], config())

    self.assertEqual(assessment.status, "unknown")
    self.assertFalse(assessment.bad_weather)
    self.assertEqual(assessment.warnings, [])
    self.assertEqual(
      assessment.fit_by_tags,
      {tag: 0.0 for tag in ("indoor", "covered", "rain_ok", "shade", "outdoor")},
    )

  def test_incomplete_forecast_is_unknown(self):
    forecast = replace(GOOD_FORECAST, temp_min_c=None)

    assessment = assess_weather(DAY, [forecast], config())

    self.assertEqual(assessment.status, "unknown")
    self.assertFalse(assessment.bad_weather)

  def test_good_weather_fit_by_tag(self):
    assessment = assess_weather(DAY, [GOOD_FORECAST], config())

    self.assertGreater(weather_fit("outdoor", assessment), 0)
    self.assertGreater(weather_fit("shade", assessment), 0)
    self.assertEqual(weather_fit("indoor", assessment), 0)
    self.assertEqual(weather_fit("covered", assessment), 0)
    self.assertEqual(weather_fit("rain_ok", assessment), 0)

  def test_bad_weather_fit_by_tag(self):
    forecast = replace(GOOD_FORECAST, precip_probability=80)
    assessment = assess_weather(DAY, [forecast], config())

    self.assertGreater(weather_fit("indoor", assessment), 0)
    self.assertGreater(weather_fit("covered", assessment), 0)
    self.assertEqual(weather_fit("rain_ok", assessment), 0)
    self.assertLess(weather_fit("shade", assessment), 0)
    self.assertLess(weather_fit("outdoor", assessment), 0)

  def test_unknown_weather_fit_is_neutral(self):
    assessment = assess_weather(DAY, [], config())

    for tags in ("outdoor", "shade", "indoor", "covered", "rain_ok"):
      with self.subTest(tags=tags):
        self.assertEqual(weather_fit(tags, assessment), 0)
        self.assertIsNone(weather_warning(tags, assessment))

  def test_fit_uses_highest_priority_tag(self):
    bad = assess_weather(
      DAY,
      [replace(GOOD_FORECAST, precip_probability=80)],
      config(),
    )
    good = assess_weather(DAY, [GOOD_FORECAST], config())

    self.assertEqual(weather_fit("outdoor,indoor", bad), 1.0)
    self.assertEqual(weather_fit("indoor,outdoor", good), 1.0)

  def test_bad_weather_warnings_for_outdoor_tags(self):
    forecast = replace(GOOD_FORECAST, precip_probability=80)
    assessment = assess_weather(DAY, [forecast], config())

    self.assertIsNotNone(weather_warning("outdoor", assessment))
    self.assertIsNotNone(weather_warning("outdoor,shade", assessment))
    self.assertIsNotNone(weather_warning("shade", assessment))
    self.assertIsNone(weather_warning("indoor", assessment))
    self.assertIsNone(weather_warning("covered", assessment))
    self.assertIsNone(weather_warning("rain_ok", assessment))

  def test_good_weather_has_no_tag_warning(self):
    assessment = assess_weather(DAY, [GOOD_FORECAST], config())

    self.assertIsNone(weather_warning("outdoor", assessment))
    self.assertIsNone(weather_warning("shade", assessment))

  def test_parses_comma_separated_tags(self):
    self.assertEqual(
      parse_weather_tags(" Indoor, covered ,rain_ok "),
      ["indoor", "covered", "rain_ok"],
    )
    self.assertEqual(parse_weather_tags(None), [])


if __name__ == "__main__":
  unittest.main()
