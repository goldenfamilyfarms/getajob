from __future__ import annotations
import json
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path


@dataclass
class LedgerEntry:
    """Single submission record."""
    job_id: str
    job_title: str
    company: str
    apply_type: str  # "easy_apply" | "external"
    job_url: str
    timestamp: str  # ISO 8601


class SubmissionLedger:
    """Persistent JSON ledger for tracking submitted applications."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._entries: dict[str, LedgerEntry] = {}
        self._load()

    def _load(self) -> None:
        """Load existing ledger from disk, or initialize empty."""
        if self._path.exists():
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            for job_id, entry_data in raw.items():
                self._entries[job_id] = LedgerEntry(**entry_data)

    def _save(self) -> None:
        """Write ledger to disk."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        data = {jid: asdict(entry) for jid, entry in self._entries.items()}
        self._path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def contains(self, job_id: str) -> bool:
        """Check if job_id has already been submitted."""
        return job_id in self._entries

    def record(self, job_id: str, job_title: str, company: str,
               apply_type: str, job_url: str) -> None:
        """Record a successful submission and persist immediately."""
        self._entries[job_id] = LedgerEntry(
            job_id=job_id,
            job_title=job_title,
            company=company,
            apply_type=apply_type,
            job_url=job_url,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )
        self._save()

    def all_entries(self) -> dict[str, LedgerEntry]:
        """Return all ledger entries (for testing/export)."""
        return dict(self._entries)
