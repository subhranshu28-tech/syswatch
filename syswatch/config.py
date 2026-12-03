"""Configuration loading and validation for syswatch."""

from __future__ import annotations

import json
import os
import re
from copy import deepcopy
from pathlib import Path
from typing import Any

DEFAULT_CONFIG: dict[str, Any] = {
    "interval": 60,
    "alert_path": "data/alerts.jsonl",
    "checks": [
        {"name": "disk_current", "kind": "disk", "path": ".", "max_percent": 85},
    ],
}

_ENV_CONFIG = "SYSWATCH_CONFIG"


class ConfigError(ValueError):
    """Raised when a configuration file is malformed or invalid."""


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_config(config: Any) -> None:
    """Validate ``config`` in place; raise :class:`ConfigError` on problems."""

    if not isinstance(config, dict):
        raise ConfigError("configuration root must be a JSON object")

    interval = config.get("interval", DEFAULT_CONFIG["interval"])
    if not _is_number(interval) or interval < 0:
        raise ConfigError("interval must be a non-negative number of seconds")

    alert_path = config.get("alert_path", DEFAULT_CONFIG["alert_path"])
    if not isinstance(alert_path, str) or not alert_path.strip():
        raise ConfigError("alert_path must be a non-empty string")

    checks = config.get("checks")
    if not isinstance(checks, list) or not checks:
        raise ConfigError("checks must be a non-empty array")

    seen: set[str] = set()
    for index, check in enumerate(checks):
        prefix = f"checks[{index}]"
        if not isinstance(check, dict):
            raise ConfigError(f"{prefix} must be an object")
        name = check.get("name")
        kind = check.get("kind")
        if not isinstance(name, str) or not name.strip():
            raise ConfigError(f"{prefix}.name must be a non-empty string")
        if name in seen:
            raise ConfigError(f"duplicate check name {name!r}")
        seen.add(name)
        if not isinstance(kind, str) or kind not in {"http", "disk", "process", "log"}:
            raise ConfigError(f"{prefix}.kind must be one of http, disk, process, log")

        if kind == "http":
            url = check.get("url")
            if not isinstance(url, str) or not url.startswith(("http://", "https://")):
                raise ConfigError(f"{prefix}.url must be an http(s) URL")
            timeout = check.get("timeout", 2.0)
            if not _is_number(timeout) or timeout <= 0:
                raise ConfigError(f"{prefix}.timeout must be a positive number")
            status = check.get("expected_status", 200)
            if not _is_int(status) or not 100 <= status <= 599:
                raise ConfigError(f"{prefix}.expected_status must be an HTTP status code")
        elif kind == "disk":
            path = check.get("path")
            if not isinstance(path, str) or not path.strip():
                raise ConfigError(f"{prefix}.path must be a non-empty string")
            limit = check.get("max_percent", 85)
            if not _is_number(limit) or not 0 <= limit <= 100:
                raise ConfigError(f"{prefix}.max_percent must be between 0 and 100")
        elif kind == "process":
            match = check.get("match")
            if not isinstance(match, str) or not match.strip():
                raise ConfigError(f"{prefix}.match must be a non-empty string")
            if not isinstance(check.get("exact", False), bool):
                raise ConfigError(f"{prefix}.exact must be a boolean")
            if "proc_root" in check and (
                not isinstance(check["proc_root"], str) or not check["proc_root"].strip()
            ):
                raise ConfigError(f"{prefix}.proc_root must be a non-empty string")
        elif kind == "log":
            path = check.get("path")
            if not isinstance(path, str) or not path.strip():
                raise ConfigError(f"{prefix}.path must be a non-empty string")
            pattern = check.get("pattern")
            if not isinstance(pattern, str) or not pattern:
                raise ConfigError(f"{prefix}.pattern must be a non-empty regex string")
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ConfigError(f"{prefix}.pattern is not a valid regex: {exc}") from exc
            window = check.get("window", 1000)
            if not _is_int(window) or window <= 0:
                raise ConfigError(f"{prefix}.window must be a positive integer")
            rate = check.get("max_rate", 0.05)
            if not _is_number(rate) or not 0 <= rate <= 1:
                raise ConfigError(f"{prefix}.max_rate must be between 0 and 1")


def resolve_paths(config: dict[str, Any], base_dir: Path) -> dict[str, Any]:
    """Resolve relative filesystem paths against ``base_dir`` (non-mutating)."""

    resolved = deepcopy(config)

    def resolve(value: Any) -> str:
        return str((base_dir / Path(value).expanduser()).resolve())

    if isinstance(resolved.get("alert_path"), str):
        resolved["alert_path"] = resolve(resolved["alert_path"])
    for check in resolved.get("checks", []):
        if not isinstance(check, dict):
            continue
        if check.get("kind") in {"disk", "log"} and isinstance(check.get("path"), str):
            check["path"] = resolve(check["path"])
        if check.get("kind") == "process" and isinstance(check.get("proc_root"), str):
            check["proc_root"] = resolve(check["proc_root"])
    return resolved


def load_config(path: str | None = None) -> dict[str, Any]:
    """Load config from ``path``, ``SYSWATCH_CONFIG``, or built-in defaults.

    Relative paths in an on-disk config are resolved against that file's
    directory. With no config file, defaults resolve against the current
    working directory.
    """

    source = path or os.environ.get(_ENV_CONFIG)
    if not source and Path("config.json").is_file():
        source = "config.json"
    if source:
        config_path = Path(source).expanduser()
        if not config_path.is_file():
            raise FileNotFoundError(f"config file not found: {config_path}")
        try:
            with config_path.open("r", encoding="utf-8") as handle:
                raw = json.load(handle)
        except json.JSONDecodeError as exc:
            raise ConfigError(f"invalid JSON in {config_path}: {exc}") from exc
        config = resolve_paths(raw, config_path.parent.resolve())
    else:
        config = resolve_paths(deepcopy(DEFAULT_CONFIG), Path.cwd())

    validate_config(config)
    return config
