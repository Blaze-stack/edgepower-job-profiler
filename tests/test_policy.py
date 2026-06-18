from pathlib import Path

from edgepower_job_profiler.models import Estimate, ResourceRequest, TaskSpec
from edgepower_job_profiler.policy import Policy, recommend_limits, validate_estimate_and_requests, validate_static_task


def task(tmp_path: Path, task_type: str = "hash_file", **kwargs):
    return TaskSpec(
        name="unit",
        task_type=task_type,
        params=kwargs.pop("params", {}),
        resources=kwargs.pop("resources", ResourceRequest()),
        source_path=tmp_path / "spec.json",
        spec_dir=tmp_path,
        raw_keys=frozenset(kwargs.pop("raw_keys", {"type", "params", "resources"})),
    )


def test_policy_rejects_non_allowlisted_task(tmp_path):
    policy = Policy()
    violations = validate_static_task(task(tmp_path, "shell_exec"), policy)

    assert "not allowlisted" in violations[0]


def test_policy_rejects_executable_fields(tmp_path):
    policy = Policy()
    violations = validate_static_task(task(tmp_path, raw_keys={"type", "command"}), policy)

    assert any("command" in violation for violation in violations)


def test_policy_rejects_requests_above_max_and_below_estimate(tmp_path):
    policy = Policy(max_cpu_ms=1000, max_wall_ms=2000, max_memory_mb=128)
    estimate = Estimate(cpu_ms=500, wall_ms=600, memory_mb=64, input_bytes=10, output_bytes=20)
    spec = task(
        tmp_path,
        resources=ResourceRequest(cpu_ms=200, wall_ms=3000, memory_mb=64, input_bytes=10, output_bytes=20),
    )
    recommendations = recommend_limits(estimate, policy)

    violations, warnings = validate_estimate_and_requests(spec, estimate, policy, recommendations)

    assert any("requested cpu_ms 200 is below estimated 500" == violation for violation in violations)
    assert any("requested wall_ms 3000 exceeds policy maximum 2000" == violation for violation in violations)
    assert warnings == []

