import sqlite3
import unittest
from datetime import date

from scripts.attractions_db import create_db
from scripts.candidate_snapshot import (
  SNAPSHOT_COLUMNS,
  SNAPSHOT_ROW_FIELDS,
  WorkDay,
  apply_hard_filters,
  build_candidate_snapshot,
  fetch_routing_candidates,
  opening_hours_match_date,
  parse_work_days,
  score_candidates,
  topic_match,
)
from scripts.planning_config import DEFAULT_PLANNING_CONFIG, PaceBudget, PlanningConfig
from scripts.weather_fit import Forecast, WeatherAssessment, assess_weather


class SnapshotFixture(unittest.TestCase):
  """In-memory DB with one insertable attraction; shared by snapshot tests."""

  def setUp(self):
    self.conn = sqlite3.connect(":memory:")
    create_db(self.conn)

  def tearDown(self):
    self.conn.close()

  def add_attraction(
    self,
    id: str,
    city: str = "Belgrade",
    country: str = "Serbia",
    lat: float | None = 44.8,
    lon: float | None = 20.5,
    ave_visiting_time: int | None = 30,
    **overrides,
  ):
    values = {
      "id": id,
      "source": "osm",
      "name": f"Place {id}",
      "name_en": f"Place {id} EN",
      "city": city,
      "country": country,
      "area": "stari grad",
      "lat": lat,
      "lon": lon,
      "importance": 5,
      "opening_hours": "Mo-Fr 09:00-17:00",
      "ave_visiting_time": ave_visiting_time,
      "topics": "history",
      "weather_tags": "outdoor",
      "description": "long text that must not leak into the snapshot",
      "source_links": "https://example.test",
    }
    values.update(overrides)
    columns = ", ".join(values)
    placeholders = ", ".join("?" for _ in values)
    self.conn.execute(
      f"INSERT INTO attractions ({columns}) VALUES ({placeholders})",
      tuple(values.values()),
    )


class CandidateSnapshotTests(SnapshotFixture):
  def test_returns_only_requested_city_and_country(self):
    self.add_attraction("osm:1")
    self.add_attraction("osm:2", city="Novi Sad")
    self.add_attraction("osm:3", country="Montenegro")
    self.add_attraction("osm:4", city="Belgrade", country="Montenegro")

    rows = fetch_routing_candidates(self.conn, "Belgrade", "Serbia")

    self.assertEqual([row["id"] for row in rows], ["osm:1"])

  def test_excludes_rows_missing_routing_fields(self):
    self.add_attraction("osm:1")
    self.add_attraction("osm:2", lat=None)
    self.add_attraction("osm:3", lon=None)
    self.add_attraction("osm:4", ave_visiting_time=None)

    rows = fetch_routing_candidates(self.conn, "Belgrade", "Serbia")

    self.assertEqual([row["id"] for row in rows], ["osm:1"])

  def test_keeps_rows_with_optional_fields_missing(self):
    self.add_attraction(
      "osm:1",
      importance=None,
      opening_hours=None,
      area=None,
      topics=None,
      weather_tags=None,
    )

    rows = fetch_routing_candidates(self.conn, "Belgrade", "Serbia")

    self.assertEqual([row["id"] for row in rows], ["osm:1"])
    self.assertIsNone(rows[0]["importance"])
    self.assertIsNone(rows[0]["opening_hours"])

  def test_snapshot_contains_only_columns_needed_downstream(self):
    self.add_attraction("osm:1")

    rows = fetch_routing_candidates(self.conn, "Belgrade", "Serbia")

    self.assertEqual(tuple(rows[0]), SNAPSHOT_COLUMNS)
    for forbidden in ("description", "source_links", "wikidata_id"):
      self.assertNotIn(forbidden, rows[0])

  def test_order_is_deterministic_by_id(self):
    for id in ("osm:30", "osm:1", "osm:200", "osm:2"):
      self.add_attraction(id)

    rows = fetch_routing_candidates(self.conn, "Belgrade", "Serbia")
    again = fetch_routing_candidates(self.conn, "Belgrade", "Serbia")

    self.assertEqual(
      [row["id"] for row in rows],
      [row["id"] for row in again],
    )

  def test_empty_result_for_unknown_city(self):
    self.add_attraction("osm:1")

    rows = fetch_routing_candidates(self.conn, "Niš", "Serbia")

    self.assertEqual(rows, [])

