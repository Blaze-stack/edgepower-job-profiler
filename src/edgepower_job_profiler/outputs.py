"""Output helpers for summaries, JSON, and Chainlog JSONL."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable

from .models import ProfileResult


def result_summary(results: list[ProfileResult]) -> str:
    accepted = sum(1 for result in results if result.accepted)
    blocked = len(results) - accepted
    lines = [f"edgepower-job-profiler: {accepted} accepted, {blocked} blocked"]
    for result in results:
        mark = "PASS" if result.accepted else "BLOCK"
        lines.append(
            f"{mark} {result.task_name} ({result.task_type}) "
            f"cpu={result.estimate.cpu_ms}ms wall={result.estimate.wall_ms}ms "
            f"in={result.estimate.input_bytes}B out={result.estimate.output_bytes}B"
        )
        for violation in result.violations:
            lines.append(f"  violation: {violation}")
        for warning in result.warnings:
            lines.append(f"  warning: {warning}")
    return "\n".join(lines)


def results_json(results: list[ProfileResult], events: list[dict[str, Any]]) -> str:
    payload = {
        "results": [result.to_public_dict() for result in results],
        "events": events,
    }
    return json.dumps(payload, indent=2, sort_keys=True)


def append_jsonl(path: str | Path, events: Iterable[dict[str, Any]]) -> None:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("a", encoding="utf-8") as handle:
        for event in events:
            handle.write(json.dumps(event, sort_keys=True, separators=(",", ":")))
            handle.write("\n")


def format_events(events: list[dict[str, Any]], output_format: str) -> str:
    if output_format == "json":
        return json.dumps(events, indent=2, sort_keys=True)
    return "\n".join(json.dumps(event, sort_keys=True, separators=(",", ":")) for event in events)

