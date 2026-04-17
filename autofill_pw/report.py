"""Report generator for autofill_pw fill results.

Provides functions to generate, serialize, export, and print FillReport
and BatchSummary instances. Uses the shared data models from models.py.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from autofill_pw.models import BatchSummary, FillReport, FillResult


def generate_report(
    job_url: str,
    job_title: str,
    config_path: str,
    results: list[FillResult],
) -> FillReport:
    """Create a FillReport with an ISO 8601 UTC timestamp.

    Args:
        job_url: The LinkedIn job URL.
        job_title: The job title.
        config_path: The Active_Config_Path used for this session.
        results: List of FillResult from the fill process.

    Returns:
        A populated FillReport instance.
    """
    timestamp = datetime.now(timezone.utc).isoformat()
    return FillReport(
        job_url=job_url,
        job_title=job_title,
        timestamp=timestamp,
        config_path=config_path,
        results=results,
    )


def export_report_json(report: FillReport, path: Path) -> None:
    """Write report as a JSON file.

    Creates parent directories if they do not exist.

    Args:
        report: The FillReport to export.
        path: Destination file path (e.g. data/fill_reports/{job_id}_report.json).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(serialize_report(report), encoding="utf-8")


def print_report(report: FillReport) -> None:
    """Print a human-readable summary of a FillReport to the console."""
    total = len(report.results)
    print(f"\n{'=' * 60}")
    print(f"  Fill Report — {report.job_title}")
    print(f"  URL: {report.job_url}")
    print(f"  Config: {report.config_path}")
    print(f"  Timestamp: {report.timestamp}")
    print(f"{'=' * 60}")
    print(
        f"  Total: {total}  |  "
        f"Success: {len(report.succeeded)}  |  "
        f"Failed: {len(report.failed)}  |  "
        f"Manual: {len(report.manual_attention)}  |  "
        f"Skipped: {len(report.skipped)}  |  "
        f"Unmatched: {len(report.unmatched)}  |  "
        f"Learned: {len(report.learned)}"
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

    if report.unmatched:
        print(f"\n{'─' * 60}")
        print("  UNMATCHED FIELDS:")
        for r in report.unmatched:
            print(f"    • {r.field_name}")

    print(f"{'=' * 60}\n")


def print_batch_summary(summary: BatchSummary) -> None:
    """Print a batch summary showing per-job outcomes."""
    print(f"\n{'=' * 60}")
    print("  Batch Summary")
    print(f"{'=' * 60}")
    print(
        f"  Total: {summary.total_jobs}  |  "
        f"Succeeded: {summary.succeeded_jobs}  |  "
        f"Failed: {summary.failed_jobs}  |  "
        f"Skipped: {summary.skipped_jobs}"
    )
    print(f"{'─' * 60}")

    for report in summary.reports:
        success = len(report.succeeded)
        failed = len(report.failed)
        manual = len(report.manual_attention)
        print(
            f"  {report.job_title}  —  "
            f"success: {success}, failed: {failed}, manual: {manual}"
        )
        print(f"    {report.job_url}")

    print(f"{'=' * 60}\n")


def serialize_report(report: FillReport) -> str:
    """Serialize a FillReport to a JSON string."""
    return json.dumps(asdict(report), indent=2)


def deserialize_report(json_str: str) -> FillReport:
    """Deserialize a JSON string to a FillReport."""
    data = json.loads(json_str)
    results = [FillResult(**r) for r in data.pop("results")]
    return FillReport(**data, results=results)
