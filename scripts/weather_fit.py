"""Weather-fit scoring for stored attraction weather tags.

The module is deterministic. It converts a daily forecast into an assessment,
then maps that assessment to a score and warning for comma-separated
`weather_tags` stored in SQLite.
"""

from dataclasses import dataclass
from datetime import date
from typing import Literal

from scripts.planning_config import PlanningConfig


WeatherStatus = Literal["known", "unknown"]

FORECAST_FIELDS = (
  "precip_probability",
  "precip_mm",
  "temp_max_c",
  "temp_min_c",
  "wind_kmh",
)

GOOD_WEATHER_FIT = {
  "outdoor": 1.0,
  "shade": 0.5,
  "indoor": 0.0,
  "covered": 0.0,
  "rain_ok": 0.0,
}

BAD_WEATHER_FIT = {
  "indoor": 1.0,
  "covered": 0.5,
  "rain_ok": 0.0,
  "shade": -0.5,
  "outdoor": -1.0,
}

UNKNOWN_WEATHER_FIT = {
  "indoor": 0.0,
  "covered": 0.0,
  "rain_ok": 0.0,
  "shade": 0.0,
  "outdoor": 0.0,
}

GOOD_TAG_PRIORITY = ("outdoor", "shade", "covered", "rain_ok", "indoor")
BAD_TAG_PRIORITY = ("indoor", "covered", "rain_ok", "shade", "outdoor")
UNKNOWN_TAG_PRIORITY = ("indoor", "covered", "rain_ok", "shade", "outdoor")


@dataclass(frozen=True)
class Forecast:
  date: date
  precip_probability: float | None = None
  precip_mm: float | None = None
  temp_max_c: float | None = None
  temp_min_c: float | None = None
  wind_kmh: float | None = None


@dataclass(frozen=True)
class WeatherAssessment:
  date: date
  status: WeatherStatus
  bad_weather: bool
  warnings: list[str]
  fit_by_tags: dict[str, float]


def forecast_for(day: date, forecasts: list[Forecast]) -> Forecast | None:
  for forecast in forecasts:
    if forecast.date == day:
      return forecast
  return None


def parse_weather_tags(weather_tags: str | None) -> list[str]:
  return [
    tag.strip().lower()
    for tag in (weather_tags or "").split(",")
    if tag.strip()
  ]


def assess_weather(
  day: date,
  forecasts: list[Forecast],
  config: PlanningConfig,
) -> WeatherAssessment:
  forecast = forecast_for(day, forecasts)
  if forecast is None or any(
    getattr(forecast, field_name) is None for field_name in FORECAST_FIELDS
  ):
    return WeatherAssessment(
      date=day,
      status="unknown",
      bad_weather=False,
      warnings=[],
      fit_by_tags=dict(UNKNOWN_WEATHER_FIT),
    )

  thresholds = config.bad_weather
  warnings = []
  if forecast.precip_probability >= thresholds.precip_probability:
    warnings.append("high precipitation probability")
  if forecast.precip_mm >= thresholds.precip_mm:
    warnings.append("heavy precipitation")
  if forecast.temp_max_c >= thresholds.temp_max_c:
    warnings.append("high maximum temperature")
  if forecast.temp_min_c <= thresholds.temp_min_c:
    warnings.append("low minimum temperature")
  if forecast.wind_kmh >= thresholds.wind_kmh:
    warnings.append("high wind")

  bad_weather = bool(warnings)
  return WeatherAssessment(
    date=day,
    status="known",
    bad_weather=bad_weather,
    warnings=warnings,
    fit_by_tags=dict(BAD_WEATHER_FIT if bad_weather else GOOD_WEATHER_FIT),
  )


def weather_fit(weather_tags: str | None, assessment: WeatherAssessment) -> float:
  tags = set(parse_weather_tags(weather_tags))
  if assessment.status == "unknown":
    priority = UNKNOWN_TAG_PRIORITY
  elif assessment.bad_weather:
    priority = BAD_TAG_PRIORITY
  else:
    priority = GOOD_TAG_PRIORITY

  for tag in priority:
    if tag in tags:
      return assessment.fit_by_tags.get(tag, 0.0)
  return 0.0


def weather_warning(
  weather_tags: str | None,
  assessment: WeatherAssessment,
) -> str | None:
  if assessment.status != "known" or not assessment.bad_weather:
    return None
  tags = set(parse_weather_tags(weather_tags))
  if tags & {"outdoor", "shade"}:
    return "Outdoor landmark on a bad-weather day."
  return None
