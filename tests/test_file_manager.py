"""Unit tests for automation_platform.core.file_manager.

Validates: Requirements 14.1, 14.2, 14.3, 14.4
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from automation_platform.core.file_manager import FileManager, FileManagerError


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def fm() -> FileManager:
    """A fresh FileManager instance."""
    return FileManager()


@pytest.fixture()
def sample_file(tmp_path: Path) -> Path:
    """Create a small temporary file and return its path."""
    f = tmp_path / "report.json"
    f.write_text('{"status": "ok"}')
    return f


@pytest.fixture()
def old_file(tmp_path: Path) -> Path:
    """Create a temporary file for 'old artifact' tests."""
    f = tmp_path / "old_report.json"
    f.write_text("old data")
    return f


# ---------------------------------------------------------------------------
# Registration — Req 14.1, 14.4
# ---------------------------------------------------------------------------


class TestRegister:
    """Req 14.1 — register artifacts with metadata.
    Req 14.4 — verify file exists at specified path on registration.
    """

    def test_register_stores_metadata(
        self, fm: FileManager, sample_file: Path
    ) -> None:
        fm.register("linkedin", "report", sample_file)
        artifacts = fm.list_artifacts()
        assert len(artifacts) == 1
        entry = artifacts[0]
        assert entry["workflow_name"] == "linkedin"
        assert entry["artifact_type"] == "report"
        assert entry["file_path"] == str(sample_file.resolve())
        assert isinstance(entry["created_at"], datetime)
        assert entry["size"] == sample_file.stat().st_size
        assert entry["permanent"] is False
        assert entry["referenced_by"] == set()

    def test_register_nonexistent_file_raises(self, fm: FileManager) -> None:
        with pytest.raises(FileManagerError, match="does not exist"):
            fm.register("linkedin", "report", Path("/no/such/file.txt"))

    def test_register_directory_raises(
        self, fm: FileManager, tmp_path: Path
    ) -> None:
        with pytest.raises(FileManagerError, match="does not exist"):
            fm.register("linkedin", "report", tmp_path)

    def test_register_multiple_artifacts(
        self, fm: FileManager, tmp_path: Path
    ) -> None:
        f1 = tmp_path / "a.txt"
        f2 = tmp_path / "b.txt"
        f1.write_text("aaa")
        f2.write_text("bbb")
        fm.register("wf1", "log", f1)
        fm.register("wf2", "report", f2)
        assert len(fm.list_artifacts()) == 2

    def test_register_records_correct_size(
        self, fm: FileManager, tmp_path: Path
    ) -> None:
        f = tmp_path / "sized.bin"
        f.write_bytes(b"\x00" * 1024)
        fm.register("wf", "binary", f)
        assert fm.list_artifacts()[0]["size"] == 1024


# ---------------------------------------------------------------------------
# List artifacts — Req 14.1
# ---------------------------------------------------------------------------


class TestListArtifacts:
    def test_list_empty(self, fm: FileManager) -> None:
        assert fm.list_artifacts() == []

    def test_list_all(self, fm: FileManager, tmp_path: Path) -> None:
        for name in ("a.txt", "b.txt"):
            f = tmp_path / name
            f.write_text("x")
            fm.register("wf", "log", f)
        assert len(fm.list_artifacts()) == 2

    def test_filter_by_workflow(self, fm: FileManager, tmp_path: Path) -> None:
        f1 = tmp_path / "a.txt"
        f2 = tmp_path / "b.txt"
        f1.write_text("x")
        f2.write_text("y")
        fm.register("linkedin", "report", f1)
        fm.register("books", "manifest", f2)

        linkedin_only = fm.list_artifacts(workflow_name="linkedin")
        assert len(linkedin_only) == 1
        assert linkedin_only[0]["workflow_name"] == "linkedin"

    def test_filter_nonexistent_workflow(
        self, fm: FileManager, sample_file: Path
    ) -> None:
        fm.register("linkedin", "report", sample_file)
        assert fm.list_artifacts(workflow_name="nonexistent") == []


# ---------------------------------------------------------------------------
# Cleanup — Req 14.2
# ---------------------------------------------------------------------------


class TestCleanup:
    """Req 14.2 — cleanup removes temporary artifacts older than retention."""

    def test_cleanup_removes_old_artifacts(
        self, fm: FileManager, old_file: Path
    ) -> None:
        fm.register("wf", "temp", old_file)
        # Backdate the artifact to 31 days ago
        fm._registry[0]["created_at"] = datetime.now(timezone.utc) - timedelta(
            days=31
        )
        deleted = fm.cleanup(max_age_days=30)
        assert deleted == 1
        assert not old_file.exists()
        assert fm.list_artifacts() == []

    def test_cleanup_keeps_recent_artifacts(
        self, fm: FileManager, sample_file: Path
    ) -> None:
        fm.register("wf", "report", sample_file)
        deleted = fm.cleanup(max_age_days=30)
        assert deleted == 0
        assert sample_file.exists()
        assert len(fm.list_artifacts()) == 1

    def test_cleanup_returns_count(
        self, fm: FileManager, tmp_path: Path
    ) -> None:
        files = []
        for i in range(3):
            f = tmp_path / f"old_{i}.txt"
            f.write_text(f"data {i}")
            files.append(f)
            fm.register("wf", "temp", f)
            fm._registry[-1]["created_at"] = datetime.now(
                timezone.utc
            ) - timedelta(days=60)

        deleted = fm.cleanup(max_age_days=30)
        assert deleted == 3

    def test_cleanup_handles_already_deleted_file(
        self, fm: FileManager, old_file: Path
    ) -> None:
        fm.register("wf", "temp", old_file)
        fm._registry[0]["created_at"] = datetime.now(timezone.utc) - timedelta(
            days=31
        )
        old_file.unlink()  # Remove before cleanup
        deleted = fm.cleanup(max_age_days=30)
        assert deleted == 1  # Still counted as cleaned up


# ---------------------------------------------------------------------------
# Permanent artifacts — Req 14.3
# ---------------------------------------------------------------------------


class TestPermanentArtifacts:
    """Req 14.3 — prevent deletion of permanent artifacts."""

    def test_mark_permanent(
        self, fm: FileManager, sample_file: Path
    ) -> None:
        fm.register("wf", "report", sample_file)
        fm.mark_permanent(sample_file)
        assert fm.list_artifacts()[0]["permanent"] is True

    def test_permanent_survives_cleanup(
        self, fm: FileManager, sample_file: Path
    ) -> None:
        fm.register("wf", "report", sample_file)
        fm.mark_permanent(sample_file)
        fm._registry[0]["created_at"] = datetime.now(timezone.utc) - timedelta(
            days=60
        )
        deleted = fm.cleanup(max_age_days=30)
        assert deleted == 0
        assert sample_file.exists()
        assert len(fm.list_artifacts()) == 1

    def test_permanent_deleted_when_exclude_permanent_false(
        self, fm: FileManager, sample_file: Path
    ) -> None:
        fm.register("wf", "report", sample_file)
        fm.mark_permanent(sample_file)
        fm._registry[0]["created_at"] = datetime.now(timezone.utc) - timedelta(
            days=60
        )
        deleted = fm.cleanup(max_age_days=30, exclude_permanent=False)
        assert deleted == 1
        assert not sample_file.exists()

    def test_mark_permanent_unregistered_raises(
        self, fm: FileManager
    ) -> None:
        with pytest.raises(FileManagerError, match="No registered artifact"):
            fm.mark_permanent(Path("/no/such/file.txt"))


# ---------------------------------------------------------------------------
# Referenced artifacts — Req 14.3
# ---------------------------------------------------------------------------


class TestReferencedArtifacts:
    """Req 14.3 — prevent deletion of artifacts referenced by other workflows."""

    def test_mark_referenced(
        self, fm: FileManager, sample_file: Path
    ) -> None:
        fm.register("wf1", "report", sample_file)
        fm.mark_referenced(sample_file, "wf2")
        entry = fm.list_artifacts()[0]
        assert "wf2" in entry["referenced_by"]

    def test_referenced_survives_cleanup(
        self, fm: FileManager, sample_file: Path
    ) -> None:
        fm.register("wf1", "data", sample_file)
        fm.mark_referenced(sample_file, "wf2")
        fm._registry[0]["created_at"] = datetime.now(timezone.utc) - timedelta(
            days=60
        )
        deleted = fm.cleanup(max_age_days=30)
        assert deleted == 0
        assert sample_file.exists()

    def test_multiple_references(
        self, fm: FileManager, sample_file: Path
    ) -> None:
        fm.register("wf1", "data", sample_file)
        fm.mark_referenced(sample_file, "wf2")
        fm.mark_referenced(sample_file, "wf3")
        entry = fm.list_artifacts()[0]
        assert entry["referenced_by"] == {"wf2", "wf3"}

    def test_mark_referenced_unregistered_raises(
        self, fm: FileManager
    ) -> None:
        with pytest.raises(FileManagerError, match="No registered artifact"):
            fm.mark_referenced(Path("/no/such/file.txt"), "wf2")
