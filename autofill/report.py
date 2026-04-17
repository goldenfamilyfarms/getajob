"""Report generator for fill results.

Provides FillResult and FillReport dataclasses with categorized
property accessors (succeeded, failed, manual_attention, skipped),
human-readable console output, and JSON export/round-trip serialization.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

VALID_STATUSES: tuple[str, ...] = ("success", "failed", "skipped", "manual_attention")


@dataclass
class FillResult:
    """Outcome of a single field fill attempt."""

    field_name: str
    status: str  # "success", "failed", "skipped", "manual_attention"
    value_intended: str
    value_actual: str | None = None
    locator_used: str | None = None
    error: str | None = None
    attempts: int = 1


@dataclass
class FillReport:
    """Aggregated results for a complete form-fill run."""

    job_url: str
    company: str
    timestamp: str
    results: list[FillResult]

    @property
    def succeeded(self) -> list[FillResult]:
        return [r for r in self.results if r.status == "success"]

    @property
    def failed(self) -> list[FillResult]:
        return [r for r in self.results if r.status == "failed"]

    @property
    def manual_attention(self) -> list[FillResult]:
        return [r for r in self.results if r.status == "manual_attention"]

    @property
    def skipped(self) -> list[FillResult]:
        return [r for r in self.results if r.status == "skipped"]


def print_report(report: FillReport) -> None:
    """Print human-readable summary to console."""
    total = len(report.results)
    print(f"\n{'=' * 60}")
    print(f"  Fill Report — {report.company}")
    print(f"  URL: {report.job_url}")
    print(f"  Timestamp: {report.timestamp}")
    print(f"{'=' * 60}")
    print(
        f"  Total: {total}  |  "
        f"Success: {len(report.succeeded)}  |  "
        f"Failed: {len(report.failed)}  |  "
        f"Manual: {len(report.manual_attention)}  |  "
        f"Skipped: {len(report.skipped)}"
    )

    if report.failed:
        print(f"\n{'─' * 60}")
        print("  FAILED FIELDS:")
        for r in report.failed:
            print(f"    • {r.field_name}: {r.error} (attempts: {r.attempts})")

    if report.manual_attention:
        print(f"\n{'─' * 60}")
        print("  MANUAL ATTENTION:")
        for r in report.manual_attention:
            detail = r.error or f"expected={r.value_intended!r}, actual={r.value_actual!r}"
            print(f"    • {r.field_name}: {detail}")

    print(f"{'=' * 60}\n")


def export_report_json(report: FillReport, path: Path) -> None:
    """Write report as a JSON file."""
    path.write_text(serialize_report(report), encoding="utf-8")


def serialize_report(report: FillReport) -> str:
    """Serialize FillReport to a JSON string."""
    return json.dumps(asdict(report), indent=2)


def deserialize_report(json_str: str) -> FillReport:
    """Deserialize a JSON string to a FillReport."""
    data = json.loads(json_str)
    results = [FillResult(**r) for r in data.pop("results")]
    return FillReport(**data, results=results)
