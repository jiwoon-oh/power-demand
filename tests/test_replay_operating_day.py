import unittest
from datetime import date
from unittest.mock import patch

from src.replay_operating_day import check_forecast_coverage, replay


class PilotForecastCoverageTest(unittest.TestCase):
    def test_pilot_accepts_reported_forecast_holds_and_source_gaps(self):
        rows = [
            {"forecast_status": "selected"},
            {"forecast_status": "unverified_forecast_availability"},
            {"forecast_status": "missing_forecast"},
        ]
        self.assertTrue(check_forecast_coverage(date(2024, 12, 2), rows, strict_sample=False))

    def test_pilot_rejects_unknown_status(self):
        rows = [{"forecast_status": "unexpected"}]
        self.assertFalse(check_forecast_coverage(date(2024, 12, 2), rows, strict_sample=False))

    def test_pilot_rejects_an_out_of_scope_date_before_postgres(self):
        with patch("src.replay_operating_day.psycopg2.connect") as connect:
            with self.assertRaisesRegex(ValueError, "outside the approved replay scope"):
                replay(date(2024, 12, 8), None, "test", approved_days={date(2024, 12, 2)})
            connect.assert_not_called()

    def test_pilot_rejects_the_original_lab_database(self):
        day = date(2024, 12, 2)
        with patch.dict("os.environ", PGDATABASE="grid_phase4_replay"):
            with patch("src.replay_operating_day.psycopg2.connect") as connect:
                with self.assertRaisesRegex(ValueError, "dedicated"):
                    replay(day, None, "test", approved_days={day}, fail_archive=True)
                connect.assert_not_called()
