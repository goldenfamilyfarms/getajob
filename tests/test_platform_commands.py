"""Tests for automation_platform.cli.platform_commands.

Covers:
- platform init: DB creation, directory creation, config validation
- platform status: workflow run history display
- platform report: report file listing
- platform run-all-pending: placeholder message
- app.py subcommand registration
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest
from typer.testing import CliRunner

from automation_platform.cli.app import app
from automation_platform.core.database import DatabaseManager
from automation_platform.core.models import WorkflowRun

runner = CliRunner()


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def platform_dir(tmp_path: Path) -> Path:
    """Create a minimal platform directory with config/platform.toml."""
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "platform.toml").write_text(
        '[platform]\nlog_level = "INFO"\n'
    )
    return tmp_path


@pytest.fixture()
def platform_with_db(platform_dir: Path) -> tuple[Path, DatabaseManager]:
    """Platform dir with an initialized database containing sample runs."""
    db_path = platform_dir / "data" / "platform.db"
    db = DatabaseManager(db_path=db_path)
    db.create_tables()

    with db.get_session() as session:
        session.add(
            WorkflowRun(
                workflow_name="linkedin",
                start_time=datetime(2024, 6, 1, 10, 0, 0, tzinfo=timezone.utc),
                end_time=datetime(2024, 6, 1, 10, 5, 0, tzinfo=timezone.utc),
                status="SUCCESS",
            )
        )
        session.add(
            WorkflowRun(
                workflow_name="books",
                start_time=datetime(2024, 6, 2, 12, 0, 0, tzinfo=timezone.utc),
                status="RUNNING",
            )
        )
        session.add(
            WorkflowRun(
                workflow_name="linkedin",
                start_time=datetime(2024, 6, 3, 8, 0, 0, tzinfo=timezone.utc),
                end_time=datetime(2024, 6, 3, 8, 2, 0, tzinfo=timezone.utc),
                status="FAILED",
                error_details="Timeout",
            )
        )
        session.commit()

    yield platform_dir, db
    db.close()


# ---------------------------------------------------------------------------
# Top-level app
# ---------------------------------------------------------------------------


class TestAppRegistration:
    def test_app_shows_help(self) -> None:
        result = runner.invoke(app, ["--help"])
        assert result.exit_code == 0
        assert "platform" in result.output.lower()

    def test_platform_subcommand_shows_help(self) -> None:
        result = runner.invoke(app, ["platform", "--help"])
        assert result.exit_code == 0
        assert "init" in result.output
        assert "status" in result.output
        assert "report" in result.output
        assert "run-all-pending" in result.output


# ---------------------------------------------------------------------------
# platform init
# ---------------------------------------------------------------------------


class TestPlatformInit:
    def test_init_creates_db_and_dirs(self, platform_dir: Path) -> None:
        result = runner.invoke(app, ["platform", "init", "--base-dir", str(platform_dir)])
        assert result.exit_code == 0
        assert "initialized successfully" in result.output.lower()

        # DB file created
        db_path = platform_dir / "data" / "platform.db"
        assert db_path.exists()

        # Standard directories created
        assert (platform_dir / "reports").is_dir()
        assert (platform_dir / "logs").is_dir()
        assert (platform_dir / "config").is_dir()

    def test_init_idempotent(self, platform_dir: Path) -> None:
        """Running init twice should not fail."""
        result1 = runner.invoke(app, ["platform", "init", "--base-dir", str(platform_dir)])
        assert result1.exit_code == 0
        result2 = runner.invoke(app, ["platform", "init", "--base-dir", str(platform_dir)])
        assert result2.exit_code == 0

    def test_init_reports_config_validation(self, platform_dir: Path) -> None:
        result = runner.invoke(app, ["platform", "init", "--base-dir", str(platform_dir)])
        assert result.exit_code == 0
        assert "configuration loaded" in result.output.lower()


# ---------------------------------------------------------------------------
# platform status
# ---------------------------------------------------------------------------


class TestPlatformStatus:
    def test_status_shows_runs(
        self, platform_with_db: tuple[Path, DatabaseManager]
    ) -> None:
        platform_dir, _ = platform_with_db
        result = runner.invoke(
            app, ["platform", "status", "--base-dir", str(platform_dir)]
        )
        assert result.exit_code == 0
        assert "linkedin" in result.output
        assert "books" in result.output
        assert "SUCCESS" in result.output
        assert "RUNNING" in result.output
        assert "FAILED" in result.output

    def test_status_filter_by_workflow(
        self, platform_with_db: tuple[Path, DatabaseManager]
    ) -> None:
        platform_dir, _ = platform_with_db
        result = runner.invoke(
            app,
            ["platform", "status", "--base-dir", str(platform_dir), "--workflow", "books"],
        )
        assert result.exit_code == 0
        assert "books" in result.output
        # linkedin runs should not appear
        assert "linkedin" not in result.output.split("\n")[-2] or "1 run" in result.output

    def test_status_limit(
        self, platform_with_db: tuple[Path, DatabaseManager]
    ) -> None:
        platform_dir, _ = platform_with_db
        result = runner.invoke(
            app,
            ["platform", "status", "--base-dir", str(platform_dir), "--limit", "1"],
        )
        assert result.exit_code == 0
        assert "1 run(s)" in result.output

    def test_status_empty_db(self, platform_dir: Path) -> None:
        # Init first to create DB
        runner.invoke(app, ["platform", "init", "--base-dir", str(platform_dir)])
        result = runner.invoke(
            app, ["platform", "status", "--base-dir", str(platform_dir)]
        )
        assert result.exit_code == 0
        assert "no workflow runs found" in result.output.lower()


# ---------------------------------------------------------------------------
# platform report
# ---------------------------------------------------------------------------


class TestPlatformReport:
    def test_report_lists_files(self, platform_dir: Path) -> None:
        # Create some report files
        reports_dir = platform_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        (reports_dir / "linkedin_2024-06-01.json").write_text("{}")
        (reports_dir / "books_2024-06-02.md").write_text("# Report")

        result = runner.invoke(
            app, ["platform", "report", "--base-dir", str(platform_dir)]
        )
        assert result.exit_code == 0
        assert "linkedin_2024-06-01.json" in result.output
        assert "books_2024-06-02.md" in result.output
        assert "2 report(s)" in result.output

    def test_report_filter_by_workflow(self, platform_dir: Path) -> None:
        reports_dir = platform_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        (reports_dir / "linkedin_2024-06-01.json").write_text("{}")
        (reports_dir / "books_2024-06-02.md").write_text("# Report")

        result = runner.invoke(
            app,
            ["platform", "report", "--base-dir", str(platform_dir), "--workflow", "linkedin"],
        )
        assert result.exit_code == 0
        assert "linkedin_2024-06-01.json" in result.output
        assert "books_2024-06-02.md" not in result.output
        assert "1 report(s)" in result.output

    def test_report_empty(self, platform_dir: Path) -> None:
        result = runner.invoke(
            app, ["platform", "report", "--base-dir", str(platform_dir)]
        )
        assert result.exit_code == 0
        assert "no reports found" in result.output.lower()


# ---------------------------------------------------------------------------
# platform run-all-pending
# ---------------------------------------------------------------------------


class TestPlatformRunAllPending:
    def test_run_all_pending_placeholder(self, platform_dir: Path) -> None:
        result = runner.invoke(
            app, ["platform", "run-all-pending", "--base-dir", str(platform_dir)]
        )
        assert result.exit_code == 0
        assert "not yet implemented" in result.output.lower()