class ParseWorkDaysTests(unittest.TestCase):
  def test_simple_range(self):
    self.assertEqual(
      parse_work_days("Mo-We 09:00-17:00"),
      (WorkDay(0, 540, 1020), WorkDay(1, 540, 1020), WorkDay(2, 540, 1020)),
    )

  def test_comma_separated_days_and_ranges(self):
    self.assertEqual(
      parse_work_days("Tu-Th,Sa 10:00-17:00"),
      (
        WorkDay(1, 600, 1020),
        WorkDay(2, 600, 1020),
        WorkDay(3, 600, 1020),
        WorkDay(5, 600, 1020),
      ),
    )

  def test_wrap_around_range(self):
    # Sa-Mo → Sa, Su, Mo, stored sorted by weekday (Mo first).
    self.assertEqual(
      parse_work_days("Sa-Mo 10:00-18:00"),
      (WorkDay(0, 600, 1080), WorkDay(5, 600, 1080), WorkDay(6, 600, 1080)),
    )

  def test_off_day_excluded(self):
    self.assertEqual(
      parse_work_days("Mo off; Tu-Su 10:00-22:00"),
      tuple(WorkDay(weekday, 600, 1320) for weekday in range(1, 7)),
    )

  def test_off_applies_to_already_open_day(self):
    self.assertEqual(
      [window.weekday for window in parse_work_days("Mo-Su 10:00-18:00; Mo off")],
      [1, 2, 3, 4, 5, 6],
    )

  def test_24_7(self):
    self.assertEqual(
      parse_work_days("24/7"),
      tuple(WorkDay(weekday, 0, 1440) for weekday in range(7)),
    )

  def test_end_of_day_is_1440_not_zero(self):
    # time.fromisoformat("24:00") would silently wrap to 00:00.
    self.assertEqual(parse_work_days("Mo-Fr 08:00-24:00")[0], WorkDay(0, 480, 1440))

  def test_open_ended_range(self):
    self.assertEqual(parse_work_days("Mo 09:00+"), (WorkDay(0, 540, 1440),))

  def test_day_without_times_is_all_day(self):
    self.assertEqual(
      parse_work_days("Mo-Fr"),
      tuple(WorkDay(weekday, 0, 1440) for weekday in range(5)),
    )

  def test_hours_without_leading_zero(self):
    self.assertEqual(parse_work_days("Mo 8:00-20:00"), (WorkDay(0, 480, 1200),))

  def test_compact_hours(self):
    self.assertEqual(parse_work_days("Mo-Fr 08-20")[0], WorkDay(0, 480, 1200))

  def test_lunch_break_is_unsupported(self):
    # Known limitation: several windows on one day parse as unknown.
    self.assertIsNone(parse_work_days("Mo 08:00-12:00,14:00-18:00"))

  def test_overnight_window_is_unsupported(self):
    # Known limitation: windows crossing midnight parse as unknown.
    self.assertIsNone(parse_work_days("Mo 18:00-02:00"))

  def test_only_off_rules_is_unknown(self):
    self.assertIsNone(parse_work_days("Mo off"))

  def test_unknown_values_return_none(self):
    for value in (None, "", "   ", "PH off; Mo-Sa 09:00-17:00", "sunrise-sunset"):
      with self.subTest(value=value):
        self.assertIsNone(parse_work_days(value))

  def test_ordering_is_deterministic(self):
    self.assertEqual(
      parse_work_days("Fr-Mo 10:00-18:00"),
      parse_work_days("Mo,Fr-Su 10:00-18:00"),
    )


