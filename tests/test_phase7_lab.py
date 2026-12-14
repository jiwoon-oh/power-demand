from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from src.phase7_lab import collection_case


class Phase7LabTests(unittest.TestCase):
    def test_retry_limit_and_failed_request_leave_no_raw_data(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            result = collection_case(path, recover=False)
            reports = [json.loads(report.read_bytes()) for report in (path / "runs").glob("*.json")]
        self.assertEqual(result["statuses"], ["request_failed", "request_failed"])
        self.assertEqual(result["fetches"], 2)
        self.assertEqual(result["objects"], 0)
        self.assertEqual(result["receipts"], 0)
        self.assertEqual(len(reports), 2)
        self.assertEqual(sum(report["request_counts"]["request_failed"] for report in reports), 2)
