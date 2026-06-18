import json

from edgepower_job_profiler.events import build_profile_event
from edgepower_job_profiler.models import Estimate, ProfileResult, ResourceRequest
from edgepower_job_profiler.policy import Policy


def test_profile_event_is_public_safe():
    result = ProfileResult(
        task_name="probe",
        task_type="http_probe",
        job_name="job",
        status="accepted",
        accepted=True,
        estimate=Estimate(
            cpu_ms=10,
            wall_ms=100,
            memory_mb=24,
            input_bytes=30,
            output_bytes=1024,
            details={"method": "HEAD", "scheme": "https", "inspection": "offline_estimate"},
        ),
        requested=ResourceRequest(cpu_ms=100, wall_ms=1000),
        recommendations={"cpu_ms": 100, "wall_ms": 175, "memory_mb": 32, "input_bytes": 33, "output_bytes": 1536},
        warnings=[],
        violations=[],
        spec_hash="safehash",
        policy=Policy().to_public_dict(),
    )

    event = build_profile_event(result)
    encoded = json.dumps(event, sort_keys=True)

    assert event["event"] == "edgepower.profile"
    assert event["chainlog"]["visibility"] == "public-safe"
    assert "Authorization" not in encoded
    assert "secret" not in encoded
    assert "https://example.com" not in encoded
    assert "C:\\" not in encoded