class OpeningHoursMatchDateTests(unittest.TestCase):
  # 2026-06-01 is Monday, 06-02 Tue, 06-06 Sat, 06-07 Sun
  MONDAY = date(2026, 6, 1)
  TUESDAY = date(2026, 6, 2)
  SATURDAY = date(2026, 6, 6)
  SUNDAY = date(2026, 6, 7)

  def test_open_on_matching_day(self):
    self.assertTrue(
      opening_hours_match_date(parse_work_days("Mo-Fr 09:00-17:00"), self.MONDAY),
    )
    self.assertTrue(
      opening_hours_match_date(parse_work_days("Mo-Fr 09:00-17:00"), self.TUESDAY),
    )

  def test_closed_on_non_matching_day(self):
    self.assertFalse(
      opening_hours_match_date(parse_work_days("Mo-Fr 09:00-17:00"), self.SATURDAY),
    )

  def test_off_day_returns_false(self):
    self.assertFalse(
      opening_hours_match_date(
        parse_work_days("Mo off; Tu-Su 10:00-22:00"),
        self.MONDAY,
      ),
    )

  def test_unknown_hours_returns_none(self):
    self.assertIsNone(opening_hours_match_date(None, self.MONDAY))
    self.assertIsNone(
      opening_hours_match_date(parse_work_days("PH closed"), self.MONDAY),
    )


class ApplyHardFiltersTests(unittest.TestCase):
  MONDAY = date(2026, 6, 1)
  SATURDAY = date(2026, 6, 6)

  def _candidate(self, id: str, opening_hours):
    return {
      "id": id,
      "name": f"Place {id}",
      "opening_hours": opening_hours,
      "work_days": parse_work_days(opening_hours),
    }

  def test_excludes_closed_on_target_day(self):
    candidates = [
      self._candidate("osm:1", "Mo-Fr 09:00-17:00"),
      self._candidate("osm:2", "Tu-Su 10:00-18:00"),
    ]
    kept, excluded = apply_hard_filters(candidates, self.MONDAY)
    self.assertEqual([c["id"] for c in kept], ["osm:1"])
    self.assertEqual([c["id"] for c in excluded], ["osm:2"])
    self.assertEqual(excluded[0]["filter_reason"], "closed_on_weekday")

  def test_keeps_unknown_hours(self):
    candidates = [
      self._candidate("osm:1", ""),
      self._candidate("osm:2", None),
      self._candidate("osm:3", "PH off; Mo-Sa 09:00-17:00"),
    ]
    kept, excluded = apply_hard_filters(candidates, self.MONDAY)
    self.assertEqual([c["id"] for c in kept], ["osm:1", "osm:2", "osm:3"])
    self.assertEqual(excluded, [])

  def test_empty_input(self):
    kept, excluded = apply_hard_filters([], self.MONDAY)
    self.assertEqual(kept, [])
    self.assertEqual(excluded, [])

  def test_off_range_excluded(self):
    candidates = [
      self._candidate("osm:1", "Mo-Fr 09:00-15:00; Sa-Su off"),
    ]
    kept, excluded = apply_hard_filters(candidates, self.SATURDAY)
    self.assertEqual(kept, [])
    self.assertEqual(excluded[0]["id"], "osm:1")


class TopicMatchTests(unittest.TestCase):
  def test_share_of_requested_topics(self):
    self.assertEqual(topic_match("history,art", ["history", "architecture"]), 0.5)
    self.assertEqual(topic_match("history,art", ["history"]), 1.0)
    self.assertEqual(topic_match("culture", ["history", "art"]), 0.0)

  def test_case_insensitive(self):
    self.assertEqual(topic_match("History,ART", ["history", "art"]), 1.0)

  def test_empty_inputs(self):
    self.assertEqual(topic_match("history", []), 0.0)
    self.assertEqual(topic_match(None, ["history"]), 0.0)
    self.assertEqual(topic_match("", ["history"]), 0.0)


