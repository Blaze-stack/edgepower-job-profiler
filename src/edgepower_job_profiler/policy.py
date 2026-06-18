"""Policy loading, validation, and limit recommendations."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .models import Estimate, RESOURCE_FIELDS, ResourceRequest, TaskSpec

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - pyproject requires 3.11+
    tomllib = None  # type: ignore[assignment]


PROHIBITED_KEYS = frozenset(
    {
        "args",
        "code",
        "command",
        "dockerfile",
        "entrypoint",
        "executable",
        "image",
        "remote_code",
        "script",
        "shell",
    }
)


@dataclass(frozen=True)
class Policy:
    name: str = "default"
    version: str = "2026-06-18"
    allowed_task_types: frozenset[str] = field(
        default_factory=lambda: frozenset(
            {"hash_file", "csv_profile", "json_transform_estimate", "http_probe"}
        )
    )
    max_cpu_ms: int = 600_000
    max_wall_ms: int = 900_000
    max_memory_mb: int = 512
    max_input_bytes: int = 100_000_000
    max_output_bytes: int = 50_000_000
    max_tasks_per_spec: int = 50
    max_csv_rows: int = 100_000
    max_json_nodes: int = 250_000
    max_http_timeout_ms: int = 5_000
    allow_external_inputs: bool = False
    allow_live_http: bool = False

    @classmethod
    def from_mapping(cls, raw: dict[str, Any]) -> "Policy":
        defaults = cls()
        if "limits" in raw and isinstance(raw["limits"], dict):
            merged = {**raw["limits"], **{key: value for key, value in raw.items() if key != "limits"}}
        else:
            merged = dict(raw)

        allowed = merged.get("allowed_task_types", defaults.allowed_task_types)
        if isinstance(allowed, str):
            allowed_set = frozenset(item.strip() for item in allowed.split(",") if item.strip())
        elif isinstance(allowed, (list, tuple, set, frozenset)):
            allowed_set = frozenset(str(item).strip() for item in allowed if str(item).strip())
        else:
            raise ValueError("allowed_task_types must be a list or comma-separated string")

        values: dict[str, Any] = {
            "name": str(merged.get("name", defaults.name)),
            "version": str(merged.get("version", defaults.version)),
            "allowed_task_types": allowed_set,
        }
        for field_name in (
            "max_cpu_ms",
            "max_wall_ms",
            "max_memory_mb",
            "max_input_bytes",
            "max_output_bytes",
            "max_tasks_per_spec",
            "max_csv_rows",
            "max_json_nodes",
            "max_http_timeout_ms",
        ):
            values[field_name] = _positive_int(merged.get(field_name, getattr(defaults, field_name)), field_name)

        values["allow_external_inputs"] = bool(
            merged.get("allow_external_inputs", defaults.allow_external_inputs)
        )
        values["allow_live_http"] = bool(merged.get("allow_live_http", defaults.allow_live_http))
        return cls(**values)

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "allowed_task_types": sorted(self.allowed_task_types),
            "max_cpu_ms": self.max_cpu_ms,
            "max_wall_ms": self.max_wall_ms,
            "max_memory_mb": self.max_memory_mb,
            "max_input_bytes": self.max_input_bytes,
            "max_output_bytes": self.max_output_bytes,
            "max_tasks_per_spec": self.max_tasks_per_spec,
            "max_csv_rows": self.max_csv_rows,
            "max_json_nodes": self.max_json_nodes,
            "max_http_timeout_ms": self.max_http_timeout_ms,
            "allow_external_inputs": self.allow_external_inputs,
            "allow_live_http": self.allow_live_http,
        }


def load_policy(path: str | Path | None = None) -> Policy:
    if path is None:
        return Policy()

    policy_path = Path(path)
    try:
        if policy_path.suffix.lower() == ".json":
            with policy_path.open("r", encoding="utf-8") as handle:
                raw = json.load(handle)
        elif policy_path.suffix.lower() == ".toml":
            if tomllib is None:
                raise ValueError("TOML policies require Python 3.11+")
            with policy_path.open("rb") as handle:
                raw = tomllib.load(handle)
        else:
            raise ValueError("policy file must be JSON or TOML")
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON policy: {exc.msg}") from exc

    if not isinstance(raw, dict):
        raise ValueError("policy root must be an object")
    return Policy.from_mapping(raw)


def validate_static_task(task: TaskSpec, policy: Policy) -> list[str]:
    violations: list[str] = []
    if task.task_type not in policy.allowed_task_types:
        violations.append(f"task type '{task.task_type}' is not allowlisted")

    prohibited = sorted(task.raw_keys.intersection(PROHIBITED_KEYS))
    prohibited.extend(_find_prohibited_param_keys(task.params))
    for key in sorted(set(prohibited)):
        violations.append(f"prohibited executable field '{key}' is not supported")
    return violations


def recommend_limits(estimate: Estimate, policy: Policy) -> dict[str, int]:
    return {
        "cpu_ms": min(policy.max_cpu_ms, max(100, math.ceil(estimate.cpu_ms * 1.25 + 25))),
        "wall_ms": min(policy.max_wall_ms, max(100, math.ceil(estimate.wall_ms * 1.25 + 50))),
        "memory_mb": min(policy.max_memory_mb, _round_up(max(16, math.ceil(estimate.memory_mb * 1.2)), 16)),
        "input_bytes": min(policy.max_input_bytes, max(estimate.input_bytes, math.ceil(estimate.input_bytes * 1.1))),
        "output_bytes": min(
            policy.max_output_bytes,
            max(estimate.output_bytes + 512, math.ceil(estimate.output_bytes * 1.1)),
        ),
    }


def validate_estimate_and_requests(
    task: TaskSpec,
    estimate: Estimate,
    policy: Policy,
    recommendations: dict[str, int],
) -> tuple[list[str], list[str]]:
    violations: list[str] = []
    warnings: list[str] = []

    maxima = {
        "cpu_ms": policy.max_cpu_ms,
        "wall_ms": policy.max_wall_ms,
        "memory_mb": policy.max_memory_mb,
        "input_bytes": policy.max_input_bytes,
        "output_bytes": policy.max_output_bytes,
    }
    estimate_values = {
        "cpu_ms": estimate.cpu_ms,
        "wall_ms": estimate.wall_ms,
        "memory_mb": estimate.memory_mb,
        "input_bytes": estimate.input_bytes,
        "output_bytes": estimate.output_bytes,
    }

    for field_name, maximum in maxima.items():
        estimated = estimate_values[field_name]
        if estimated > maximum:
            violations.append(f"estimated {field_name} {estimated} exceeds policy maximum {maximum}")

    for field_name in RESOURCE_FIELDS:
        requested = getattr(task.resources, field_name)
        if requested is None:
            continue
        if requested <= 0:
            violations.append(f"requested {field_name} must be positive")
            continue
        maximum = maxima[field_name]
        estimated = estimate_values[field_name]
        if requested > maximum:
            violations.append(f"requested {field_name} {requested} exceeds policy maximum {maximum}")
        if requested < estimated:
            violations.append(f"requested {field_name} {requested} is below estimated {estimated}")
        recommended = recommendations.get(field_name)
        if recommended is not None and requested > recommended * 2 and requested <= maximum:
            warnings.append(f"requested {field_name} is more than 2x the recommended limit")

    return violations, warnings


def _positive_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be a positive integer")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be a positive integer") from exc
    if parsed <= 0:
        raise ValueError(f"{field_name} must be a positive integer")
    return parsed


def _round_up(value: int, multiple: int) -> int:
    return int(math.ceil(value / multiple) * multiple)


def _find_prohibited_param_keys(value: Any) -> list[str]:
    found: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            key_text = str(key)
            if key_text in PROHIBITED_KEYS:
                found.append(key_text)
            found.extend(_find_prohibited_param_keys(child))
    elif isinstance(value, list):
        for child in value:
            found.extend(_find_prohibited_param_keys(child))
    return found
