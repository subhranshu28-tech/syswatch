import http.server
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

from syswatch.checks import (
    count_recent_matches,
    disk_check,
    http_check,
    log_error_rate_check,
    process_check,
    run_checks,
)


class QuietHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/ok":
            self.send_response(200)
            body = b"ok"
        elif self.path == "/teapot":
            self.send_response(418)
            body = b"teapot"
        else:
            self.send_response(404)
            body = b"missing"
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


class HttpCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def test_http_success_and_failure(self):
        ok = http_check("api", f"http://127.0.0.1:{self.port}/ok", timeout=2)
        self.assertEqual(ok.status, "ok")
        self.assertEqual(ok.details["status"], 200)
        self.assertEqual(ok.details["bytes_read"], 2)

        bad = http_check("api", f"http://127.0.0.1:{self.port}/missing", timeout=2)
        self.assertEqual(bad.status, "fail")
        self.assertEqual(bad.details["status"], 404)

    def test_http_expected_status_and_connection_error(self):
        teapot = http_check(
            "teapot", f"http://127.0.0.1:{self.port}/teapot", expected_status=418
        )
        self.assertEqual(teapot.status, "ok")

        refused = http_check("down", "http://127.0.0.1:1/nope", timeout=1)
        self.assertEqual(refused.status, "fail")
        self.assertIn("request failed", refused.message)


class DiskCheckTests(unittest.TestCase):
    def test_injected_usage_respects_threshold(self):
        usage = lambda _path: SimpleNamespace(total=1000, used=900, free=100)
        failing = disk_check("disk", "/fake", max_percent=85, disk_usage=usage)
        self.assertEqual(failing.status, "fail")
        self.assertEqual(failing.details["used_percent"], 90.0)

        healthy = disk_check("disk", "/fake", max_percent=95, disk_usage=usage)
        self.assertEqual(healthy.status, "ok")

    def test_missing_path_reports_failure(self):
        def broken(_path):
            raise OSError("no such mount")

        result = disk_check("disk", "/missing", disk_usage=broken)
        self.assertEqual(result.status, "fail")
        self.assertIn("cannot inspect", result.message)


class LogCheckTests(unittest.TestCase):
    def test_count_recent_matches_honors_window(self):
        lines = ["INFO ok", "ERROR bad", "INFO ok", "FATAL worse", "INFO ok"]
        self.assertEqual(count_recent_matches(lines, r"ERROR|FATAL", 5), 2)
        self.assertEqual(count_recent_matches(lines, r"ERROR|FATAL", 2), 1)

    def test_log_rate_check_uses_injected_reader(self):
        lines = ["INFO ok", "ERROR bad", "INFO ok", "INFO ok"]
        reader = lambda _path, _window: lines
        ok = log_error_rate_check(
            "logs", "/tmp/app.log", r"ERROR", window=4, max_rate=0.25, reader=reader
        )
        self.assertEqual(ok.status, "ok")
        self.assertEqual(ok.details["error_rate"], 0.25)

        bad = log_error_rate_check(
            "logs", "/tmp/app.log", r"ERROR", window=4, max_rate=0.1, reader=reader
        )
        self.assertEqual(bad.status, "fail")

    def test_empty_log_is_healthy(self):
        result = log_error_rate_check("logs", "/tmp/empty.log", "ERROR",
                                      reader=lambda _p, _w: [])
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.details["error_rate"], 0.0)


class ProcessCheckTests(unittest.TestCase):
    def test_fake_proc_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            pid_dir = Path(tmp) / "4242"
            pid_dir.mkdir()
            (pid_dir / "comm").write_text("worker\n", encoding="utf-8")
            (pid_dir / "cmdline").write_bytes(b"python\0-m\0worker\0")

            found = process_check("proc", "worker", proc_root=tmp, platform_name="linux")
            self.assertEqual(found.status, "ok")
            self.assertEqual(found.details["pid"], "4242")

            missing = process_check("proc", "database", proc_root=tmp, platform_name="linux")
            self.assertEqual(missing.status, "fail")

            exact = process_check("proc", "worker", proc_root=tmp, exact=True,
                                  platform_name="linux")
            self.assertEqual(exact.status, "ok")

    def test_non_linux_and_missing_proc_are_skipped(self):
        skipped = process_check("proc", "worker", platform_name="darwin")
        self.assertEqual(skipped.status, "skipped")
        self.assertIn("require Linux", skipped.message)

        missing = process_check("proc", "worker", proc_root="/definitely/not/proc",
                                platform_name="linux")
        self.assertEqual(missing.status, "skipped")


class RunChecksTests(unittest.TestCase):
    def test_dispatches_all_check_kinds_with_injected_dependencies(self):
        config = {
            "checks": [
                {"name": "http", "kind": "http", "url": "http://example.test/",
                 "expected_status": 200},
                {"name": "disk", "kind": "disk", "path": "/fake", "max_percent": 50},
                {"name": "log", "kind": "log", "path": "/fake.log", "pattern": "ERROR",
                 "window": 10, "max_rate": 0.5},
            ]
        }
        class FakeResponse:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def getcode(self):
                return 200

            def read(self, _n):
                return b"ok"

        usage = SimpleNamespace(total=10, used=4, free=6)
        results = run_checks(
            config,
            opener=lambda url, timeout: FakeResponse(),
            disk_usage=lambda _p: usage,
            log_reader=lambda _p, _w: ["INFO ok"],
        )
        self.assertEqual([r.status for r in results], ["ok", "ok", "ok"])
        self.assertEqual([r.kind for r in results], ["http", "disk", "log"])


if __name__ == "__main__":
    unittest.main()
