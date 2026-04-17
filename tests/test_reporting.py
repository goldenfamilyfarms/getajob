"""Unit tests for automation_platform.core.reporting.

Validates: Requirements 6.1, 6.2, 6.3, 6.5
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from automation_platform.core.reporting import ReportEngine


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def reports_dir(tmp_path: Path) -> Path:
    """Temporary reports directory."""
    d = tmp_path / "reports"
    d.mkdir()
    return d


@pytest.fixture()
def engine(reports_dir: Path) -> ReportEngine:
    """ReportEngine rooted at a temporary directory."""
    return ReportEngine(reports_dir=reports_dir)


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


class TestConstruction:
    def test_reports_dir_created_if_missing(self, tmp_path: Path) -> None:
        target = tmp_path / "new_reports"
        assert not target.exists()
        eng = ReportEngine(reports_dir=target)
        assert eng.reports_dir.is_dir()

    def test_reports_dir_from_storage_manager(self, tmp_path: Path) -> None:
        mock_storage = MagicMock()
        mock_storage.reports_dir.return_value = tmp_path / "storage_reports"
        (tmp_path / "storage_reports").mkdir()
        eng = ReportEngine(storage=mock_storage)
        assert eng.reports_dir == (tmp_path / "storage_reports").resolve()

    def test_default_reports_dir_fallback(self) -> None:
        eng = ReportEngine()
        assert eng.reports_dir == Path("reports").resolve()

    def test_custom_templates_merged(self, reports_dir: Path) -> None:
        eng = ReportEngine(
            reports_dir=reports_dir,
            templates={"custom": "# {title}\n{body}\n"},
        )
        result = eng.generate_markdown(
            {"title": "Test", "body": "Content"}, "custom"
        )
        assert result == "# Test\nContent\n"


# ---------------------------------------------------------------------------
# JSON export — Req 6.1
# ---------------------------------------------------------------------------


class TestExportJson:
    """Req 6.1 — JSON with consistent formatting, UTF-8, timestamped filenames."""

    def test_creates_json_file(self, engine: ReportEngine) -> None:
        path = engine.export_json({"key": "value"}, "linkedin")
        assert path.exists()
        assert path.suffix == ".json"

    def test_json_is_indented_utf8(self, engine: ReportEngine) -> None:
        data = {"name": "André", "emoji": "🚀"}
        path = engine.export_json(data, "test_wf")
        content = path.read_text(encoding="utf-8")
        parsed = json.loads(content)
        assert parsed == data
        # Indented means newlines in the output.
        assert "\n" in content
        # Non-ASCII preserved (ensure_ascii=False).
        assert "André" in content
        assert "🚀" in content

    def test_filename_contains_workflow_name(self, engine: ReportEngine) -> None:
        path = engine.export_json([], "daily_synthesis")
        assert "daily_synthesis" in path.name

    def test_filename_contains_label_when_provided(
        self, engine: ReportEngine
    ) -> None:
        path = engine.export_json({}, "linkedin", label="gaps")
        assert "linkedin_gaps_" in path.name

    def test_filename_no_label_when_empty(self, engine: ReportEngine) -> None:
        path = engine.export_json({}, "linkedin")
        # Should be linkedin_{timestamp}.json — no double underscore.
        parts = path.stem.split("_")
        assert parts[0] == "linkedin"
        # No empty segment between workflow name and timestamp.
        assert all(p for p in parts)

    def test_returns_absolute_path(self, engine: ReportEngine) -> None:
        path = engine.export_json({}, "wf")
        assert path.is_absolute()

    def test_round_trip_dict(self, engine: ReportEngine) -> None:
        """Req 6.4 preview — serialize then parse back produces equivalent data."""
        data = {"a": 1, "b": [2, 3], "c": {"nested": True}}
        path = engine.export_json(data, "roundtrip")
        loaded = json.loads(path.read_text(encoding="utf-8"))
        assert loaded == data

    def test_round_trip_list(self, engine: ReportEngine) -> None:
        data = [1, "two", None, True]
        path = engine.export_json(data, "roundtrip")
        loaded = json.loads(path.read_text(encoding="utf-8"))
        assert loaded == data

    def test_handles_non_serializable_with_default_str(
        self, engine: ReportEngine
    ) -> None:
        """datetime and Path objects should be serialized via str fallback."""
        from datetime import datetime, timezone

        data = {"ts": datetime(2024, 1, 1, tzinfo=timezone.utc), "p": Path("/tmp")}
        path = engine.export_json(data, "fallback")
        loaded = json.loads(path.read_text(encoding="utf-8"))
        assert "2024" in loaded["ts"]
        assert "tmp" in loaded["p"]


# ---------------------------------------------------------------------------
# Markdown generation — Req 6.2
# ---------------------------------------------------------------------------


class TestGenerateMarkdown:
    """Req 6.2 — markdown from structured data with configurable templates."""

    def test_default_template(self, engine: ReportEngine) -> None:
        md = engine.generate_markdown({"title": "Report", "body": "Content"})
        assert "# Report" in md
        assert "Content" in md

    def test_summary_template(self, engine: ReportEngine) -> None:
        md = engine.generate_markdown(
            {"title": "Daily", "summary": "Did stuff", "body": "Details"},
            template_name="summary",
        )
        assert "# Daily" in md
        assert "## Summary" in md
        assert "Did stuff" in md
        assert "## Details" in md

    def test_report_template(self, engine: ReportEngine) -> None:
        md = engine.generate_markdown(
            {"title": "Run", "workflow_name": "linkedin", "body": "Results"},
            template_name="report",
        )
        assert "**Workflow:** linkedin" in md
        assert "## Results" in md

    def test_timestamp_injected_automatically(self, engine: ReportEngine) -> None:
        md = engine.generate_markdown({"title": "T", "body": "B"})
        assert "UTC" in md

    def test_explicit_timestamp_preserved(self, engine: ReportEngine) -> None:
        md = engine.generate_markdown(
            {"title": "T", "body": "B", "timestamp": "2024-06-15"}
        )
        assert "2024-06-15" in md

    def test_unknown_template_raises(self, engine: ReportEngine) -> None:
        with pytest.raises(KeyError, match="Unknown template"):
            engine.generate_markdown({}, "nonexistent")

    def test_missing_placeholders_left_intact(self, engine: ReportEngine) -> None:
        """Unmatched placeholders should not raise — left as {key}."""
        md = engine.generate_markdown({"title": "T"})
        # {body} is unmatched — should appear literally.
        assert "{body}" in md


# ---------------------------------------------------------------------------
# Markdown export — Req 6.3
# ---------------------------------------------------------------------------


class TestExportMarkdown:
    """Req 6.3 — write markdown to reports/ with naming convention."""

    def test_creates_md_file(self, engine: ReportEngine) -> None:
        path = engine.export_markdown("# Hello", "linkedin")
        assert path.exists()
        assert path.suffix == ".md"

    def test_content_written_correctly(self, engine: ReportEngine) -> None:
        content = "# Report\n\nSome **bold** text."
        path = engine.export_markdown(content, "wf")
        assert path.read_text(encoding="utf-8") == content

    def test_filename_contains_workflow_and_label(
        self, engine: ReportEngine
    ) -> None:
        path = engine.export_markdown("x", "books", label="chapter1")
        assert "books_chapter1_" in path.name

    def test_returns_absolute_path(self, engine: ReportEngine) -> None:
        path = engine.export_markdown("x", "wf")
        assert path.is_absolute()


# ---------------------------------------------------------------------------
# File naming convention — Req 6.3
# ---------------------------------------------------------------------------


class TestFileNaming:
    """Verify {workflow}_{label}_{ts}.{ext} and {workflow}_{ts}.{ext}."""

    def test_json_naming_with_label(self, engine: ReportEngine) -> None:
        path = engine.export_json({}, "wf", label="lbl")
        # Pattern: wf_lbl_{timestamp}.json
        assert path.name.startswith("wf_lbl_")
        assert path.name.endswith(".json")

    def test_json_naming_without_label(self, engine: ReportEngine) -> None:
        path = engine.export_json({}, "wf")
        assert path.name.startswith("wf_")
        assert path.name.endswith(".json")
        # No double underscore from empty label.
        assert "__" not in path.name

    def test_md_naming_with_label(self, engine: ReportEngine) -> None:
        path = engine.export_markdown("x", "wf", label="lbl")
        assert path.name.startswith("wf_lbl_")
        assert path.name.endswith(".md")

    def test_md_naming_without_label(self, engine: ReportEngine) -> None:
        path = engine.export_markdown("x", "wf")
        assert path.name.startswith("wf_")
        assert "__" not in path.name


# ---------------------------------------------------------------------------
# Email delivery — Req 6.5
# ---------------------------------------------------------------------------


class TestSendReport:
    """Req 6.5 — optional email delivery via EmailService."""

    @pytest.mark.asyncio
    async def test_send_report_no_email_service(
        self, engine: ReportEngine, reports_dir: Path
    ) -> None:
        """When EmailService is not available, send_report logs a warning."""
        report = reports_dir / "test.json"
        report.write_text("{}")

        # Force _get_email_service to return None.
        engine._email_service = None
        with patch.object(engine, "_get_email_service", return_value=None):
            # Should not raise.
            await engine.send_report(report, ["a@b.com"], "Test")

    @pytest.mark.asyncio
    async def test_send_report_calls_email_service(
        self, engine: ReportEngine, reports_dir: Path
    ) -> None:
        """When EmailService is available, it should be called with correct args."""
        report = reports_dir / "test.json"
        report.write_text("{}")

        mock_service_instance = MagicMock()
        mock_service_instance.send.return_value = MagicMock(status="SUCCESS")
        mock_service_cls = MagicMock(return_value=mock_service_instance)

        with patch.object(engine, "_get_email_service", return_value=mock_service_cls):
            await engine.send_report(report, ["user@example.com"], "Report")

        mock_service_instance.send.assert_called_once()
        call_kwargs = mock_service_instance.send.call_args
        assert call_kwargs[1]["to"] == ["user@example.com"]
        assert call_kwargs[1]["subject"] == "Report"
        assert call_kwargs[1]["attachments"] == [report]

    @pytest.mark.asyncio
    async def test_send_report_raises_on_email_failure(
        self, engine: ReportEngine, reports_dir: Path
    ) -> None:
        """Email failures should propagate."""
        report = reports_dir / "test.json"
        report.write_text("{}")

        mock_service_instance = MagicMock()
        mock_service_instance.send.side_effect = ConnectionError("SMTP down")
        mock_service_cls = MagicMock(return_value=mock_service_instance)

        with patch.object(engine, "_get_email_service", return_value=mock_service_cls):
            with pytest.raises(ConnectionError, match="SMTP down"):
                await engine.send_report(report, ["a@b.com"], "Fail")
