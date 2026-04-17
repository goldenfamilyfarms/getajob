"""Fill result tracking and reporting — data models and helpers.

Migrated from pw_autofill/report.py. Contains FillResult and FillReport
dataclasses plus print_report() and export_json() utility functions.
These are plain data models (not DB models) used by fields.py, filler.py,
and the LinkedIn pipeline for tracking form-fill outcomes.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class FillResult:
    """Outcome of a single field fill attempt."""

    field_name: str
    status: str  # "success", "failed", "skipped", "manual_attention"
    value_intended: str = ""
    value_actual: str | None = None
    locator_used: str | None = None
    error: str | None = None
    attempts: int = 1


@dataclass
class FillReport:
    """Aggregated results for a form-fill run."""

    job_url: str
    site_name: str
    timestamp: str
    results: list[FillResult] = field(default_factory=list)
    submit_status: str = "not_attempted"
    # Allowed values: "not_attempted", "submitted", "submit_failed",
    #   "submit_skipped_incomplete", "submit_skipped_duplicate",
    #   "submit_skipped_user", "dry_run"
    submit_timestamp: str = ""
    # ISO 8601 timestamp of submission attempt, empty when not attempted

    @property
    def succeeded(self) -> list[FillResult]:
        return [r for r in self.results if r.status == "success"]

    @property
    def failed(self) -> list[FillResult]:
        return [r for r in self.results if r.status == "failed"]

    @property
    def manual_attention(self) -> list[FillResult]:
        return [r for r in self.results if r.status == "manual_attention"]


def print_report(report: FillReport) -> None:
    """Print human-readable summary."""
    total = len(report.results)
    print(f"\n{'=' * 60}")
    print(f"  Fill Report — {report.site_name}")
    print(f"  URL: {report.job_url}")
    print(f"  Timestamp: {report.timestamp}")
    print(f"{'=' * 60}")
    print(
        f"  Total: {total}  |  "
        f"Success: {len(report.succeeded)}  |  "
        f"Failed: {len(report.failed)}  |  "
        f"Manual: {len(report.manual_attention)}"
    )
    if report.failed:
        print(f"\n{'─' * 60}")
        print("  FAILED:")
        for r in report.failed:
            print(f"    • {r.field_name}: {r.error}")
    if report.manual_attention:
        print(f"\n{'─' * 60}")
        print("  MANUAL ATTENTION:")
        for r in report.manual_attention:
            print(f"    • {r.field_name}: {r.error or r.value_actual}")
    print(f"{'=' * 60}\n")


def export_json(report: FillReport, path: Path) -> None:
    """Write report as JSON."""
    path.write_text(json.dumps(asdict(report), indent=2), encoding="utf-8")
