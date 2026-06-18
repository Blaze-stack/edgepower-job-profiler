"""Command-line interface."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from .config import default_db_path
from .events import build_profile_event
from .outputs import append_jsonl, format_events, result_summary, results_json
from .policy import Policy, load_policy
from .profilers import profile_tasks
from .specs import SpecError, load_spec_file
from .store import ProfileStore


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="edgepower-job-profiler",
        description="Profile allowlisted EdgePower task definitions before worker admission.",
    )
    parser.add_argument("--version", action="version", version="edgepower-job-profiler 0.1.0")
    subparsers = parser.add_subparsers(dest="command", required=True)

    profile = subparsers.add_parser("profile", help="Profile specs, store history, and optionally emit Chainlog JSONL")
    _add_spec_args(profile)
    profile.add_argument("--db", default=str(default_db_path()), help="SQLite history database path")
    profile.add_argument("--chainlog", help="Append public-safe edgepower.profile events to this JSONL path")
    profile.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    profile.add_argument("--no-store", action="store_true", help="Do not write profile history to SQLite")
    profile.set_defaults(func=_cmd_profile)

    validate = subparsers.add_parser("validate", help="Validate specs against policy without storing history")
    _add_spec_args(validate)
    validate.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    validate.set_defaults(func=_cmd_validate)

    export = subparsers.add_parser("export", help="Export stored edgepower.profile events")
    export.add_argument("--db", default=str(default_db_path()), help="SQLite history database path")
    export.add_argument("--format", choices=("jsonl", "json"), default="jsonl", help="Export format")
    export.add_argument("--limit", type=int, help="Maximum number of events to export")
    export.add_argument("--output", help="Write export to a file instead of stdout")
    export.set_defaults(func=_cmd_export)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (SpecError, ValueError, OSError) as exc:
        print(f"edgepower-job-profiler: {exc}", file=sys.stderr)
        return 1


def _add_spec_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("specs", nargs="+", help="JSON or TOML EdgePower task/job spec files")
    parser.add_argument("--policy", help="JSON or TOML policy file")


def _cmd_profile(args: argparse.Namespace) -> int:
    policy = load_policy(args.policy)
    results, events = _profile_specs(args.specs, policy)

    if not args.no_store:
        store = ProfileStore(args.db)
        for result, event in zip(results, events):
            store.add_profile(result, event)

    if args.chainlog:
        append_jsonl(args.chainlog, events)

    _print_results(results, events, args.json)
    return 0 if all(result.accepted for result in results) else 2


def _cmd_validate(args: argparse.Namespace) -> int:
    policy = load_policy(args.policy)
    results, events = _profile_specs(args.specs, policy)
    _print_results(results, events, args.json)
    return 0 if all(result.accepted for result in results) else 2


def _cmd_export(args: argparse.Namespace) -> int:
    if args.limit is not None and args.limit <= 0:
        raise ValueError("--limit must be positive")
    store = ProfileStore(args.db)
    events = store.iter_events(args.limit)
    text = format_events(events, args.format)
    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(text + ("\n" if text else ""), encoding="utf-8")
    else:
        print(text)
    return 0


def _profile_specs(spec_paths: list[str], policy: Policy) -> tuple[list[Any], list[dict[str, Any]]]:
    all_results = []
    all_events = []
    for spec_path in spec_paths:
        tasks = load_spec_file(spec_path)
        if len(tasks) > policy.max_tasks_per_spec:
            raise ValueError("spec contains more tasks than policy allows")
        results = profile_tasks(tasks, policy)
        events = [build_profile_event(result) for result in results]
        all_results.extend(results)
        all_events.extend(events)
    return all_results, all_events


def _print_results(results: list[Any], events: list[dict[str, Any]], as_json: bool) -> None:
    if as_json:
        print(results_json(results, events))
    else:
        print(result_summary(results))
