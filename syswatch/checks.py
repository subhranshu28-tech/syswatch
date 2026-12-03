"""Individual health checks.

Every check returns a :class:`CheckResult`, which keeps the CLI, alert writer,
and report formatter independent of how a check is performed. Dependencies
(``opener``, ``disk_usage``, ``log_reader``, ``proc_root``) are injectable so
the checks can be unit tested without touching the host.
"""

from __future__ import annotations

import re
import shutil
import sys
import time
import urllib.error
import urllib.request
from collections import deque
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable


@dataclass
class CheckResult:
    """The normalized outcome of one check."""

    name: str
    kind: str
    status: str  # "ok", "fail", or "skipped"
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _duration_ms(started: float) -> float:
    return round((time.monotonic() - started) * 1000, 2)


def http_check(
    name: str,
    url: str,
    *,
    timeout: float = 2.0,
    expected_status: int = 200,
    opener: Callable[..., Any] | None = None,
) -> CheckResult:
    """Fetch ``url`` and compare the HTTP status code."""

    open_url = opener or urllib.request.urlopen
    started = time.monotonic()
    try:
        with open_url(url, timeout=timeout) as response:
            status = getattr(response, "status", None) or response.getcode()
            body = response.read(4096)
    except urllib.error.HTTPError as exc:
        details = {"url": url, "status": exc.code, "expected_status": expected_status,
                   "duration_ms": _duration_ms(started)}
        try:
            exc.close()
        except Exception:
            pass
        if exc.code == expected_status:
            return CheckResult(name, "http", "ok",
                               f"HTTP {exc.code} matched expected status", details)
        return CheckResult(name, "http", "fail",
                           f"HTTP {exc.code} did not match expected status {expected_status}",
                           details)
    except Exception as exc:  # URLError, socket.timeout, OSError, ...
        return CheckResult(
            name, "http", "fail", f"request failed: {exc}",
            {"url": url, "expected_status": expected_status,
             "duration_ms": _duration_ms(started)},
        )

    details = {"url": url, "status": status, "expected_status": expected_status,
               "bytes_read": len(body), "duration_ms": _duration_ms(started)}
    if status != expected_status:
        return CheckResult(name, "http", "fail",
                           f"HTTP {status} did not match expected status {expected_status}",
                           details)
    return CheckResult(name, "http", "ok", f"HTTP {status} from {url}", details)


def disk_check(
    name: str,
    path: str,
    *,
    max_percent: float = 85.0,
    disk_usage: Callable[[str], Any] | None = None,
) -> CheckResult:
    """Check disk usage for the filesystem containing ``path``."""

    usage_fn = disk_usage or shutil.disk_usage
    try:
        usage = usage_fn(path)
    except OSError as exc:
        return CheckResult(name, "disk", "fail", f"cannot inspect {path}: {exc}",
                           {"path": path, "max_percent": max_percent})

    total, used, free = usage.total, usage.used, usage.free
    percent = round((used / total) * 100, 2) if total else 0.0
    details = {"path": path, "total_bytes": total, "used_bytes": used,
               "free_bytes": free, "used_percent": percent,
               "max_percent": max_percent}
    if percent > max_percent:
        return CheckResult(name, "disk", "fail",
                           f"disk usage {percent}% exceeds {max_percent}%", details)
    return CheckResult(name, "disk", "ok", f"disk usage {percent}% is within limit", details)


def read_last_lines(path: str, window: int) -> list[str]:
    """Return at most ``window`` trailing lines from ``path``."""

    if window <= 0:
        raise ValueError("window must be positive")
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        return list(deque(handle, maxlen=window))


def count_recent_matches(lines: Iterable[str], pattern: str, window: int) -> int:
    """Count regex matches in the last ``window`` lines."""

    if window <= 0:
        raise ValueError("window must be positive")
    regex = re.compile(pattern)
    tail = list(deque(lines, maxlen=window))
    return sum(1 for line in tail if regex.search(line))