class ScoreCandidatesTests(unittest.TestCase):
  MONDAY = date(2026, 6, 1)

  def _assessment(self, *, bad: bool, known: bool = True) -> WeatherAssessment:
    if not known:
      return assess_weather(self.MONDAY, [], DEFAULT_PLANNING_CONFIG)
    forecast = Forecast(
      date=self.MONDAY,
      precip_probability=90 if bad else 10,
      precip_mm=20 if bad else 0,
      temp_max_c=24,
      temp_min_c=15,
      wind_kmh=12,
    )
    return assess_weather(self.MONDAY, [forecast], DEFAULT_PLANNING_CONFIG)

  def _candidate(self, **overrides) -> dict:
    values = {
      "id": "osm:1",
      "importance": 2,
      "topics": "history",
      "weather_tags": "indoor",
    }
    values.update(overrides)
    return values

  def test_raw_sum_and_breakdown(self):
    scored = score_candidates(
      [self._candidate()],
      ["history"],
      self._assessment(bad=True),
    )
    breakdown = scored[0]["score_breakdown"]
    self.assertEqual(breakdown["importance"], 2.0)
    self.assertEqual(breakdown["topic_match"], 1.0)
    self.assertEqual(breakdown["weather_fit"], 1.0)  # indoor on a bad day
    self.assertEqual(breakdown["total"], 4.0)
    self.assertEqual(scored[0]["score"], 4.0)

  def test_bad_weather_penalizes_outdoor(self):
    scored = score_candidates(
      [self._candidate(weather_tags="outdoor")],
      ["history"],
      self._assessment(bad=True),
    )
    self.assertEqual(scored[0]["score_breakdown"]["weather_fit"], -1.0)
    self.assertEqual(scored[0]["score"], 2.0)

  def test_unknown_assessment_is_neutral(self):
    scored = score_candidates(
      [self._candidate(weather_tags="outdoor")],
      ["history"],
      self._assessment(bad=False, known=False),
    )
    self.assertEqual(scored[0]["score_breakdown"]["weather_fit"], 0.0)
    self.assertEqual(scored[0]["score"], 3.0)

  def test_missing_or_bad_importance_counts_as_zero(self):
    scored = score_candidates(
      [self._candidate(importance=None), self._candidate(id="osm:2", importance="x")],
      [],
      self._assessment(bad=False, known=False),
    )
    self.assertEqual(scored[0]["score_breakdown"]["importance"], 0.0)
    self.assertEqual(scored[1]["score_breakdown"]["importance"], 0.0)

  def test_input_rows_not_mutated_and_order_kept(self):
    candidates = [self._candidate(id="osm:2"), self._candidate(id="osm:1")]
    scored = score_candidates(candidates, ["history"], self._assessment(bad=False))
    self.assertEqual([row["id"] for row in scored], ["osm:2", "osm:1"])
    for row in candidates:
      self.assertNotIn("score", row)
      self.assertNotIn("score_breakdown", row)

  def test_same_inputs_same_scores(self):
    candidates = [self._candidate(topics="history,art", weather_tags="shade")]
    assessment = self._assessment(bad=True)
    first = score_candidates(candidates, ["art", "nature"], assessment)
    second = score_candidates(candidates, ["art", "nature"], assessment)
    self.assertEqual(first, second)

  def test_different_topics_change_score(self):
    candidate = [self._candidate(topics="history,art")]
    assessment = self._assessment(bad=False, known=False)
    with_history = score_candidates(candidate, ["history"], assessment)
    with_nature = score_candidates(candidate, ["nature"], assessment)
    self.assertGreater(with_history[0]["score"], with_nature[0]["score"])


