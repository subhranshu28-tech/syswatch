import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from syswatch.checks import CheckResult
from syswatch.report import build_snapshot, format_report, load_snapshot, summarize_snapshot


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.results = [
            CheckResult("api", "http", "ok", "HTTP 200"),
            CheckResult("disk", "disk", "fail", "disk usage 90% exceeds 85%",
                        {"used_percent": 90}),
            CheckResult("proc", "process", "skipped", "requires Linux"),
        ]
        self.now = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)

    def test_snapshot_and_summary(self):
        snapshot = build_snapshot(self.results, timestamp=self.now)
        self.assertEqual(snapshot["timestamp"], "2026-01-02T03:04:05Z")
        self.assertFalse(snapshot["healthy"])
        summary = summarize_snapshot(snapshot)
        self.assertEqual((summary["ok"], summary["fail"], summary["skipped"]), (1, 1, 1))
        self.assertEqual(summary["failed_names"], ["disk"])
        self.assertEqual(summary["skipped_names"], ["proc"])

    def test_healthy_snapshot(self):
        snapshot = build_snapshot([self.results[0]], timestamp=self.now)
        self.assertTrue(snapshot["healthy"])
        self.assertIn("HEALTHY", format_report(snapshot))
        self.assertNotIn("UNHEALTHY", format_report(snapshot))

    def test_format_report_lists_problems(self):
        snapshot = build_snapshot(self.results, timestamp=self.now)
        text = format_report(snapshot)
        self.assertIn("Overall:  UNHEALTHY", text)
        self.assertIn("[FAIL] disk", text)
        self.assertIn("[SKIPPED] proc", text)

    def test_load_snapshot_from_file(self):
        snapshot = build_snapshot(self.results, timestamp=self.now)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "snapshot.json"
            path.write_text(json.dumps(snapshot), encoding="utf-8")
            self.assertEqual(load_snapshot(str(path)), snapshot)


if __name__ == "__main__":
    unittest.main()
