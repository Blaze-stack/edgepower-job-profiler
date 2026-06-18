"""Task and job spec loading."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .models import ResourceRequest, TaskSpec

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - pyproject requires 3.11+
    tomllib = None  # type: ignore[assignment]


class SpecError(ValueError):
    """Raised when a task or job spec is malformed."""


def load_spec_file(path: str | Path) -> list[TaskSpec]:
    spec_path = Path(path).resolve()
    if not spec_path.exists():
        raise SpecError("spec file was not found")
    if not spec_path.is_file():
        raise SpecError("spec path must be a file")

    raw = _load_mapping(spec_path)
    base_dir = spec_path.parent
    metadata = _mapping_or_empty(raw.get("metadata"), "metadata")
    job_name = _string_or_default(metadata.get("name"), spec_path.stem)

    if isinstance(raw.get("tasks"), list):
        tasks = []
        for index, item in enumerate(raw["tasks"]):
            tasks.append(_task_from_mapping(item, spec_path, base_dir, index, job_name))
        if not tasks:
            raise SpecError("job spec must contain at least one task")
        return tasks

    if isinstance(raw.get("task"), dict):
        return [_task_from_mapping(raw["task"], spec_path, base_dir, 0, None, job_name)]

    if "type" in raw:
        return [_task_from_mapping(raw, spec_path, base_dir, 0, None, job_name)]

    raise SpecError("spec must contain a task object, tasks array, or top-level type")


def public_spec_fingerprint(task: TaskSpec) -> str:
    """Hash only public-safe identifying fields, never task params."""

    payload = {
        "job_name": task.job_name,
        "task_name": task.name,
        "task_type": task.task_type,
        "index": task.index,
        "requested": task.resources.to_public_dict(),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _load_mapping(path: Path) -> dict[str, Any]:
    suffix = path.suffix.lower()
    try:
        if suffix == ".json":
            with path.open("r", encoding="utf-8") as handle:
                value = json.load(handle)
        elif suffix == ".toml":
            if tomllib is None:
                raise SpecError("TOML specs require Python 3.11+")
            with path.open("rb") as handle:
                value = tomllib.load(handle)
        else:
            raise SpecError("spec file must be JSON or TOML")
    except json.JSONDecodeError as exc:
        raise SpecError(f"invalid JSON spec: {exc.msg}") from exc

    if not isinstance(value, dict):
        raise SpecError("spec root must be an object")
    return value


def _task_from_mapping(
    raw: Any,
    spec_path: Path,
    base_dir: Path,
    index: int,
    job_name: str | None,
    fallback_name: str | None = None,
) -> TaskSpec:
    if not isinstance(raw, dict):
        raise SpecError("task entries must be objects")

    metadata = _mapping_or_empty(raw.get("metadata"), "task metadata")
    name = _string_or_default(
        raw.get("id") or raw.get("name") or metadata.get("name"),
        fallback_name or f"task-{index + 1}",
    )
    task_type = raw.get("type")
    if not isinstance(task_type, str) or not task_type.strip():
        raise SpecError(f"task {name} must include a non-empty type")

    params = raw.get("params", raw.get("parameters", {}))
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise SpecError(f"task {name} params must be an object")

    try:
        resources = ResourceRequest.from_mapping(raw.get("resources", raw.get("resource_requests")))
    except ValueError as exc:
        raise SpecError(f"task {name}: {exc}") from exc

    return TaskSpec(
        name=name,
        task_type=task_type.strip(),
        params=dict(params),
        resources=resources,
        source_path=spec_path,
        spec_dir=base_dir,
        index=index,
        job_name=job_name,
        metadata=dict(metadata),
        raw_keys=frozenset(str(key) for key in raw.keys()),
    )


def _mapping_or_empty(value: Any, label: str) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise SpecError(f"{label} must be an object")
    return value


def _string_or_default(value: Any, default: str) -> str:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return default

