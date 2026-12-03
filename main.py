#!/usr/bin/env python3
"""Command-line entry point for syswatch."""

from __future__ import annotations

import argparse
import json
import sys
import time

from syswatch.alerts import AlertWriter
from syswatch.checks import run_checks
from syswatch.config import ConfigError, load_config
from syswatch.report import build_snapshot, format_report, load_snapshot


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="syswatch", description="Lightweight host and service monitor"
    )
    parser.add_argument(
        "--config", help="config file (default: $SYSWATCH_CONFIG, config.json, or built-in defaults)"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("check", help="run every check once and print a JSON snapshot")

    watch = subparsers.add_parser("watch", help="run checks repeatedly with alerts")
    watch.add_argument("--interval", type=float, default=None,
                       help="seconds between iterations (default: config interval)")
    watch.add_argument("--iterations", type=int, default=1,
                       help="number of iterations (default: 1)")

    report = subparsers.add_parser("report", help="summarize a saved JSON snapshot")
    report.add_argument("snapshot", help="snapshot path, or - for stdin")
    return parser


def _print_snapshot(snapshot: dict) -> None:
    print(json.dumps(snapshot, indent=2, sort_keys=True, default=str))


def cmd_check(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    results = run_checks(config)
    snapshot = build_snapshot(results)
    _print_snapshot(snapshot)
    print(format_report(snapshot), file=sys.stderr)

    alerts = AlertWriter(config["alert_path"]).emit(results)
    if alerts:
        print(f"alerts written: {len(alerts)}", file=sys.stderr)
    return 0 if snapshot["healthy"] else 1


def cmd_watch(args: argparse.Namespace) -> int:
    if args.iterations < 1:
        raise ValueError("--iterations must be at least 1")
    config = load_config(args.config)
    interval = config["interval"] if args.interval is None else args.interval
    if interval < 0:
        raise ValueError("--interval must be non-negative")

    writer = AlertWriter(config["alert_path"])
    had_failure = False
    for iteration in range(1, args.iterations + 1):
        results = run_checks(config)
        snapshot = build_snapshot(results)
        _print_snapshot(snapshot)
        summary = format_report(snapshot).replace("\n", " | ")
        print(f"[iteration {iteration}/{args.iterations}] {summary}", file=sys.stderr)
        alerts = writer.emit(results)
        if alerts:
            print(f"alerts written: {len(alerts)}", file=sys.stderr)
        had_failure = had_failure or not snapshot["healthy"]
        if iteration < args.iterations and interval:
            time.sleep(interval)
    return 1 if had_failure else 0


def cmd_report(args: argparse.Namespace) -> int:
    print(format_report(load_snapshot(args.snapshot)))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "check":
            return cmd_check(args)
        if args.command == "watch":
            return cmd_watch(args)
        if args.command == "report":
            return cmd_report(args)
        raise ValueError(f"unknown command {args.command!r}")
    except (ConfigError, FileNotFoundError, OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"syswatch: error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
