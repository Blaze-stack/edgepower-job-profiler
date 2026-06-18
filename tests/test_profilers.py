from __future__ import annotations

import json
from pathlib import Path

from edgepower_job_profiler.models import ResourceRequest, TaskSpec
from edgepower_job_profiler.policy import Policy
from edgepower_job_profiler.profilers import profile_task


def make_task(tmp_path: Path, task_type: str, params: dict, resources: ResourceRequest | None = None):
    return TaskSpec(
        name="unit",
        task_type=task_type,
        params=params,
        resources=resources or ResourceRequest(cpu_ms=10_000, wall_ms=10_000, memory_mb=128, input_bytes=10_000, output_bytes=10_000),
        source_path=tmp_path / "spec.json",
        spec_dir=tmp_path,
        raw_keys=frozenset({"type", "params", "resources"}),
    )


def test_hash_file_estimate_uses_metadata_only(tmp_path):
    sample = tmp_path / "input.txt"
    sample.write_text("abc", encoding="utf-8")
    result = profile_task(make_task(tmp_path, "hash_file", {"path": "input.txt"}), Policy())

    assert result.accepted
    assert result.estimate.input_bytes == 3
    assert result.estimate.output_bytes == 32
    assert result.estimate.details["inspection"] == "metadata_only"


def test_csv_profile_counts_rows_and_columns(tmp_path):
    sample = tmp_path / "input.csv"
    sample.write_text("a,b\n1,2\n3,4\n", encoding="utf-8")
    result = profile_task(make_task(tmp_path, "csv_profile", {"path": "input.csv"}), Policy())

    assert result.accepted
    assert result.estimate.details["row_count"] == 3
    assert result.estimate.details["column_count"] == 2


def test_json_transform_estimates_projected_output(tmp_path):
    sample = tmp_path / "input.json"
    sample.write_text(json.dumps([{"id": 1, "secret": "hide", "value": 7}]), encoding="utf-8")
    result = profile_task(
        make_task(
            tmp_path,
            "json_transform_estimate",
            {"path": "input.json", "operations": [{"type": "select_keys", "keys": ["id", "value"]}]},
        ),
        Policy(),
    )

    assert result.accepted
    assert result.estimate.output_bytes < result.estimate.input_bytes
    assert result.estimate.details["operation_count"] == 1


def test_http_probe_is_offline_estimate(tmp_path):
    result = profile_task(
        make_task(
            tmp_path,
            "http_probe",
            {"url": "https://example.com/status", "method": "HEAD", "expected_response_bytes": 2048},
        ),
        Policy(),
    )

    assert result.accepted
    assert result.estimate.output_bytes == 2048
    assert result.estimate.details["inspection"] == "offline_estimate"


def test_input_paths_cannot_escape_spec_directory(tmp_path):
    outside = tmp_path.parent / "outside.txt"
    outside.write_text("nope", encoding="utf-8")
    result = profile_task(make_task(tmp_path, "hash_file", {"path": "../outside.txt"}), Policy())

    assert not result.accepted
    assert any("must stay under the spec directory" in violation for violation in result.violations)
