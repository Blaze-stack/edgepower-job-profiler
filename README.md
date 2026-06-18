# edgepower-job-profiler

`edgepower-job-profiler` is a safe Python CLI for profiling allowlisted EdgePower task definitions before they are admitted to workers. It loads task or job specs, runs deterministic local dry-run profilers, validates requested resources against policy, recommends limits, stores profile history in SQLite, and emits public-safe `edgepower.profile` events for Chainlog or plain JSON pipelines.

The profiler never executes arbitrary shell commands, scripts, containers, or remote code. The built-in profilers only inspect bounded local metadata/content for explicitly supported task types, and the HTTP profiler is an offline estimator by default.

## Install

```powershell
cd "C:\Users\Bigbo\OneDrive\Documents\github revamp\edgepower-job-profiler"
python -m pip install -e .[test]
edgepower-job-profiler --help
```

The project uses only the Python standard library at runtime. Python 3.9+ is supported for JSON specs and policies; TOML loading is available when running on Python 3.11+.

## Quick Start

Profile a safe example task and store the result in SQLite:

```powershell
edgepower-job-profiler profile examples/hash-file-task.json --db .edgepower-profiler/profiles.sqlite
```

Append public-safe Chainlog JSONL events while profiling:

```powershell
edgepower-job-profiler profile examples/http-probe-job.json --chainlog .edgepower-profiler/chainlog.jsonl
```

Validate without storing history:

```powershell
edgepower-job-profiler validate examples/csv-profile-task.json --json
```

Export stored events:

```powershell
edgepower-job-profiler export --db .edgepower-profiler/profiles.sqlite --format jsonl
```

## Spec Format

A single task spec can use `kind: EdgePowerTask`:

```json
{
  "apiVersion": "edgepower.io/v1",
  "kind": "EdgePowerTask",
  "metadata": { "name": "sample-hash" },
  "task": {
    "type": "hash_file",
    "params": {
      "path": "data/sample.txt",
      "algorithm": "sha256"
    },
    "resources": {
      "cpu_ms": 150,
      "wall_ms": 200,
      "memory_mb": 64,
      "input_bytes": 128,
      "output_bytes": 512
    }
  }
}
```

A job spec can contain multiple tasks:

```json
{
  "apiVersion": "edgepower.io/v1",
  "kind": "EdgePowerJob",
  "metadata": { "name": "offline-probes" },
  "tasks": [
    {
      "id": "docs-head",
      "type": "http_probe",
      "params": {
        "url": "https://example.com/docs",
        "method": "HEAD",
        "expected_response_bytes": 2048
      },
      "resources": {
        "cpu_ms": 100,
        "wall_ms": 1000,
        "memory_mb": 32,
        "input_bytes": 48,
        "output_bytes": 4096
      }
    }
  ]
}
```

Specs may be JSON or TOML. Relative input paths are resolved from the spec file directory and must remain under that directory unless a policy explicitly allows external inputs.

## Built-In Profilers

| Task type | Dry-run behavior | Estimates |
| --- | --- | --- |
| `hash_file` | Uses file metadata only; does not print or publish the path or digest. | Input bytes, digest output bytes, CPU/wall estimate, memory floor. |
| `csv_profile` | Reads bounded local CSV content when within policy, then counts rows and columns without publishing values or headers. | Input bytes, profile output bytes, row/column details, CPU/wall estimate. |
| `json_transform_estimate` | Parses bounded local JSON and simulates only allowlisted structural operations: `compact`, `pretty_print`, `select_keys`, `redact_keys`. | Input bytes, estimated transformed output bytes, node count, CPU/wall estimate. |
| `http_probe` | Offline URL/request-size estimator. It does not make a live request by default. | Request bytes, expected response bytes, timeout-based wall estimate, memory floor. |

Unsupported task types and executable fields such as `command`, `script`, `shell`, `entrypoint`, `code`, or `remote_code` are rejected.

## Policy Checks

The default policy allowlists only the built-in safe task types and enforces bounded resources:

```json
{
  "name": "default",
  "version": "2026-06-18",
  "allowed_task_types": [
    "hash_file",
    "csv_profile",
    "json_transform_estimate",
    "http_probe"
  ],
  "max_cpu_ms": 600000,
  "max_wall_ms": 900000,
  "max_memory_mb": 512,
  "max_input_bytes": 100000000,
  "max_output_bytes": 50000000,
  "max_tasks_per_spec": 50,
  "max_csv_rows": 100000,
  "max_json_nodes": 250000,
  "max_http_timeout_ms": 5000,
  "allow_external_inputs": false,
  "allow_live_http": false
}
```

Use `--policy path\to\policy.json` or `--policy path\to\policy.toml` to override limits. The validator rejects requests above policy maxima and requests that are lower than the deterministic estimate. Missing requests are allowed; the CLI returns recommended limits for each task.

## Chainlog Output

`profile --chainlog path.jsonl` appends one JSON object per task:

```json
{
  "event": "edgepower.profile",
  "version": 1,
  "chainlog": {
    "schema": "chainlog.event.v1",
    "visibility": "public-safe",
    "topic": "edgepower.profile"
  },
  "subject": {
    "task_name": "docs-head",
    "task_type": "http_probe",
    "job_name": "offline-probes"
  },
  "decision": {
    "accepted": true,
    "status": "accepted",
    "violation_count": 0,
    "warning_count": 0
  }
}
```

Events intentionally exclude task params, file paths, URLs, headers, request bodies, local paths, secrets, and raw input/output content. They include only public-safe metadata: task names/types, estimates, requested resources, recommendations, policy summary, warnings, violations, and a sanitized spec fingerprint.

## CLI

```text
edgepower-job-profiler profile SPEC [SPEC ...] [--policy POLICY] [--db DB] [--chainlog JSONL] [--json] [--no-store]
edgepower-job-profiler validate SPEC [SPEC ...] [--policy POLICY] [--json]
edgepower-job-profiler export [--db DB] [--format jsonl|json] [--limit N] [--output PATH]
```

Exit codes:

- `0`: all loaded tasks passed policy.
- `2`: one or more loaded tasks were blocked by policy or profiler safety checks.
- other non-zero values: malformed input, missing files, or unexpected CLI errors.

## Development

```powershell
python -m pip install -e .[test]
python -m pytest
```

Tests cover policy validation, profiler estimates, SQLite persistence, public-safe event payloads, and CLI behavior. They do not perform live network requests.
