import json
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from src.collect_sample import SampleArchive, collect_monthly_day


class SampleArchiveTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name)
        self.archive = SampleArchive(self.path)

    def collect(self, fetch, validate=bytes.decode):
        return self.archive.collect("sample", "https://example.com/sample", fetch, validate)

    def test_timeout_then_retry_preserves_evidence_and_reuses_raw(self):
        fetch = Mock(side_effect=[TimeoutError("injected timeout"), b"sample"])
        self.assertIsNone(self.collect(fetch))
        self.assertEqual(self.archive.events[-1]["status"], "request_failed")
        self.assertEqual(list((self.path / "receipts").iterdir()), [])
        failed_run, counts = self.archive.finish([])
        self.assertEqual(counts, {"request_failed": 1})
        self.assertEqual(json.loads(failed_run.read_bytes())["requests"][0]["detail"], "injected timeout")
        self.assertEqual(self.collect(fetch), "sample")
        first = self.archive.events[-1]
        self.assertEqual(first["status"], "downloaded")
        self.assertEqual(self.collect(fetch), "sample")
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(self.archive.events[-1]["status"], "reused")
        self.assertEqual(self.archive.events[-1]["sha256"], first["sha256"])
        self.assertEqual(len(list((self.path / "objects").iterdir())), 1)
        self.assertEqual(len(list((self.path / "receipts").iterdir())), 1)

    def test_invalid_body_cannot_be_reused_and_corruption_is_detected(self):
        self.assertIsNone(self.collect(lambda: b"\xff"))
        self.assertEqual(self.archive.events[-1]["status"], "invalid_response")
        self.assertEqual(self.collect(lambda: b"sample"), "sample")
        blob = next((self.path / "objects").iterdir())
        blob.write_bytes(b"tampered")
        fetch = Mock(return_value=b"sample")
        self.assertIsNone(self.collect(fetch))
        self.assertEqual(self.archive.events[-1]["status"], "invalid_cache")
        fetch.assert_not_called()


    def test_monthly_collection_requires_a_preseeded_iso_receipt(self):
        with self.assertRaisesRegex(ValueError, "Missing preseeded ISO-NE receipt"):
            collect_monthly_day(date(2024, 12, 8), self.path)


if __name__ == "__main__":
    unittest.main()
