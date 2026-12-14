import json
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src import monthly_backfill
from src.monthly_backfill import month_days, pending_days
from src.replay_operating_day import check_forecast_coverage, utc_bounds


class MonthlyBackfillTest(unittest.TestCase):
    def test_only_approved_operating_months_are_accepted(self):
        self.assertEqual(len(month_days(date(2025, 2, 1))), 28)
        self.assertEqual(month_days(date(2026, 11, 1))[-1], date(2026, 11, 30))
        for day in (date(2024, 11, 1), date(2025, 2, 2), date(2026, 12, 1)):
            with self.assertRaises(ValueError):
                month_days(day)

    def test_pending_dates_exclude_successes_but_keep_failed_dates(self):
        days = month_days(date(2024, 12, 1))
        self.assertEqual(pending_days(days, set(days) - {days[3]}), (days[3],))

    def test_local_calendar_covers_spring_and_both_fall_transitions(self):
        for day, expected in ((date(2025, 3, 9), 23), (date(2025, 11, 2), 25), (date(2026, 11, 1), 25)):
            start, end = utc_bounds(day)
            self.assertEqual((end - start).total_seconds() / 3600, expected)

    def test_monthly_quality_requires_only_the_audited_missing_hour(self):
        day = date(2026, 11, 1)
        missing = datetime(2026, 11, 1, 5, tzinfo=timezone.utc)
        rows = [{"forecast_status": "missing_forecast", "target_time_utc": missing.isoformat()}]
        self.assertTrue(check_forecast_coverage(day, rows, strict_sample=False, expected_missing={missing}))
        self.assertFalse(check_forecast_coverage(day, rows, strict_sample=False, expected_missing=set()))

    def test_monthly_resume_keeps_successful_date_and_its_metrics(self):
        month = date(2025, 2, 1)
        days = month_days(month)
        successes = set(monthly_backfill.APPROVED_DATES) - {days[0], days[1]}
        with TemporaryDirectory() as temporary:
            archive = Path(temporary)
            manifest = archive / "manifest.json"
            manifest.write_text(json.dumps({str(day): {"raw_sha256": "a" * 64, "missing_forecast_utc": []}
                                            for day in monthly_backfill.APPROVED_DATES}), encoding="utf-8")
            with (patch.dict("os.environ", PGDATABASE=monthly_backfill.DATABASE),
                  patch.object(monthly_backfill, "MANIFEST", manifest),
                  patch.object(monthly_backfill, "completed_days", return_value=successes),
                  patch.object(monthly_backfill, "refresh_dbt_views") as build,
                  patch.object(monthly_backfill, "replay", side_effect=[(24, {"downloaded_body_bytes": 5}),
                               ValueError("temporary weather error")]) as first):
                with self.assertRaisesRegex(ValueError, "temporary weather error"):
                    monthly_backfill.run_month(month, archive, "first")
                self.assertEqual([call.args[0] for call in first.call_args_list], list(days[:2]))
                successes.add(days[0])
                build.assert_called_once()
                with patch.object(monthly_backfill, "replay", return_value=(24, {"downloaded_body_bytes": 8})) as retry:
                    monthly_backfill.run_month(month, archive, "retry")
                self.assertEqual([call.args[0] for call in retry.call_args_list], [days[1]])
            output = json.loads((archive / "monthly/2025-02.json").read_bytes())["days"]
            self.assertEqual(output[str(days[0])]["downloaded_body_bytes"], 5)
            self.assertEqual(output[str(days[1])]["downloaded_body_bytes"], 8)
