"""Snapshot construction, loading, and human-readable reporting."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


def build_snapshot(
    results: Iterable[Any], *, timestamp: datetime | None = None
) -> dict[str, Any]:
    """Build the JSON snapshot emitted by ``check`` and ``watch``."""

    stamp = (timestamp or datetime.now(timezone.utc)).isoformat().replace("+00:00", "Z")
    checks = [r.to_dict() if hasattr(r, "to_dict") else dict(r) for r in results]
    snapshot: dict[str, Any] = {"timestamp": stamp, "checks": checks}
    snapshot["summary"] = summarize_snapshot(snapshot)
    snapshot["healthy"] = snapshot["summary"]["fail"] == 0
    # Keep the machine-readable top level grouped consistently.
    return {
        "timestamp": snapshot["timestamp"],
        "healthy": snapshot["healthy"],
        "summary": snapshot["summary"],
        "checks": checks,
    }


def summarize_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Derive counts and failed/skipped names from a snapshot."""

    checks = snapshot.get("checks", [])
    if not isinstance(checks, list):
        raise ValueError("snapshot checks must be an array")
    counts = {"ok": 0, "fail": 0, "skipped": 0}
    failed: list[str] = []
    skipped: list[str] = []
    for check in checks:
        status = check.get("status")
        if status not in counts:
            raise ValueError(f"unknown check status {status!r}")
        counts[status] += 1
        if status == "fail":
            failed.append(check.get("name", "<unnamed>"))
        elif status == "skipped":
            skipped.append(check.get("name", "<unnamed>"))
    return {
        "timestamp": snapshot.get("timestamp"),
        "total": len(checks),
        "healthy": counts["fail"] == 0,
        **counts,
        "failed_names": failed,
        "skipped_names": skipped,
    }


def format_report(snapshot: dict[str, Any]) -> str:
    """Format a snapshot as a compact human summary."""

    summary = summarize_snapshot(snapshot)
    lines = [
        f"Snapshot: {summary['timestamp'] or '<no timestamp>'}",
        f"Overall:  {'HEALTHY' if summary['healthy'] else 'UNHEALTHY'}",
        f"Checks:   {summary['total']} total "
        f"({summary['ok']} ok, {summary['fail']} failed, {summary['skipped']} skipped)",
    ]
    for check in snapshot.get("checks", []):
        if check.get("status") != "ok":
            lines.append(f"  [{check['status'].upper()}] {check.get('name')}: {check.get('message')}")
    return "\n".join(lines)


def load_snapshot(source: str) -> dict[str, Any]:
    """Read a snapshot from ``source`` (a path or ``-`` for stdin)."""

    if source == "-":
        snapshot = json.load(sys.stdin)
    else:
        with Path(source).expanduser().open("r", encoding="utf-8") as handle:
            snapshot = json.load(handle)
    if not isinstance(snapshot, dict):
        raise ValueError("snapshot must be a JSON object")
    return snapshot
