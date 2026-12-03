# syswatch

`syswatch` is a lightweight host and service monitor CLI built on the Python standard library. It is a small, inspectable alternative to heavier agents when you need a few local checks, machine-readable snapshots, and simple alerting without shipping a daemon or third-party dependencies.

## Problem

Small services and developer machines often need basic health checks (is an endpoint up? is the disk filling? are logs spitting errors?) but do not justify a full monitoring stack. `syswatch` gives you a config-driven CLI that runs those checks, emits deterministic JSON snapshots, and records deduplicated alerts.

## Features

- JSON config with sane defaults and `$SYSWATCH_CONFIG` support.
- Check types: HTTP endpoint, disk usage, process presence, and log-file error rate over a trailing window.
- `check` command: one-shot JSON snapshot to stdout plus a human summary to stderr; exit `0` when healthy, `1` when any check fails.
- `watch` command: repeat checks with `--interval` and `--iterations`, writing deduplicated JSONL alerts.
- `report` command: summarize a saved JSON snapshot file (or `-` for stdin).
- Alert deduplication: consecutive failures with the same check identity/message are suppressed across watch runs; volatile details such as free bytes do not defeat dedup.
- Pure, testable modules with injected dependencies for HTTP, disk, log, and process inspection.

## Stack

- Python 3.14+ standard library only (`urllib`, `shutil`, `re`, `json`, `argparse`, `unittest`, `http.server`).
- No network calls to the internet; HTTP checks target configured endpoints (tests use a local `http.server`).
- Data files are gitignored under `data/`.

## Quickstart

From this project directory:

```sh
# 1) Run with built-in defaults (checks disk usage for the current directory).
python3 main.py check

# 2) Use the example config (edit paths/endpoints for your machine).
cp config.example.json config.json
python3 main.py check   # auto-detects ./config.json
# or: SYSWATCH_CONFIG=./config.json python3 main.py check

# 3) Watch mode: 3 iterations, 2 seconds apart.
python3 main.py watch --interval 2 --iterations 3

# 4) Save a snapshot and report on it.
python3 main.py check > data/snapshot.json
python3 main.py report data/snapshot.json
```

Example output (`check`, built-in defaults, healthy machine; path shortened):

```json
{
  "checks": [
    {
      "details": {
        "free_bytes": 179598991360,
        "max_percent": 85,
        "path": "/home/you/project",
        "total_bytes": 241338802176,
        "used_bytes": 49415249920,
        "used_percent": 20.48
      },
      "kind": "disk",
      "message": "disk usage 20.48% is within limit",
      "name": "disk_current",
      "status": "ok"
    }
  ],
  "healthy": true,
  "summary": {
    "fail": 0,
    "failed_names": [],
    "healthy": true,
    "ok": 1,
    "skipped": 0,
    "skipped_names": [],
    "timestamp": "2026-12-03T11:26:19.486910Z",
    "total": 1
  },
  "timestamp": "2026-12-03T11:26:19.486910Z"
}
```

Human summary (stderr for `check`/`watch`, stdout for `report`):

```text
Snapshot: 2026-12-03T11:26:19.486910Z
Overall:  HEALTHY
Checks:   1 total (1 ok, 0 failed, 0 skipped)
```

## File map / architecture

```text
syswatch/
  main.py                 # argparse CLI: check, watch, report
  config.example.json     # documented example config
  README.md
  .gitignore
  syswatch/
    __init__.py
    checks.py             # pure check implementations + CheckResult + run_checks
    config.py             # config loading, validation, path resolution
    alerts.py             # JSONL AlertWriter with consecutive dedup
    report.py             # snapshot build/load/summarize/format
  tests/
    test_checks.py        # HTTP (local server), disk, log, process, dispatch
    test_config.py        # validation, env loading, path resolution
    test_alerts.py        # dedup and JSONL persistence
    test_report.py        # snapshot/report formatting
  data/                   # gitignored runtime output (alerts, snapshots)
```

Design boundaries:

- `checks.py` knows how to evaluate checks; it returns `CheckResult` objects and accepts injected dependencies for testability.
- `config.py` owns config schema/validation and path normalization.
- `alerts.py` owns alert persistence and dedup state; it only writes failed check records.
- `report.py` owns snapshot shape and human formatting.
- `main.py` wires CLI args to modules and owns exit codes.

## CLI reference

```text
python3 main.py [--config PATH] check
python3 main.py [--config PATH] watch [--interval SECONDS] [--iterations N]
python3 main.py [--config PATH] report SNAPSHOT|-
```

- `--config PATH`: config file path. Defaults to `$SYSWATCH_CONFIG`, then `./config.json`; if neither exists, uses built-in defaults.
- `check`: runs checks once. Prints JSON snapshot to stdout; prints human summary to stderr. Exit `0` healthy, `1` unhealthy, `2` usage/config/runtime error.
- `watch --interval N --iterations N`: repeats checks. `--interval` defaults to config `interval`; `--iterations` defaults to `1`. Alerts go to `alert_path` as JSONL; consecutive alerts with the same check/message are deduped.
- `report SNAPSHOT|-`: loads a snapshot JSON file or stdin and prints a human summary.

## Config reference

`config.example.json` shows all check kinds:

```json
{
  "interval": 30,
  "alert_path": "data/alerts.jsonl",
  "checks": [
    {"name": "local_health", "kind": "http", "url": "http://127.0.0.1:8765/health", "timeout": 2, "expected_status": 200},
    {"name": "disk_root", "kind": "disk", "path": "/", "max_percent": 85},
    {"name": "python_process", "kind": "process", "match": "python3", "exact": false},
    {"name": "app_log_errors", "kind": "log", "path": "data/app.log", "pattern": "(?i)\\b(error|fatal|critical)\\b", "window": 200, "max_rate": 0.05}
  ]
}
```

Check fields:

- `http`: `url`, optional `timeout` (seconds, default 2), optional `expected_status` (default 200).
- `disk`: `path`, optional `max_percent` (default 85). Uses `shutil.disk_usage`.
- `process`: `match`, optional `exact` (default false), optional `proc_root` (default `/proc`). **Linux-only**: on non-Linux platforms or missing `/proc`, the check reports `skipped` with a clear reason.
- `log`: `path`, `pattern` (regex), optional `window` (last N lines, default 1000), optional `max_rate` (0..1, default 0.05).

Relative `alert_path`, disk/log `path`, and process `proc_root` values are resolved against the config file directory.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

The suite covers:

- HTTP check success/failure/expected status against a local `http.server`.
- Disk check with injected `shutil.disk_usage`-style data.
- Log error-rate counting and trailing-window behavior.
- Process check using a fake `/proc` tree, plus explicit non-Linux skip behavior.
- Config validation, path resolution, and `$SYSWATCH_CONFIG` loading.
- Alert deduplication, including state reload from existing JSONL.
- Snapshot/report formatting and file loading.

## Known limitations / next steps

1. **Process checks are Linux-only.** They read `/proc`; other platforms get an explicit `skipped` result rather than a false positive. A portable provider abstraction could add macOS/BSD adapters.
2. **No daemon/scheduler.** `watch` is a foreground loop; for production use, pair it with cron/systemd timers and the `report` command over saved snapshots.
3. **Alert delivery is file-only.** JSONL alerts are easy to ship, but adding webhook/email sinks behind a small notifier interface would make it operationally useful.
4. **No historical aggregation.** Reports summarize one snapshot; a SQLite or JSONL rollup command could compute uptime/error trends.
5. **Checks are synchronous.** That keeps the code simple; an async/parallel runner with per-check deadlines would help when many HTTP checks are configured.
