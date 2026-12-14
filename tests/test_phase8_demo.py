from datetime import timedelta
from decimal import Decimal
import unittest

from src.phase5_validation import previous_noon
from src.phase8_demo import DAY, HOURS, WEATHER, forecasts_for_run


class Phase8DemoTests(unittest.TestCase):
    def test_forecast_projection_cannot_admit_late_weather_even_if_reference_matches(self):
        origin = previous_noon(DAY)
        rows = [{
            "operating_date": DAY, "region": "ISO-NE", "target_time_utc": target, "forecast_origin": origin,
            "official_forecast_mw": Decimal("11610"), "official_raw_sha256": "a" * 64,
            "official_available_by": origin, "official_availability_basis": "schedule_bound",
            "weather_available_by": origin, "weather_status": "selected", "forecast_status": "selected",
            "gfs_grib_sha256": "b" * 64, **dict.fromkeys(WEATHER, Decimal("2.5")),
        } for target in HOURS]
        snapshot = forecasts_for_run(rows, rows)
        self.assertEqual(len(snapshot), 24)
        self.assertEqual(snapshot[0][-1], Decimal("11610"))
        rows[0]["weather_available_by"] = origin + timedelta(seconds=1)
        with self.assertRaisesRegex(ValueError, "unavailable"):
            forecasts_for_run(rows, rows)
