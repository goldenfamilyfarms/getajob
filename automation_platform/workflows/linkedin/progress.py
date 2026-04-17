"""Application progress tracker — saves state to JSON for resume support.

Tracks which job IDs have been processed (attempted, filled, skipped, failed)
so the pipeline can resume from where it left off after a crash.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

PROGRESS_FILE = Path("data/linkedin/application_progress.json")


def load_progress() -> dict:
    """Load progress from disk. Returns empty dict if no file exists."""
    if not PROGRESS_FILE.exists():
        return {"processed_ids": {}, "stats": {"attempted": 0, "filled": 0, "skipped": 0, "failed": 0}}
    try:
        return json.loads(PROGRESS_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"processed_ids": {}, "stats": {"attempted": 0, "filled": 0, "skipped": 0, "failed": 0}}


def save_progress(progress: dict) -> None:
    """Save progress to disk."""
    PROGRESS_FILE.parent.mkdir(parents=True, exist_ok=True)
    PROGRESS_FILE.write_text(
        json.dumps(progress, indent=2, default=str) + "\n",
        encoding="utf-8",
    )


def mark_job(progress: dict, job_id: str, status: str, title: str = "", company: str = "") -> None:
    """Mark a job as processed with the given status."""
    progress["processed_ids"][job_id] = {
        "status": status,
        "title": title,
        "company": company,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    if status in progress["stats"]:
        progress["stats"][status] += 1
    progress["stats"]["attempted"] += 1
    save_progress(progress)


def is_processed(progress: dict, job_id: str) -> bool:
    """Check if a job has already been processed."""
    return job_id in progress["processed_ids"]
