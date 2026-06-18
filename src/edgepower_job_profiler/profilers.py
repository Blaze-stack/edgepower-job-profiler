"""Allowlisted deterministic dry-run profilers."""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from .models import Estimate, ProfileResult, TaskSpec
from .policy import Policy, recommend_limits, validate_estimate_and_requests, validate_static_task
from .specs import public_spec_fingerprint


class ProfilerError(ValueError):
    """Raised when a safe profiler cannot inspect a task."""


ProfilerFn = Callable[[TaskSpec, Policy], tuple[Estimate, list[str]]]


def profile_tasks(tasks: list[TaskSpec], policy: Policy) -> list[ProfileResult]:
    return [profile_task(task, policy) for task in tasks]


def profile_task(task: TaskSpec, policy: Policy) -> ProfileResult:
    violations = validate_static_task(task, policy)
    warnings: list[str] = []
    estimate = Estimate(cpu_ms=0, wall_ms=0, memory_mb=0, input_bytes=0, output_bytes=0)

    profiler = PROFILERS.get(task.task_type)
    if profiler is None:
        if task.task_type in policy.allowed_task_types:
            violations.append(f"task type '{task.task_type}' has no local safe profiler")
    elif not violations:
        try:
            estimate, profiler_warnings = profiler(task, policy)
            warnings.extend(profiler_warnings)
        except ProfilerError as exc:
            violations.append(str(exc))

    recommendations = recommend_limits(estimate, policy)
    policy_violations, policy_warnings = validate_estimate_and_requests(
        task,
        estimate,
        policy,
        recommendations,
    )
    violations.extend(policy_violations)
    warnings.extend(policy_warnings)
    accepted = not violations
    return ProfileResult(
        task_name=task.name,
        task_type=task.task_type,
        job_name=task.job_name,
        status="accepted" if accepted else "blocked",
        accepted=accepted,
        estimate=estimate,
        requested=task.resources,
        recommendations=recommendations,
        warnings=warnings,
        violations=violations,
        spec_hash=public_spec_fingerprint(task),
        policy=policy.to_public_dict(),
    )


def profile_hash_file(task: TaskSpec, policy: Policy) -> tuple[Estimate, list[str]]:
    path = _resolve_input_path(task, "path", policy)
    size = path.stat().st_size
    algorithm = str(task.params.get("algorithm", "sha256")).lower()
    digest_sizes = {"sha256": 32, "sha512": 64, "blake2b": 64}
    if algorithm not in digest_sizes:
        raise ProfilerError("hash algorithm is not allowlisted")

    cpu_ms = 5 + math.ceil(size / 250_000)
    wall_ms = cpu_ms + 5 + math.ceil(size / 500_000)
    estimate = Estimate(
        cpu_ms=cpu_ms,
        wall_ms=wall_ms,
        memory_mb=16,
        input_bytes=size,
        output_bytes=digest_sizes[algorithm],
        details={
            "algorithm": algorithm,
            "inspection": "metadata_only",
        },
    )
    return estimate, []


