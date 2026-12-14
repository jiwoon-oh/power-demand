from datetime import datetime, timedelta, timezone
from decimal import Decimal
import unittest
from unittest.mock import Mock

from src.phase6_evaluation import resolve_forecast_run, select_actuals


class Phase6EvaluationTests(unittest.TestCase):
    def test_explicit_run_is_scoped_to_the_requested_operating_day(self):
        cursor = Mock()
        day = datetime(2026, 1, 15).date()
        cursor.fetchall.side_effect = [[("a",), ("b",)], [("b",)], []]
        with self.assertRaisesRegex(ValueError, "--run-id"):
            resolve_forecast_run(cursor, day)
        self.assertEqual(resolve_forecast_run(cursor, day, "b"), "b")
        self.assertEqual(cursor.execute.call_args.args[1], (day, "b"))
        with self.assertRaisesRegex(ValueError, "does not match"):
            resolve_forecast_run(cursor, day, "other")

    def test_correction_is_visible_only_at_its_availability_boundary(self):
        target = datetime(2026, 1, 15, 5, tzinfo=timezone.utc)
        earliest = target + timedelta(hours=49)
        original = (target, "a" * 64, earliest, "assumed_48h", Decimal("100"), False)
        correction = (target, "b" * 64, earliest + timedelta(days=1), "synthetic", Decimal("101"), True)
        self.assertEqual(select_actuals([correction, original], earliest), [original])
        self.assertEqual(select_actuals([correction, original], correction[2]), [correction])
        self.assertEqual(select_actuals([original], earliest - timedelta(seconds=1)), [])
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            select_actuals([original, (target, "c" * 64, earliest, "published", Decimal("99"), False)], earliest)
