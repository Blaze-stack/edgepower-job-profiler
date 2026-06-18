"""Public-safe Chainlog event construction."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from .models import ProfileResult


def build_profile_event(result: ProfileResult) -> dict[str, Any]:
    occurred_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    stable_payload = {
        "spec_hash": result.spec_hash,
        "task_name": result.task_name,
        "task_type": result.task_type,
        "status": result.status,
        "estimate": result.estimate.to_public_dict(),
        "violations": result.violations,
    }
    event_id = "epfp_" + hashlib.sha256(
        json.dumps(stable_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:24]

    return {
        "event": "edgepower.profile",
        "version": 1,
        "id": event_id,
        "occurred_at": occurred_at,
        "chainlog": {
            "schema": "chainlog.event.v1",
            "visibility": "public-safe",
            "topic": "edgepower.profile",
        },
        "subject": {
            "task_name": result.task_name,
            "task_type": result.task_type,
            "job_name": result.job_name,
        },
        "decision": {
            "accepted": result.accepted,
            "status": result.status,
            "violation_count": len(result.violations),
            "warning_count": len(result.warnings),
        },
        "estimates": result.estimate.to_public_dict(),
        "requested": result.requested.to_public_dict(),
        "recommendations": dict(result.recommendations),
        "policy": dict(result.policy),
        "provenance": {
            "spec_hash": result.spec_hash,
            "profiler_version": result.profiler_version,
        },
        "warnings": list(result.warnings),
        "violations": list(result.violations),
    }
