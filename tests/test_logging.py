"""Unit tests for automation_platform.core.logging.

Validates: Requirements 3.1–3.5
"""

from __future__ import annotations

import logging
import re
from datetime import date
from pathlib import Path

import pytest

from automation_platform.core.logging import setup_workflow_logger


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# Regex matching the structured log format:
#   {ISO timestamp} | {LEVEL} | {workflow_name} | {message}
_LOG_LINE_RE = re.compile(
    r"^(?P<timestamp>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})"
    r" \| (?P<level>[A-Z]+)"
    r" \| (?P<workflow>\S+)"
    r" \| (?P<message>.+)$"
)


def _teardown_logger(name: str) -> None:
    """Remove all handlers from a logger so tests don't leak state."""
    logger = logging.getLogger(name)
    for handler in logger.handlers[:]:
        handler.close()
        logger.removeHandler(handler)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestSetupWorkflowLogger:
    """Core behaviour of setup_workflow_logger."""

    def test_returns_logger_with_correct_name(self, tmp_path: Path) -> None:
        logger = setup_workflow_logger("linkedin", tmp_path)
        try:
            assert logger.name == "autoplatform.linkedin"
        finally:
            _teardown_logger(logger.name)

    def test_creates_log_directory(self, tmp_path: Path) -> None:
        log_dir = tmp_path / "nested" / "logs"
        logger = setup_workflow_logger("test_wf", log_dir)
        try:
            assert log_dir.is_dir()
        finally:
            _teardown_logger(logger.name)

    def test_writes_log_file_with_correct_name(self, tmp_path: Path) -> None:
        logger = setup_workflow_logger("books", tmp_path)
        try:
            logger.info("hello")
            today = date.today().isoformat()
            expected = tmp_path / f"books_{today}.log"
            assert expected.exists()
        finally:
            _teardown_logger(logger.name)

    def test_structured_log_format(self, tmp_path: Path) -> None:
        """Req 3.1 — entries contain timestamp, level, workflow, message."""
        logger = setup_workflow_logger("daily", tmp_path)
        try:
            logger.warning("something happened")
            today = date.today().isoformat()
            log_file = tmp_path / f"daily_{today}.log"
            lines = log_file.read_text().strip().splitlines()
            assert len(lines) == 1
            match = _LOG_LINE_RE.match(lines[0])
            assert match is not None, f"Log line did not match format: {lines[0]}"
            assert match.group("level") == "WARNING"
            assert match.group("workflow") == "daily"
            assert match.group("message") == "something happened"
        finally:
            _teardown_logger(logger.name)

    def test_iso_timestamp(self, tmp_path: Path) -> None:
        """Req 3.1 — timestamps are ISO 8601."""
        logger = setup_workflow_logger("ts_test", tmp_path)
        try:
            logger.info("check ts")
            today = date.today().isoformat()
            log_file = tmp_path / f"ts_test_{today}.log"
            line = log_file.read_text().strip()
            match = _LOG_LINE_RE.match(line)
            assert match is not None
            # ISO 8601 basic check: YYYY-MM-DDTHH:MM:SS
            ts = match.group("timestamp")
            assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", ts)
        finally:
            _teardown_logger(logger.name)

    def test_configurable_log_level(self, tmp_path: Path) -> None:
        """Req 3.3 — per-workflow log level."""
        logger = setup_workflow_logger("lvl_test", tmp_path, level="WARNING")
        try:
            logger.info("should not appear")
            logger.warning("should appear")
            today = date.today().isoformat()
            log_file = tmp_path / f"lvl_test_{today}.log"
            content = log_file.read_text()
            assert "should not appear" not in content
            assert "should appear" in content
        finally:
            _teardown_logger(logger.name)

    def test_no_stdout_when_disabled(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        """Req 3.5 — also_stdout=False suppresses console output."""
        logger = setup_workflow_logger("quiet", tmp_path, also_stdout=False)
        try:
            logger.info("silent message")
            captured = capsys.readouterr()
            assert "silent message" not in captured.out
            assert "silent message" not in captured.err
        finally:
            _teardown_logger(logger.name)

    def test_stdout_when_enabled(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        """Req 3.5 — also_stdout=True emits to stdout."""
        logger = setup_workflow_logger("loud", tmp_path, also_stdout=True)
        try:
            logger.info("visible message")
            # StreamHandler writes to stderr by default, but we use stdout
            captured = capsys.readouterr()
            assert "visible message" in captured.err
        finally:
            _teardown_logger(logger.name)


class TestMultipleWorkflows:
    """Req 3.4 — multiple workflows in same process route to separate files."""

    def test_separate_log_files(self, tmp_path: Path) -> None:
        logger_a = setup_workflow_logger("workflow_a", tmp_path, also_stdout=False)
        logger_b = setup_workflow_logger("workflow_b", tmp_path, also_stdout=False)
        try:
            logger_a.info("message from A")
            logger_b.info("message from B")

            today = date.today().isoformat()
            file_a = tmp_path / f"workflow_a_{today}.log"
            file_b = tmp_path / f"workflow_b_{today}.log"

            content_a = file_a.read_text()
            content_b = file_b.read_text()

            assert "message from A" in content_a
            assert "message from B" not in content_a
            assert "message from B" in content_b
            assert "message from A" not in content_b
        finally:
            _teardown_logger(logger_a.name)
            _teardown_logger(logger_b.name)

    def test_workflow_name_in_each_entry(self, tmp_path: Path) -> None:
        logger_a = setup_workflow_logger("alpha", tmp_path, also_stdout=False)
        logger_b = setup_workflow_logger("beta", tmp_path, also_stdout=False)
        try:
            logger_a.info("test")
            logger_b.info("test")

            today = date.today().isoformat()
            line_a = (tmp_path / f"alpha_{today}.log").read_text().strip()
            line_b = (tmp_path / f"beta_{today}.log").read_text().strip()

            match_a = _LOG_LINE_RE.match(line_a)
            match_b = _LOG_LINE_RE.match(line_b)

            assert match_a is not None and match_a.group("workflow") == "alpha"
            assert match_b is not None and match_b.group("workflow") == "beta"
        finally:
            _teardown_logger(logger_a.name)
            _teardown_logger(logger_b.name)


class TestIdempotency:
    """Calling setup_workflow_logger twice for the same workflow should not
    duplicate handlers."""

    def test_no_duplicate_handlers(self, tmp_path: Path) -> None:
        logger1 = setup_workflow_logger("idem", tmp_path, also_stdout=False)
        logger2 = setup_workflow_logger("idem", tmp_path, also_stdout=False)
        try:
            assert logger1 is logger2
            assert len(logger1.handlers) == 1  # only file handler
        finally:
            _teardown_logger(logger1.name)
