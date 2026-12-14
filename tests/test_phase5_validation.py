from datetime import datetime, timezone
import unittest

from src.phase5_validation import check_actual_time, select_alpha
from src.phase5_final import expected_keys, require_keys


class Phase5ValidationTests(unittest.TestCase):
    def test_actual_at_cutoff_is_eligible_but_one_second_late_is_not(self):
        target = datetime(2025, 11, 28, 16, tzinfo=timezone.utc)
        cutoff = datetime(2025, 11, 30, 17, tzinfo=timezone.utc)
        check_actual_time(target, cutoff, cutoff)
        with self.assertRaises(ValueError):
            check_actual_time(target, cutoff.replace(second=1), cutoff)

    def test_choose_alpha_by_total_error_with_stronger_penalty_on_tie(self):
        self.assertEqual(select_alpha({0.1: 100, 1: 80, 10: 80, 100: 120}), 10)

    def test_holdout_rejects_replacing_an_eligible_hour_with_excluded_fall_hour(self):
        _, test_keys, _ = expected_keys()
        excluded = ("final_model", "ISO-NE", datetime(2026, 11, 1, 5, tzinfo=timezone.utc))
        adjacent = ("final_model", "ISO-NE", datetime(2026, 11, 1, 6, tzinfo=timezone.utc))
        changed = (test_keys - {adjacent}) | {excluded}
        self.assertEqual(len(changed), 8735)
        with self.assertRaisesRegex(ValueError, "1 missing, 1 unexpected"):
            require_keys(changed, test_keys, "Holdout")
