"""Tests for the autofill_pw report module."""

from __future__ import annotations

import json
from pathlib import Path

from autofill_pw.models import BatchSummary, FillReport, FillResult
from autofill_pw.report import (
    deserialize_report,
    export_report_json,
    generate_report,
    print_batch_summary,
    print_report,
    serialize_report,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_result(status: str = "success", field_name: str = "First Name") -> FillResult:
    return FillResult(
        field_name=field_name,
        status=status,
        value_intended="Alice",
        value_actual="Alice",
        ref_used="e1",
        error=None,
        attempts=1,
        source="standard",
    )


def _make_report(results: list[FillResult] | None = None) -> FillReport:
    if results is None:
        results = [
            _make_result("success", "First Name"),
            _make_result("failed", "Last Name"),
            _make_result("manual_attention", "Resume"),
            _make_result("skipped", "Gender"),
            _make_result("unmatched", "Custom Q"),
            _make_result("learned", "Salary"),
        ]
    return FillReport(
        job_url="https://www.linkedin.com/jobs/view/123/",
        job_title="Software Engineer",
        timestamp="2024-01-15T12:00:00+00:00",
        config_path="/home/user/config.json",
        results=results,
    )


# ---------------------------------------------------------------------------
# generate_report
# ---------------------------------------------------------------------------

class TestGenerateReport:
    def test_creates_report_with_iso_timestamp(self) -> None:
        results = [_make_result()]
        report = generate_report(
            job_url="https://example.com/job/1",
            job_title="Engineer",
            config_path="/tmp/config.json",
            results=results,
        )
        assert report.job_url == "https://example.com/job/1"
        assert report.job_title == "Engineer"
        assert report.config_path == "/tmp/config.json"
        assert report.results == results
        # ISO 8601 UTC timestamp should contain a 'T' and timezone info
        assert "T" in report.timestamp
        assert "+" in report.timestamp or "Z" in report.timestamp

    def test_empty_results(self) -> None:
        report = generate_report("url", "title", "cfg", [])
        assert report.results == []
        assert len(report.succeeded) == 0


# ---------------------------------------------------------------------------
# serialize_report / deserialize_report round-trip
# ---------------------------------------------------------------------------

class TestSerializeDeserialize:
    def test_round_trip_preserves_all_fields(self) -> None:
        original = _make_report()
        json_str = serialize_report(original)
        restored = deserialize_report(json_str)

        assert restored.job_url == original.job_url
        assert restored.job_title == original.job_title
        assert restored.timestamp == original.timestamp
        assert restored.config_path == original.config_path
        assert len(restored.results) == len(original.results)
        for orig, rest in zip(original.results, restored.results):
            assert rest.field_name == orig.field_name
            assert rest.status == orig.status
            assert rest.value_intended == orig.value_intended
            assert rest.value_actual == orig.value_actual
            assert rest.ref_used == orig.ref_used
            assert rest.error == orig.error
            assert rest.attempts == orig.attempts
            assert rest.source == orig.source

    def test_round_trip_empty_results(self) -> None:
        original = _make_report(results=[])
        restored = deserialize_report(serialize_report(original))
        assert restored.results == []

    def test_serialize_produces_valid_json(self) -> None:
        report = _make_report()
        data = json.loads(serialize_report(report))
        assert "job_url" in data
        assert "results" in data
        assert isinstance(data["results"], list)


# ---------------------------------------------------------------------------
# export_report_json
# ---------------------------------------------------------------------------

class TestExportReportJson:
    def test_writes_json_file(self, tmp_path: Path) -> None:
        report = _make_report()
        out = tmp_path / "data" / "fill_reports" / "123_report.json"
        export_report_json(report, out)

        assert out.exists()
        data = json.loads(out.read_text(encoding="utf-8"))
        assert data["job_url"] == report.job_url
        assert len(data["results"]) == len(report.results)

    def test_creates_parent_directories(self, tmp_path: Path) -> None:
        report = _make_report(results=[])
        nested = tmp_path / "a" / "b" / "c" / "report.json"
        export_report_json(report, nested)
        assert nested.exists()


# ---------------------------------------------------------------------------
# print_report
# ---------------------------------------------------------------------------

class TestPrintReport:
    def test_prints_summary(self, capsys) -> None:
        report = _make_report()
        print_report(report)
        captured = capsys.readouterr().out

        assert "Fill Report" in captured
        assert "Software Engineer" in captured
        assert "Total: 6" in captured
        assert "Success: 1" in captured
        assert "Failed: 1" in captured
        assert "Manual: 1" in captured
        assert "Skipped: 1" in captured
        assert "Unmatched: 1" in captured
        assert "Learned: 1" in captured

    def test_prints_failed_details(self, capsys) -> None:
        results = [
            FillResult(
                field_name="Phone",
                status="failed",
                value_intended="555",
                error="timeout",
                attempts=3,
            ),
        ]
        report = _make_report(results=results)
        print_report(report)
        captured = capsys.readouterr().out
        assert "FAILED FIELDS" in captured
        assert "Phone" in captured
        assert "timeout" in captured

    def test_prints_manual_attention_details(self, capsys) -> None:
        results = [
            FillResult(
                field_name="Resume",
                status="manual_attention",
                value_intended="resume.pdf",
                error="file upload requires manual intervention",
            ),
        ]
        report = _make_report(results=results)
        print_report(report)
        captured = capsys.readouterr().out
        assert "MANUAL ATTENTION" in captured
        assert "Resume" in captured

    def test_prints_unmatched_details(self, capsys) -> None:
        results = [
            FillResult(
                field_name="Custom Q",
                status="unmatched",
                value_intended="",
            ),
        ]
        report = _make_report(results=results)
        print_report(report)
        captured = capsys.readouterr().out
        assert "UNMATCHED FIELDS" in captured
        assert "Custom Q" in captured


# ---------------------------------------------------------------------------
# print_batch_summary
# ---------------------------------------------------------------------------

class TestPrintBatchSummary:
    def test_prints_batch_overview(self, capsys) -> None:
        reports = [
            _make_report(results=[_make_result("success")]),
            _make_report(results=[_make_result("failed")]),
        ]
        summary = BatchSummary(
            total_jobs=2,
            succeeded_jobs=1,
            failed_jobs=1,
            skipped_jobs=0,
            reports=reports,
        )
        print_batch_summary(summary)
        captured = capsys.readouterr().out

        assert "Batch Summary" in captured
        assert "Total: 2" in captured
        assert "Succeeded: 1" in captured
        assert "Failed: 1" in captured
        assert "Software Engineer" in captured

    def test_empty_batch(self, capsys) -> None:
        summary = BatchSummary(
            total_jobs=0,
            succeeded_jobs=0,
            failed_jobs=0,
            skipped_jobs=0,
            reports=[],
        )
        print_batch_summary(summary)
        captured = capsys.readouterr().out
        assert "Total: 0" in captured
