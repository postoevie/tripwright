"""Planning-stage configuration, including pace budgets.

The values here are defaults for the walking-only planner. They are kept in code
and can be overridden with a JSON file through `load_planning_config`.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path


PACE_NAMES = ("relaxed", "moderate", "intensive")


class PlanningConfigError(ValueError):
  """Invalid planning configuration."""


@dataclass(frozen=True)
class PaceBudget:
  day_minutes: int
  max_stops: int
  top_n: int

  def __post_init__(self):
    if self.day_minutes <= 0:
      raise PlanningConfigError("day_minutes must be positive")
    if self.max_stops <= 0:
      raise PlanningConfigError("max_stops must be positive")
    if self.top_n <= 0:
      raise PlanningConfigError("top_n must be positive")


@dataclass(frozen=True)
class BadWeatherThresholds:
  precip_probability: float = 60.0
  precip_mm: float = 5.0
  temp_max_c: float = 35.0
  temp_min_c: float = -35.0
  wind_kmh: float = 50.0

  def __post_init__(self):
    for name in ("precip_probability", "precip_mm", "temp_max_c", "wind_kmh"):
      if getattr(self, name) < 0:
        raise PlanningConfigError(f"{name} must not be negative")
    if self.temp_min_c > self.temp_max_c:
      raise PlanningConfigError("temp_min_c must not be greater than temp_max_c")


@dataclass(frozen=True)
class PlanningConfig:
  pace: dict[str, PaceBudget]
  walking_speed_m_per_min: float
  bad_weather: BadWeatherThresholds = field(default_factory=BadWeatherThresholds)
  visit_buffer_minutes: int = 10

  def __post_init__(self):
    missing = set(PACE_NAMES) - set(self.pace)
    unknown = set(self.pace) - set(PACE_NAMES)
    if missing:
      raise PlanningConfigError(f"missing pace budgets: {sorted(missing)}")
    if unknown:
      raise PlanningConfigError(f"unknown pace budgets: {sorted(unknown)}")
    if self.walking_speed_m_per_min <= 0:
      raise PlanningConfigError("walking_speed_m_per_min must be positive")
    if self.visit_buffer_minutes < 0:
      raise PlanningConfigError("visit_buffer_minutes must not be negative")

  def budget_for(self, pace: str) -> PaceBudget:
    try:
      return self.pace[pace]
    except KeyError:
      raise PlanningConfigError(f"unknown pace: {pace}") from None


DEFAULT_PLANNING_CONFIG = PlanningConfig(
  pace={
    "relaxed": PaceBudget(day_minutes=300, max_stops=4, top_n=24),
    "moderate": PaceBudget(day_minutes=420, max_stops=6, top_n=36),
    "intensive": PaceBudget(day_minutes=540, max_stops=8, top_n=48),
  },
  walking_speed_m_per_min=80.0,
  bad_weather=BadWeatherThresholds(),
  visit_buffer_minutes=10,
)


def load_planning_config(path: str | Path | None = None) -> PlanningConfig:
  """Load planning config from JSON, or return the built-in defaults."""
  if path is None:
    return DEFAULT_PLANNING_CONFIG

  try:
    raw = json.loads(Path(path).read_text())
  except OSError as exc:
    raise PlanningConfigError(f"cannot read planning config: {exc}") from exc
  except json.JSONDecodeError as exc:
    raise PlanningConfigError(f"invalid planning config JSON: {exc}") from exc

  if not isinstance(raw, dict):
    raise PlanningConfigError("planning config must be a JSON object")

  try:
    pace = {
      name: PaceBudget(**values)
      for name, values in raw["pace"].items()
    }
    return PlanningConfig(
      pace=pace,
      walking_speed_m_per_min=float(raw["walking_speed_m_per_min"]),
      bad_weather=BadWeatherThresholds(**raw.get("bad_weather", {})),
      visit_buffer_minutes=int(raw["visit_buffer_minutes"]),
    )
  except (KeyError, TypeError, ValueError) as exc:
    if isinstance(exc, PlanningConfigError):
      raise
    raise PlanningConfigError(f"invalid planning config: {exc}") from exc
