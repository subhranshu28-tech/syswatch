import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from syswatch.alerts import AlertWriter, alert_fingerprint
from syswatch.checks import CheckResult


def failure(details=None):
    return CheckResult(
        "disk_root", "disk", "fail", "disk usage 91.0% exceeds 85.0%",
        details if details is not None else {"used_percent": 91.0},
    )


class AlertWriterTests(unittest.TestCase):
    def test_deduplicates_consecutive_identical_alerts(self):
        now = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data" / "alerts.jsonl"
            writer = AlertWriter(str(path))

            first = writer.emit([failure()], now=now)
            second = writer.emit([failure()], now=now)
            self.assertEqual(len(first), 1)
            self.assertEqual(second, [])

            # Volatile detail changes should not defeat deduplication.
            changed_details = writer.emit([failure({"used_percent": 92.0})], now=now)
            self.assertEqual(changed_details, [])

            changed_message = CheckResult(
                "disk_root", "disk", "fail", "disk usage 99.0% exceeds 85.0%",
                {"used_percent": 99.0},
            )
            changed = writer.emit([changed_message], now=now)
            self.assertEqual(len(changed), 1)

            lines = path.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 2)
            records = [json.loads(line) for line in lines]
            self.assertEqual(records[0]["check"], "disk_root")
            self.assertEqual(records[0]["timestamp"], "2026-01-02T03:04:05Z")
            self.assertNotEqual(records[0]["fingerprint"], records[1]["fingerprint"])

    def test_state_is_reloaded_from_existing_file(self):
        now = datetime(2026, 1, 2, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "alerts.jsonl"
            AlertWriter(str(path)).emit([failure()], now=now)
            self.assertEqual(AlertWriter(str(path)).emit([failure()], now=now), [])

    def test_ok_and_skipped_results_do_not_alert(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "alerts.jsonl"
            results = [
                CheckResult("a", "http", "ok", "fine"),
                CheckResult("b", "process", "skipped", "not Linux"),
            ]
            self.assertEqual(AlertWriter(str(path)).emit(results), [])
            self.assertFalse(path.exists())

    def test_recovery_allows_the_same_alert_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "alerts.jsonl"
            writer = AlertWriter(str(path))
            self.assertEqual(len(writer.emit([failure()])), 1)
            self.assertEqual(writer.emit([failure()]), [])
            writer.emit([CheckResult("disk_root", "disk", "ok", "recovered")])
            self.assertEqual(len(writer.emit([failure()])), 1)
            self.assertEqual(len(path.read_text(encoding="utf-8").splitlines()), 2)

    def test_fingerprint_tracks_stable_identity_not_volatile_details(self):
        a = alert_fingerprint({
            "check": "x", "kind": "disk", "status": "fail",
            "message": "full", "details": {"free": 1},
        })
        b = alert_fingerprint({
            "check": "x", "kind": "disk", "status": "fail",
            "message": "full", "details": {"free": 2},
        })
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
