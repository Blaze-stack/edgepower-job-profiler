import json
import os
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def run_cli(args, cwd=ROOT):
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    return subprocess.run(
        [sys.executable, "-m", "edgepower_job_profiler", *args],
        cwd=cwd,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def test_cli_profile_writes_db_and_chainlog(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "sample.txt").write_text("hello", encoding="utf-8")
    spec = tmp_path / "spec.json"
    spec.write_text(
        json.dumps(
            {
                "kind": "EdgePowerTask",
                "metadata": {"name": "cli-hash"},
                "task": {
                    "type": "hash_file",
                    "params": {"path": "data/sample.txt"},
                    "resources": {
                        "cpu_ms": 500,
                        "wall_ms": 500,
                        "memory_mb": 64,
                        "input_bytes": 100,
                        "output_bytes": 128,
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    db = tmp_path / "profiles.sqlite"
    chainlog = tmp_path / "events.jsonl"

    completed = run_cli(["profile", str(spec), "--db", str(db), "--chainlog", str(chainlog), "--json"])

    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["results"][0]["accepted"] is True
    assert db.exists()
    records = [json.loads(line) for line in chainlog.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 1
    assert records[0]["event"] == "edgepower.profile"


def test_cli_validate_blocks_unsafe_command(tmp_path):
    spec = tmp_path / "spec.json"
    spec.write_text(
        json.dumps({"kind": "EdgePowerTask", "task": {"type": "hash_file", "command": "echo nope", "params": {}}}),
        encoding="utf-8",
    )

    completed = run_cli(["validate", str(spec), "--json"])

    assert completed.returncode == 2
    payload = json.loads(completed.stdout)
    assert payload["results"][0]["accepted"] is False
    assert any("command" in violation for violation in payload["results"][0]["violations"])


def test_cli_export_reads_stored_events(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "sample.txt").write_text("hello", encoding="utf-8")
    spec = tmp_path / "spec.json"
    spec.write_text(
        json.dumps(
            {
                "kind": "EdgePowerTask",
                "task": {
                    "type": "hash_file",
                    "params": {"path": "data/sample.txt"},
                    "resources": {"cpu_ms": 500, "wall_ms": 500, "memory_mb": 64},
                },
            }
        ),
        encoding="utf-8",
    )
    db = tmp_path / "profiles.sqlite"
    profile = run_cli(["profile", str(spec), "--db", str(db)])
    assert profile.returncode == 0, profile.stderr

    exported = run_cli(["export", "--db", str(db), "--format", "jsonl"])

    assert exported.returncode == 0
    assert "edgepower.profile" in exported.stdout
