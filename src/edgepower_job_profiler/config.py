"""Configuration defaults for the EdgePower job profiler."""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_DB_PATH = Path(".edgepower-profiler") / "profiles.sqlite"
DEFAULT_CHAINLOG_PATH = Path(".edgepower-profiler") / "chainlog.jsonl"


def default_db_path() -> Path:
    """Return the configured default SQLite path."""

    return Path(os.environ.get("EDGEPOWER_PROFILER_DB", DEFAULT_DB_PATH))

