# syswatch

**A lightweight host and service monitor CLI — HTTP, disk, process, and log checks with JSON snapshots and de-duplicated alerts.**

![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)
![Runtime dependencies](https://img.shields.io/badge/runtime%20deps-stdlib-2ea44f)
![Tests](https://img.shields.io/badge/tests-unittest-4c1)

syswatch is a small monitoring tool for the machine you are already on. It runs a configured set of checks, prints a machine-readable snapshot to stdout and a human summary to stderr, and appends failed checks to a JSONL alert log. Repeated identical failures are suppressed until the check recovers, so a persistent problem does not flood the log.

## Checks

| Kind | What it verifies | Key options |
| --- | --- | --- |
| `http` | A URL responds with the expected status within a timeout | `url`, `timeout`, `expected_status` |
| `disk` | Disk usage for a path stays under a percentage | `path`, `max_percent` |
| `process` | A process is running (Linux `/proc`) | `match`, `exact`, `proc_root` |
| `log` | Recent log lines match a regex at or below a rate | `path`, `pattern`, `window`, `max_rate` |

## Quick start

Requires **Python 3.10+**. No third-party packages.

```bash
# Run the default check once (a disk check against the current directory)
python3 main.py check

# Use the example configuration
python3 main.py --config config.example.json check

# Poll every 30 seconds for 5 iterations
python3 main.py --config config.example.json watch --iterations 5

# Summarize a saved snapshot
python3 main.py check > snapshot.json
python3 main.py report snapshot.json
```

## CLI reference

```text
python3 main.py [--config FILE] check
python3 main.py [--config FILE] watch [--interval SECONDS] [--iterations N]
python3 main.py report SNAPSHOT|- 
```

- `check` prints a JSON snapshot to stdout, a summary to stderr, writes alerts, and exits `0` when healthy or `1` when any check fails.
- `watch` repeats the checks, sleeping between iterations, and exits `1` if any iteration was unhealthy.
- `report` renders a saved snapshot (or stdin with `-`).

## Configuration

Configuration is JSON. The file is resolved from `--config`, then `$SYSWATCH_CONFIG`, then `config.json`, then built-in defaults.

```json
{
  "interval": 30,
  "alert_path": "data/alerts.jsonl",
  "checks": [
    {
      "name": "local_health",
      "kind": "http",
      "url": "http://127.0.0.1:8765/health",
      "timeout": 2,
      "expected_status": 200
    },
    {
      "name": "disk_root",
      "kind": "disk",
      "path": "/",
      "max_percent": 85
    },
    {
      "name": "python_process",
      "kind": "process",
      "match": "python3",
      "exact": false
    },
    {
      "name": "app_log_errors",
      "kind": "log",
      "path": "data/app.log",
      "pattern": "(?i)\\b(error|fatal|critical)\\b",
      "window": 200,
      "max_rate": 0.05
    }
  ]
}
```

Relative paths are resolved against the configuration file's directory. Every check needs a unique `name`; the config is validated before anything runs.

## Alerts

Failed checks are appended to `alert_path` as one JSON object per line. The writer fingerprints `{check, kind, status, message}` and skips a record when it matches the previous alert for that check. A recovery clears the fingerprint, so the same failure alerts again if it returns later.

## Project layout

```
syswatch/
├── main.py                 # CLI: check, watch, report
├── config.example.json     # Example configuration
├── syswatch/
│   ├── config.py           # Loading, validation, path resolution
│   ├── checks.py           # http / disk / process / log checks
│   ├── report.py           # Snapshot building and formatting
│   └── alerts.py           # JSONL writer with de-duplication
└── tests/                  # unittest suites
```

## Testing

```bash
python3 -m unittest discover -s tests -v
```

## Notes and limitations

- The `process` check is **Linux-only** because it reads `/proc`; it reports `skipped` elsewhere.
- There is no daemonization, scheduler, or notification channel — pair `watch` with cron/systemd and read the JSONL log, or extend `AlertWriter`.
- Exit codes summarize health (`0` healthy, `1` unhealthy, `2` configuration/runtime error); the JSON snapshot carries the details.

---

Part of [@subhranshu28-tech](https://github.com/subhranshu28-tech)'s project collection.
