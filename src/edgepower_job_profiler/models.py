"""Shared data models."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


RESOURCE_FIELDS = ("cpu_ms", "wall_ms", "memory_mb", "input_bytes", "output_bytes")


@dataclass(frozen=True)
class ResourceRequest:
    cpu_ms: int | None = None
    wall_ms: int | None = None
    memory_mb: int | None = None
    input_bytes: int | None = None
    output_bytes: int | None = None

    @classmethod
    def from_mapping(cls, value: dict[str, Any] | None) -> "ResourceRequest":
        if value is None:
            return cls()
        if not isinstance(value, dict):
            raise ValueError("resources must be an object")

        parsed: dict[str, int | None] = {}
        for field_name in RESOURCE_FIELDS:
            raw = value.get(field_name)
            if raw is None:
                parsed[field_name] = None
                continue
            if isinstance(raw, bool):
                raise ValueError(f"resource {field_name} must be an integer")
            try:
                parsed[field_name] = int(raw)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"resource {field_name} must be an integer") from exc
        return cls(**parsed)

    def to_public_dict(self) -> dict[str, int]:
        return {
            field_name: value
            for field_name in RESOURCE_FIELDS
            if (value := getattr(self, field_name)) is not None
        }


@dataclass(frozen=True)
class TaskSpec:
    name: str
    task_type: str
    params: dict[str, Any]
    resources: ResourceRequest
    source_path: Path
    spec_dir: Path
    index: int = 0
    job_name: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    raw_keys: frozenset[str] = field(default_factory=frozenset)

    @property
    def public_id(self) -> str:
        if self.job_name:
            return f"{self.job_name}/{self.name}"
        return self.name


@dataclass(frozen=True)
class Estimate:
    cpu_ms: int
    wall_ms: int
    memory_mb: int
    input_bytes: int
    output_bytes: int
    details: dict[str, Any] = field(default_factory=dict)

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "cpu_ms": self.cpu_ms,
            "wall_ms": self.wall_ms,
            "memory_mb": self.memory_mb,
            "input_bytes": self.input_bytes,
            "output_bytes": self.output_bytes,
            "details": dict(self.details),
        }


@dataclass(frozen=True)
class ProfileResult:
    task_name: str
    task_type: str
    job_name: str | None
    status: str
    accepted: bool
    estimate: Estimate
    requested: ResourceRequest
    recommendations: dict[str, int]
    warnings: list[str]
    violations: list[str]
    spec_hash: str
    policy: dict[str, Any]
    profiler_version: str = "0.1.0"

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "task_name": self.task_name,
            "task_type": self.task_type,
            "job_name": self.job_name,
            "status": self.status,
            "accepted": self.accepted,
            "estimate": self.estimate.to_public_dict(),
            "requested": self.requested.to_public_dict(),
            "recommendations": dict(self.recommendations),
            "warnings": list(self.warnings),
            "violations": list(self.violations),
            "spec_hash": self.spec_hash,
            "policy": dict(self.policy),
            "profiler_version": self.profiler_version,
        }