def log_error_rate_check(
    name: str,
    path: str,
    pattern: str,
    *,
    window: int = 1000,
    max_rate: float = 0.05,
    reader: Callable[[str, int], Iterable[str]] | None = None,
) -> CheckResult:
    """Count matching log lines in a trailing window and compare the rate."""

    read = reader or read_last_lines
    try:
        lines = list(read(path, window))
    except OSError as exc:
        return CheckResult(name, "log", "fail", f"cannot read {path}: {exc}",
                           {"path": path, "pattern": pattern})

    observed = len(lines)
    matches = count_recent_matches(lines, pattern, window)
    rate = round(matches / observed, 4) if observed else 0.0
    details = {"path": path, "pattern": pattern, "window": window,
               "lines_observed": observed, "matching_lines": matches,
               "error_rate": rate, "max_rate": max_rate}
    if rate > max_rate:
        return CheckResult(name, "log", "fail",
                           f"error rate {rate} exceeds {max_rate} in last {observed} lines",
                           details)
    return CheckResult(name, "log", "ok",
                       f"error rate {rate} is within limit in last {observed} lines", details)


def process_check(
    name: str,
    match: str,
    *,
    proc_root: str = "/proc",
    exact: bool = False,
    platform_name: str | None = None,
) -> CheckResult:
    """Look for a process via ``/proc``.

    This check is Linux-only. On other platforms (or when ``/proc`` is absent)
    it reports ``skipped`` with an explicit reason rather than pretending the
    host was healthy.
    """

    platform = platform_name or sys.platform
    if platform != "linux":
        return CheckResult(name, "process", "skipped",
                           f"process checks require Linux (platform is {platform})",
                           {"match": match, "proc_root": proc_root})

    root = Path(proc_root).expanduser()
    if not root.is_dir():
        return CheckResult(name, "process", "skipped",
                           f"/proc-style directory {root} is not available",
                           {"match": match, "proc_root": str(root)})

    try:
        entries = list(root.iterdir())
    except OSError as exc:
        return CheckResult(name, "process", "skipped",
                           f"cannot enumerate {root}: {exc}",
                           {"match": match, "proc_root": str(root)})

    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            comm = (entry / "comm").read_text(encoding="utf-8", errors="replace").strip()
            cmdline = (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode(
                "utf-8", errors="replace"
            ).strip()
        except OSError:
            # Processes exit while we walk /proc; that is normal.
            continue
        matched = comm == match if exact else (match in comm or match in cmdline)
        if matched:
            return CheckResult(
                name, "process", "ok", f"found process matching {match!r} (pid {entry.name})",
                {"match": match, "pid": entry.name, "comm": comm, "cmdline": cmdline},
            )

    return CheckResult(name, "process", "fail", f"no process matching {match!r}",
                       {"match": match, "proc_root": str(root)})


def run_checks(
    config: dict[str, Any],
    *,
    opener: Callable[..., Any] | None = None,
    disk_usage: Callable[[str], Any] | None = None,
    proc_root: str | None = None,
    log_reader: Callable[[str, int], Iterable[str]] | None = None,
    platform_name: str | None = None,
) -> list[CheckResult]:
    """Run all configured checks in order with optional injected dependencies."""

    results: list[CheckResult] = []
    for spec in config.get("checks", []):
        name, kind = spec["name"], spec["kind"]
        if kind == "http":
            results.append(http_check(
                name, spec["url"], timeout=spec.get("timeout", 2.0),
                expected_status=spec.get("expected_status", 200), opener=opener,
            ))
        elif kind == "disk":
            results.append(disk_check(
                name, spec["path"], max_percent=spec.get("max_percent", 85.0),
                disk_usage=disk_usage,
            ))
        elif kind == "process":
            results.append(process_check(
                name, spec["match"], proc_root=proc_root or spec.get("proc_root", "/proc"),
                exact=spec.get("exact", False), platform_name=platform_name,
            ))
        elif kind == "log":
            results.append(log_error_rate_check(
                name, spec["path"], spec["pattern"], window=spec.get("window", 1000),
                max_rate=spec.get("max_rate", 0.05), reader=log_reader,
            ))
        else:  # config validation should have caught this
            results.append(CheckResult(name, kind, "fail", f"unknown check kind {kind!r}"))
    return results
