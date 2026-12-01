import unittest
from datetime import date

from scripts.plan_models import PlanInput, PlanInputError, validate_plan_input


BASE_REQUEST = {
  "city": "Belgrade",
  "country": "Serbia",
  "dates": ["2026-06-01", "2026-06-02"],
  "start_lat": 44.8125,
  "start_lon": 20.4612,
  "pace": "moderate",
  "topics": ["history", "architecture"],
}


class PlanInputValidationTests(unittest.TestCase):
  def test_valid_request_returns_plan_input(self):
    request = validate_plan_input(BASE_REQUEST)

    self.assertIsInstance(request, PlanInput)
    self.assertEqual(request.dates, [date(2026, 6, 1), date(2026, 6, 2)])
    self.assertEqual(request.start_lat, 44.8125)

  def test_missing_start_point_is_structured_error(self):
    data = dict(BASE_REQUEST)
    del data["start_lat"]

    with self.assertRaises(PlanInputError) as caught:
      validate_plan_input(data)

    self.assertEqual(caught.exception.as_dict()["status"], "invalid_request")
    self.assertEqual(
      {error["field"] for error in caught.exception.errors},
      {"start_lat"},
    )

  def test_multiple_invalid_fields_are_reported(self):
    data = {
      **BASE_REQUEST,
      "pace": "fast",
      "dates": [],
      "start_lat": 100,
    }

    with self.assertRaises(PlanInputError) as caught:
      validate_plan_input(data)

    self.assertEqual(
      {error["field"] for error in caught.exception.errors},
      {"dates", "pace", "start_lat"},
    )