def profile_csv(task: TaskSpec, policy: Policy) -> tuple[Estimate, list[str]]:
    path = _resolve_input_path(task, "path", policy)
    size = path.stat().st_size
    warnings: list[str] = []
    if size > policy.max_input_bytes:
        row_count = max(1, math.ceil(size / 80))
        column_count = int(task.params.get("expected_columns", 0) or 0)
        warnings.append("CSV input exceeded policy cap; used metadata-only estimate")
    else:
        delimiter = str(task.params.get("delimiter", ","))[:1] or ","
        row_count = 0
        column_count = 0
        with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as handle:
            reader = csv.reader(handle, delimiter=delimiter)
            for row in reader:
                row_count += 1
                column_count = max(column_count, len(row))
                if row_count >= policy.max_csv_rows:
                    warnings.append("CSV row inspection reached policy row cap")
                    break

    profile_doc = {
        "row_count": row_count,
        "column_count": column_count,
        "has_header": bool(task.params.get("has_header", True)),
    }
    output_bytes = len(json.dumps(profile_doc, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    cpu_ms = 10 + math.ceil(size / 100_000) + math.ceil(row_count / 1_000)
    wall_ms = cpu_ms + 15 + math.ceil(size / 250_000)
    memory_mb = max(32, min(policy.max_memory_mb, 16 + column_count * 2))
    estimate = Estimate(
        cpu_ms=cpu_ms,
        wall_ms=wall_ms,
        memory_mb=memory_mb,
        input_bytes=size,
        output_bytes=output_bytes,
        details=profile_doc,
    )
    return estimate, warnings


def profile_json_transform(task: TaskSpec, policy: Policy) -> tuple[Estimate, list[str]]:
    path = _resolve_input_path(task, "path", policy)
    size = path.stat().st_size
    warnings: list[str] = []
    operations = _normalise_operations(task.params.get("operations", []))

    if size > policy.max_input_bytes:
        output_bytes = _estimate_json_size_without_reading(size, operations)
        node_count = 0
        top_level = "unknown"
        warnings.append("JSON input exceeded policy cap; used metadata-only estimate")
    else:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            try:
                data = json.load(handle)
            except json.JSONDecodeError as exc:
                raise ProfilerError("JSON input is invalid") from exc
        node_count = _count_json_nodes(data, policy.max_json_nodes)
        top_level = type(data).__name__
        output_bytes = _estimate_json_output_bytes(data, operations)

    cpu_ms = 12 + math.ceil(size / 80_000) + math.ceil(max(node_count, 1) / 2_500)
    wall_ms = cpu_ms + 15 + math.ceil(size / 150_000)
    memory_mb = max(32, min(policy.max_memory_mb, math.ceil(size / 1_000_000) + 32))
    estimate = Estimate(
        cpu_ms=cpu_ms,
        wall_ms=wall_ms,
        memory_mb=memory_mb,
        input_bytes=size,
        output_bytes=output_bytes,
        details={
            "operation_count": len(operations),
            "top_level": top_level,
            "node_count": node_count,
        },
    )
    return estimate, warnings


def profile_http_probe(task: TaskSpec, policy: Policy) -> tuple[Estimate, list[str]]:
    url = task.params.get("url")
    if not isinstance(url, str) or not url.strip():
        raise ProfilerError("http_probe requires a URL")
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ProfilerError("http_probe URL must use http or https")
    if parsed.username or parsed.password:
        raise ProfilerError("http_probe URL credentials are not allowed")

    method = str(task.params.get("method", "HEAD")).upper()
    if method not in {"HEAD", "GET", "OPTIONS"}:
        raise ProfilerError("http_probe method is not allowlisted")

    if bool(task.params.get("live", False)):
        if not policy.allow_live_http:
            raise ProfilerError("live HTTP probes are disabled by policy")
        raise ProfilerError("live HTTP probes are not implemented by this safe profiler")

    timeout_ms = _int_param(task.params.get("timeout_ms", 1000), "timeout_ms")
    if timeout_ms > policy.max_http_timeout_ms:
        raise ProfilerError("http_probe timeout exceeds policy maximum")

    headers = task.params.get("headers", {})
    if headers is None:
        headers = {}
    if not isinstance(headers, dict):
        raise ProfilerError("http_probe headers must be an object")

    expected_response_bytes = _int_param(
        task.params.get("expected_response_bytes", 1024 if method == "HEAD" else 16_384),
        "expected_response_bytes",
    )
    request_bytes = len(method) + len(parsed.scheme) + len(parsed.netloc) + len(parsed.path or "/")
    for key, value in headers.items():
        request_bytes += len(str(key)) + len(str(value)) + 4

    cpu_ms = 8 + math.ceil(request_bytes / 500)
    wall_ms = min(policy.max_wall_ms, timeout_ms + 25)
    estimate = Estimate(
        cpu_ms=cpu_ms,
        wall_ms=wall_ms,
        memory_mb=24,
        input_bytes=request_bytes,
        output_bytes=expected_response_bytes,
        details={
            "method": method,
            "scheme": parsed.scheme,
            "inspection": "offline_estimate",
        },
    )
    return estimate, []


PROFILERS: dict[str, ProfilerFn] = {
    "hash_file": profile_hash_file,
    "csv_profile": profile_csv,
    "json_transform_estimate": profile_json_transform,
    "http_probe": profile_http_probe,
}


def _resolve_input_path(task: TaskSpec, param_name: str, policy: Policy) -> Path:
    value = task.params.get(param_name)
    if not isinstance(value, str) or not value.strip():
        raise ProfilerError(f"{task.task_type} requires a local input path")

    candidate = Path(value)
    if candidate.is_absolute():
        resolved = candidate.resolve()
        if not policy.allow_external_inputs:
            raise ProfilerError("absolute input paths are disabled by policy")
    else:
        resolved = (task.spec_dir / candidate).resolve()

    if not policy.allow_external_inputs:
        try:
            resolved.relative_to(task.spec_dir.resolve())
        except ValueError as exc:
            raise ProfilerError("input path must stay under the spec directory") from exc

    if not resolved.exists():
        raise ProfilerError("input file was not found")
    if not resolved.is_file():
        raise ProfilerError("input path must be a regular file")
    return resolved


def _normalise_operations(raw: Any) -> list[dict[str, Any]]:
    if raw in (None, ""):
        return []
    if isinstance(raw, dict):
        operations = [raw]
    elif isinstance(raw, list):
        operations = raw
    else:
        raise ProfilerError("JSON operations must be an object or array")

    normalised: list[dict[str, Any]] = []
    for operation in operations:
        if not isinstance(operation, dict):
            raise ProfilerError("JSON operation entries must be objects")
        operation_type = operation.get("type", operation.get("op"))
        if operation_type not in {"compact", "pretty_print", "redact_keys", "select_keys"}:
            raise ProfilerError("JSON transform operation is not allowlisted")
        normalised.append(dict(operation, type=operation_type))
    return normalised


def _estimate_json_size_without_reading(size: int, operations: list[dict[str, Any]]) -> int:
    multiplier = 1.0
    for operation in operations:
        operation_type = operation["type"]
        if operation_type == "compact":
            multiplier *= 0.85
        elif operation_type == "pretty_print":
            multiplier *= 1.25
        elif operation_type == "select_keys":
            multiplier *= 0.65
        elif operation_type == "redact_keys":
            multiplier *= 0.95
    return max(2, math.ceil(size * multiplier))


def _estimate_json_output_bytes(data: Any, operations: list[dict[str, Any]]) -> int:
    transformed = data
    pretty = False
    for operation in operations:
        operation_type = operation["type"]
        if operation_type == "select_keys":
            keys = _string_list(operation.get("keys", []))
            transformed = _select_keys(transformed, set(keys))
        elif operation_type == "redact_keys":
            keys = _string_list(operation.get("keys", []))
            transformed = _redact_keys(transformed, set(keys))
        elif operation_type == "pretty_print":
            pretty = True
        elif operation_type == "compact":
            pretty = False

    if pretty:
        encoded = json.dumps(transformed, indent=2, sort_keys=True)
    else:
        encoded = json.dumps(transformed, sort_keys=True, separators=(",", ":"))
    return len(encoded.encode("utf-8"))


def _select_keys(value: Any, keys: set[str]) -> Any:
    if isinstance(value, dict):
        return {key: _select_keys(child, keys) for key, child in value.items() if key in keys}
    if isinstance(value, list):
        return [_select_keys(item, keys) for item in value]
    return value


def _redact_keys(value: Any, keys: set[str]) -> Any:
    if isinstance(value, dict):
        return {
            key: "[redacted]" if key in keys else _redact_keys(child, keys)
            for key, child in value.items()
        }
    if isinstance(value, list):
        return [_redact_keys(item, keys) for item in value]
    return value


def _count_json_nodes(value: Any, cap: int) -> int:
    count = 0
    stack = [value]
    while stack and count <= cap:
        current = stack.pop()
        count += 1
        if isinstance(current, dict):
            stack.extend(current.values())
        elif isinstance(current, list):
            stack.extend(current)
    return count


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        raise ProfilerError("JSON operation keys must be an array")
    return [str(item) for item in value]


def _int_param(value: Any, name: str) -> int:
    if isinstance(value, bool):
        raise ProfilerError(f"{name} must be a positive integer")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ProfilerError(f"{name} must be a positive integer") from exc
    if parsed <= 0:
        raise ProfilerError(f"{name} must be a positive integer")
    return parsed
