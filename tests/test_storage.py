"""Unit tests for automation_platform.core.storage.

Validates: Requirements 4.1–4.5
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from automation_platform.core.storage import StorageError, StorageManager


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def storage(tmp_path: Path) -> StorageManager:
    """StorageManager rooted at a temporary directory."""
    return StorageManager(base_dir=tmp_path)


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


class TestConstruction:
    def test_base_dir_is_absolute(self, tmp_path: Path) -> None:
        sm = StorageManager(base_dir=tmp_path)
        assert sm.base_dir.is_absolute()

    def test_relative_base_dir_resolved(self) -> None:
        sm = StorageManager(base_dir=Path("."))
        assert sm.base_dir.is_absolute()
        assert sm.base_dir == Path(".").resolve()


# ---------------------------------------------------------------------------
# Workflow data paths — Req 4.1
# ---------------------------------------------------------------------------


class TestWorkflowPaths:
    """Req 4.1 — data/{workflow_name}/input/ and output/ convention."""

    def test_workflow_input_path(self, storage: StorageManager, tmp_path: Path) -> None:
        result = storage.workflow_input("linkedin")
        assert result == (tmp_path / "data" / "linkedin" / "input").resolve()

    def test_workflow_output_path(self, storage: StorageManager, tmp_path: Path) -> None:
        result = storage.workflow_output("linkedin")
        assert result == (tmp_path / "data" / "linkedin" / "output").resolve()

    def test_workflow_input_creates_directory(self, storage: StorageManager) -> None:
        path = storage.workflow_input("books")
        assert path.is_dir()

    def test_workflow_output_creates_directory(self, storage: StorageManager) -> None:
        path = storage.workflow_output("books")
        assert path.is_dir()

    def test_returns_absolute_paths(self, storage: StorageManager) -> None:
        """Req 4.4 — all returned paths are absolute."""
        assert storage.workflow_input("wf").is_absolute()
        assert storage.workflow_output("wf").is_absolute()


# ---------------------------------------------------------------------------
# Shared directories — Req 4.2
# ---------------------------------------------------------------------------


class TestSharedDirectories:
    """Req 4.2 — reports/, logs/, config/ paths."""

    def test_reports_dir(self, storage: StorageManager, tmp_path: Path) -> None:
        result = storage.reports_dir()
        assert result == (tmp_path / "reports").resolve()
        assert result.is_dir()

    def test_logs_dir(self, storage: StorageManager, tmp_path: Path) -> None:
        result = storage.logs_dir()
        assert result == (tmp_path / "logs").resolve()
        assert result.is_dir()

    def test_config_dir(self, storage: StorageManager, tmp_path: Path) -> None:
        result = storage.config_dir()
        assert result == (tmp_path / "config").resolve()
        assert result.is_dir()

    def test_shared_dirs_are_absolute(self, storage: StorageManager) -> None:
        """Req 4.4 — absolute paths."""
        assert storage.reports_dir().is_absolute()
        assert storage.logs_dir().is_absolute()
        assert storage.config_dir().is_absolute()


# ---------------------------------------------------------------------------
# Directory creation on first access — Req 4.3
# ---------------------------------------------------------------------------


class TestDirectoryCreation:
    """Req 4.3 — directories created on first access."""

    def test_workflow_dirs_created_on_access(
        self, storage: StorageManager, tmp_path: Path
    ) -> None:
        # Directories should not exist before first access.
        data_dir = tmp_path / "data" / "new_wf"
        assert not data_dir.exists()

        storage.workflow_input("new_wf")
        assert (data_dir / "input").is_dir()

        storage.workflow_output("new_wf")
        assert (data_dir / "output").is_dir()

    def test_ensure_dirs_creates_all(
        self, storage: StorageManager, tmp_path: Path
    ) -> None:
        storage.ensure_dirs("full_wf")
        assert (tmp_path / "data" / "full_wf" / "input").is_dir()
        assert (tmp_path / "data" / "full_wf" / "output").is_dir()
        assert (tmp_path / "reports").is_dir()
        assert (tmp_path / "logs").is_dir()
        assert (tmp_path / "config").is_dir()

    def test_idempotent_creation(self, storage: StorageManager) -> None:
        """Calling twice should not raise."""
        storage.workflow_input("idem")
        storage.workflow_input("idem")  # no error


# ---------------------------------------------------------------------------
# Path validation — Req 4.5
# ---------------------------------------------------------------------------


class TestValidatePath:
    """Req 4.5 — prevent writing outside designated directories."""

    def test_valid_relative_path(self, storage: StorageManager) -> None:
        """A simple relative path inside the workflow dir should pass."""
        storage.validate_path(Path("input/file.txt"), "linkedin")

    def test_valid_nested_path(self, storage: StorageManager) -> None:
        storage.validate_path(Path("output/subdir/report.json"), "linkedin")

    def test_rejects_parent_traversal(self, storage: StorageManager) -> None:
        """Paths with ../ escaping the workflow dir must be rejected."""
        with pytest.raises(StorageError, match="outside"):
            storage.validate_path(Path("../other_wf/secret.txt"), "linkedin")

    def test_rejects_deep_traversal(self, storage: StorageManager) -> None:
        with pytest.raises(StorageError, match="outside"):
            storage.validate_path(Path("input/../../etc/passwd"), "linkedin")

    def test_rejects_absolute_path_outside(
        self, storage: StorageManager
    ) -> None:
        """Absolute paths not under the workflow dir must be rejected."""
        with pytest.raises(StorageError, match="outside"):
            storage.validate_path(Path("/etc/passwd"), "linkedin")

    def test_accepts_absolute_path_inside(
        self, storage: StorageManager, tmp_path: Path
    ) -> None:
        """Absolute paths inside the workflow dir should pass."""
        valid = tmp_path / "data" / "linkedin" / "input" / "resume.pdf"
        storage.validate_path(valid, "linkedin")

    @pytest.mark.skipif(
        os.name == "nt", reason="Symlinks require elevated privileges on Windows"
    )
    def test_rejects_symlink_outside(
        self, storage: StorageManager, tmp_path: Path
    ) -> None:
        """Symlinks pointing outside the workflow dir must be rejected."""
        # Create a target outside the workflow directory.
        outside = tmp_path / "outside_secret.txt"
        outside.write_text("secret")

        # Create the workflow directory and a symlink inside it.
        wf_dir = tmp_path / "data" / "linkedin"
        wf_dir.mkdir(parents=True, exist_ok=True)
        link = wf_dir / "evil_link"
        link.symlink_to(outside)

        with pytest.raises(StorageError, match="outside"):
            storage.validate_path(link, "linkedin")

    @pytest.mark.skipif(
        os.name == "nt", reason="Symlinks require elevated privileges on Windows"
    )
    def test_accepts_symlink_inside(
        self, storage: StorageManager, tmp_path: Path
    ) -> None:
        """Symlinks pointing inside the workflow dir should pass."""
        wf_dir = tmp_path / "data" / "linkedin" / "input"
        wf_dir.mkdir(parents=True, exist_ok=True)
        target = wf_dir / "real_file.txt"
        target.write_text("ok")
        link = wf_dir / "good_link"
        link.symlink_to(target)

        storage.validate_path(link, "linkedin")  # should not raise


# ---------------------------------------------------------------------------
# Workflow name validation
# ---------------------------------------------------------------------------


class TestWorkflowNameValidation:
    def test_empty_name_rejected(self, storage: StorageManager) -> None:
        with pytest.raises(StorageError, match="empty"):
            storage.workflow_input("")

    def test_whitespace_name_rejected(self, storage: StorageManager) -> None:
        with pytest.raises(StorageError, match="empty"):
            storage.workflow_input("   ")

    def test_traversal_name_rejected(self, storage: StorageManager) -> None:
        with pytest.raises(StorageError, match="Invalid workflow name"):
            storage.workflow_input("../evil")

    def test_slash_in_name_rejected(self, storage: StorageManager) -> None:
        with pytest.raises(StorageError, match="Invalid workflow name"):
            storage.workflow_input("a/b")

    def test_backslash_in_name_rejected(self, storage: StorageManager) -> None:
        with pytest.raises(StorageError, match="Invalid workflow name"):
            storage.workflow_input("a\\b")
