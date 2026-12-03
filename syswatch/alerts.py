"""Append-only JSONL alerts with consecutive-duplicate suppression."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


def alert_fingerprint(record: dict[str, Any]) -> str:
    """Stable short hash of the meaningful parts of an alert."""

    # Details often contain volatile values (free bytes, latency). Keep the
    # fingerprint on the stable alert identity so a persistent condition does
    # not generate a new line every polling interval.
    key = {
        "check": record.get("check"),
        "kind": record.get("kind"),
        "status": record.get("status"),
        "message": record.get("message"),
    }
    encoded = json.dumps(key, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:16]


class AlertWriter:
    """Write failed checks as JSONL, skipping repeats of the last alert.

    The last fingerprint per check is read from the existing file at startup,
    so deduplication also holds across separate watch-mode runs.
    """

    def __init__(self, path: str, *, deduplicate: bool = True) -> None:
        self.path = Path(path).expanduser()
        self.deduplicate = deduplicate
        self.last_by_check: dict[str, str] = self._load_last()

    def _load_last(self) -> dict[str, str]:
        if not self.path.is_file():
            return {}
        last: dict[str, str] = {}
        with self.path.open("r", encoding="utf-8") as handle:
            for line in handle:
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                check = record.get("check")
                fingerprint = record.get("fingerprint") or alert_fingerprint(record)
                if isinstance(check, str):
                    last[check] = fingerprint
        return last

    def emit(self, results: Iterable[Any], *, now: datetime | None = None) -> list[dict[str, Any]]:
        """Append alerts for failed results and return only the records written."""

        timestamp = (now or datetime.now(timezone.utc)).isoformat().replace("+00:00", "Z")
        written: list[dict[str, Any]] = []

        for result in results:
            if getattr(result, "status", None) != "fail":
                # A recovery breaks the consecutive-run chain, so the next
                # occurrence of the same failure should alert again.
                self.last_by_check.pop(getattr(result, "name", ""), None)
                continue
            base = {
                "check": result.name,
                "kind": result.kind,
                "status": result.status,
                "message": result.message,
                "details": result.details,
            }
            fingerprint = alert_fingerprint(base)
            if self.deduplicate and self.last_by_check.get(result.name) == fingerprint:
                continue
            record = {"timestamp": timestamp, **base, "fingerprint": fingerprint}
            written.append(record)
            self.last_by_check[result.name] = fingerprint

        if written:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                for record in written:
                    handle.write(json.dumps(record, sort_keys=True, default=str) + "\n")
        return written
