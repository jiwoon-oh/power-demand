from datetime import date, datetime, timedelta, timezone
import unittest
from unittest.mock import patch

from src.phase5_validation import NY, previous_noon
from src.phase6_forecast import daily_snapshot, forecast_input


class Phase6ForecastTests(unittest.TestCase):
    def test_projection_uses_only_official_input_and_rejects_late_versions(self):
        day = date(2026, 1, 15)
        origin = previous_noon(day).isoformat()
        row = {
            "region": "ISO-NE", "operating_date": str(day), "forecast_origin": origin,
            "target_time_utc": "2026-01-15T05:00:00+00:00", "official_forecast_mw": "10000",
            "official_available_by": origin, "official_raw_sha256": "a" * 64,
            "official_availability_basis": "schedule_bound",
        }
        self.assertEqual(forecast_input(row, day), forecast_input(row | {"actual_mw": "99999"}, day))
        with self.assertRaisesRegex(ValueError, "available"):
            forecast_input(row | {"official_available_by": "2026-01-14T17:00:01+00:00"}, day)

    def test_fall_transition_keeps_both_local_one_am_hours(self):
        day = date(2026, 11, 1)
        start = datetime(2026, 11, 1, 4, tzinfo=timezone.utc)
        origin = previous_noon(day).isoformat()
        rows = [{
            "split_name": "final_model", "region": "ISO-NE", "operating_date": str(day),
            "forecast_origin": origin, "target_time_utc": (start + timedelta(hours=hour)).isoformat(),
            "official_forecast_mw": "10000", "official_available_by": origin,
            "official_raw_sha256": "a" * 64, "official_availability_basis": "schedule_bound",
        } for hour in range(25)]
        with patch("src.phase6_forecast.load_bundle", return_value=(None, None, [], rows)):
            snapshot = daily_snapshot(None, day)
        self.assertEqual(len(snapshot), 25)
        repeated = [row[0].hour for row in snapshot if row[0].astimezone(NY).hour == 1]
        self.assertEqual(repeated, [5, 6])
