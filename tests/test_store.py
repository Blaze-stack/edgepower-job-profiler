from edgepower_job_profiler.events import build_profile_event
from edgepower_job_profiler.models import Estimate, ProfileResult, ResourceRequest
from edgepower_job_profiler.policy import Policy
from edgepower_job_profiler.store import ProfileStore


def test_store_persists_profile_and_event(tmp_path):
    result = ProfileResult(
        task_name="unit",
        task_type="hash_file",
        job_name=None,
        status="accepted",
        accepted=True,
        estimate=Estimate(cpu_ms=1, wall_ms=2, memory_mb=16, input_bytes=3, output_bytes=32),
        requested=ResourceRequest(cpu_ms=10, wall_ms=20),
        recommendations={"cpu_ms": 100, "wall_ms": 100, "memory_mb": 32, "input_bytes": 3, "output_bytes": 544},
        warnings=[],
        violations=[],
        spec_hash="abc",
        policy=Policy().to_public_dict(),
    )
    event = build_profile_event(result)
    store = ProfileStore(tmp_path / "profiles.sqlite")

    profile_id = store.add_profile(result, event)
    events = store.iter_events()

    assert profile_id == 1
    assert store.count_profiles() == 1
    assert events[0]["event"] == "edgepower.profile"

