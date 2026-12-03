import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from syswatch.config import ConfigError, load_config, resolve_paths, validate_config


def valid_config():
    return {
        "interval": 5,
        "alert_path": "data/alerts.jsonl",
        "checks": [
            {"name": "disk", "kind": "disk", "path": ".", "max_percent": 90},
            {"name": "logs", "kind": "log", "path": "app.log", "pattern": "ERROR",
             "window": 100, "max_rate": 0.1},
        ],
    }


class ValidateConfigTests(unittest.TestCase):
    def test_accepts_valid_config(self):
        validate_config(valid_config())

    def test_rejects_unknown_kind_and_duplicate_names(self):
        config = valid_config()
        config["checks"][0]["kind"] = "cpu"
        with self.assertRaisesRegex(ConfigError, "kind"):
            validate_config(config)

        config = valid_config()
        config["checks"][1]["name"] = "disk"
        with self.assertRaisesRegex(ConfigError, "duplicate"):
            validate_config(config)

    def test_rejects_bad_numeric_values(self):
        config = valid_config()
        config["checks"][0]["max_percent"] = 101
        with self.assertRaisesRegex(ConfigError, "max_percent"):
            validate_config(config)

        config = valid_config()
        config["checks"][1]["window"] = 0
        with self.assertRaisesRegex(ConfigError, "window"):
            validate_config(config)

        config = valid_config()
        config["interval"] = -1
        with self.assertRaisesRegex(ConfigError, "interval"):
            validate_config(config)

    def test_rejects_invalid_regex_and_http_url(self):
        config = valid_config()
        config["checks"][1]["pattern"] = "["
        with self.assertRaisesRegex(ConfigError, "regex"):
            validate_config(config)

        config = valid_config()
        config["checks"][0] = {"name": "web", "kind": "http", "url": "ftp://example.test"}
        with self.assertRaisesRegex(ConfigError, "url"):
            validate_config(config)

    def test_empty_checks_is_invalid(self):
        with self.assertRaisesRegex(ConfigError, "non-empty"):
            validate_config({"checks": []})


class LoadConfigTests(unittest.TestCase):
    def test_resolves_relative_paths_without_mutating_input(self):
        config = {"alert_path": "data/a.jsonl", "checks": [
            {"name": "d", "kind": "disk", "path": "subdir", "max_percent": 80},
        ]}
        resolved = resolve_paths(config, Path("/srv/syswatch"))
        self.assertEqual(resolved["alert_path"], "/srv/syswatch/data/a.jsonl")
        self.assertEqual(resolved["checks"][0]["path"], "/srv/syswatch/subdir")
        self.assertEqual(config["checks"][0]["path"], "subdir")

    def test_loads_file_from_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "custom.json"
            path.write_text(json.dumps(valid_config()), encoding="utf-8")
            with patch.dict(os.environ, {"SYSWATCH_CONFIG": str(path)}):
                loaded = load_config()
            self.assertEqual(loaded["alert_path"], str(Path(tmp) / "data" / "alerts.jsonl"))
            self.assertEqual(loaded["checks"][1]["path"], str(Path(tmp) / "app.log"))

    def test_falls_back_to_config_json_in_cwd(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps(valid_config()), encoding="utf-8")
            previous = os.getcwd()
            os.chdir(tmp)
            try:
                with patch.dict(os.environ, {}, clear=True):
                    loaded = load_config()
            finally:
                os.chdir(previous)
            self.assertEqual(loaded["alert_path"], str(Path(tmp) / "data" / "alerts.jsonl"))

    def test_missing_file_and_invalid_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing.json"
            with self.assertRaises(FileNotFoundError):
                load_config(str(missing))

            bad = Path(tmp) / "bad.json"
            bad.write_text("{not json", encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(str(bad))


if __name__ == "__main__":
    unittest.main()