class BuildCandidateSnapshotTests(SnapshotFixture):
  MONDAY = date(2026, 6, 1)

  def _config(self, relaxed: int, moderate: int, intensive: int) -> PlanningConfig:
    return PlanningConfig(
      pace={
        "relaxed": PaceBudget(day_minutes=300, max_stops=4, top_n=relaxed),
        "moderate": PaceBudget(day_minutes=420, max_stops=6, top_n=moderate),
        "intensive": PaceBudget(day_minutes=540, max_stops=8, top_n=intensive),
      },
      walking_speed_m_per_min=80.0,
    )

  def _unknown(self) -> WeatherAssessment:
    return assess_weather(self.MONDAY, [], DEFAULT_PLANNING_CONFIG)

  def _build(self, pace="moderate", topics=("history",), config=None):
    return build_candidate_snapshot(
      self.conn,
      "Belgrade",
      "Serbia",
      self.MONDAY,
      list(topics),
      pace,
      self._unknown(),
      config=config or DEFAULT_PLANNING_CONFIG,
    )

  def test_same_db_and_request_same_snapshot(self):
    for id in ("osm:3", "osm:1", "osm:2"):
      self.add_attraction(id, importance=2, topics="history,art")

    self.assertEqual(self._build(), self._build())

  def test_different_topics_change_ordering_and_score(self):
    self.add_attraction("osm:1", importance=2, topics="history")
    self.add_attraction("osm:2", importance=2, topics="nature")

    history = self._build(topics=("history",))
    nature = self._build(topics=("nature",))

    self.assertEqual([row["id"] for row in history], ["osm:1", "osm:2"])
    self.assertEqual([row["id"] for row in nature], ["osm:2", "osm:1"])

  def test_cut_to_top_n_by_pace(self):
    for i in range(1, 6):  # five candidates
      self.add_attraction(f"osm:{i}", importance=i)
    config = self._config(relaxed=2, moderate=3, intensive=10)

    self.assertEqual(len(self._build(pace="relaxed", config=config)), 2)
    self.assertEqual(len(self._build(pace="moderate", config=config)), 3)
    self.assertEqual(len(self._build(pace="intensive", config=config)), 5)

  def test_cut_keeps_highest_score_first(self):
    self.add_attraction("osm:1", importance=1)
    self.add_attraction("osm:2", importance=3)
    self.add_attraction("osm:3", importance=2)
    config = self._config(relaxed=2, moderate=2, intensive=2)

    snapshot = self._build(config=config)

    self.assertEqual([row["id"] for row in snapshot], ["osm:2", "osm:3"])

  def test_ordering_score_desc_then_importance_desc(self):
    self.add_attraction("osm:1", importance=3, topics="history")  # 3 + 1 = 4
    self.add_attraction("osm:2", importance=2, topics="history")  # 2 + 1 = 3
    self.add_attraction("osm:3", importance=2, topics="nature")   # 2 + 0 = 2

    snapshot = self._build(topics=("history",))

    self.assertEqual([row["id"] for row in snapshot], ["osm:1", "osm:2", "osm:3"])

  def test_importance_breaks_score_tie(self):
    # Both total 3.0: osm:a (imp 3, topic 0) vs osm:b (imp 2, topic 1).
    self.add_attraction("osm:a", importance=3, topics="nature")
    self.add_attraction("osm:b", importance=2, topics="history")

    snapshot = self._build(topics=("history",))

    self.assertEqual(snapshot[0]["score"], snapshot[1]["score"])
    self.assertEqual([row["id"] for row in snapshot], ["osm:a", "osm:b"])

  def test_rows_have_only_snapshot_contract_fields(self):
    self.add_attraction("osm:1")

    snapshot = self._build()

    self.assertEqual(tuple(snapshot[0]), SNAPSHOT_ROW_FIELDS)
    for forbidden in ("description", "source_links", "city", "country"):
      self.assertNotIn(forbidden, snapshot[0])

  def test_hard_filtered_row_excluded_from_snapshot(self):
    self.add_attraction("osm:1", opening_hours="Sa-Su 10:00-18:00")  # closed Mon
    self.add_attraction("osm:2", opening_hours="Mo-Fr 09:00-17:00")

    snapshot = self._build()

    self.assertEqual([row["id"] for row in snapshot], ["osm:2"])

  def test_empty_city_yields_empty_snapshot(self):
    self.add_attraction("osm:1", city="Niš")

    self.assertEqual(self._build(), [])


if __name__ == "__main__":
  unittest.main()
