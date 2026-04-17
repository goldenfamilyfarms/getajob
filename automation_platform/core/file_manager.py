"""Artifact registration, tracking, and cleanup.

Provides :class:`FileManager` — the shared file and artifact management
utility for organizing, tracking, and cleaning up generated files across
all workflows.

Each registered artifact carries metadata: workflow name, artifact type,
file path, creation timestamp, size in bytes, and flags for permanent /
referenced status.

Cleanup removes temporary artifacts older than a configurable retention
period, but skips artifacts marked permanent or referenced by other
workflows.

Validates: Requirements 14.1, 14.2, 14.3, 14.4
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class FileManagerError(Exception):
    """Raised when an artifact operation fails (missing file, cleanup error)."""


# ---------------------------------------------------------------------------
# FileManager
# ---------------------------------------------------------------------------


class FileManager:
    """Artifact registration, tracking, and cleanup.

    Maintains an in-memory registry of artifacts produced by workflows.
    Each entry stores:

    * ``workflow_name`` — the workflow that created the artifact
    * ``artifact_type`` — a free-form label (e.g. ``"report"``, ``"screenshot"``)
    * ``file_path`` — absolute string path to the file on disk
    * ``created_at`` — UTC datetime when the artifact was registered
    * ``size`` — file size in bytes at registration time
    * ``permanent`` — if ``True``, cleanup will never delete this artifact
    * ``referenced_by`` — set of workflow names that reference this artifact
    """

    def __init__(self) -> None:
        self._registry: list[dict] = []

    # -- public API ---------------------------------------------------------

    def register(
        self,
        workflow_name: str,
        artifact_type: str,
        path: Path,
    ) -> None:
        """Register a generated artifact with metadata.

        Parameters
        ----------
        workflow_name:
            The workflow that produced the artifact.
        artifact_type:
            A free-form label describing the artifact kind.
        path:
            Path to the file on disk.  Must point to an existing file.

        Raises
        ------
        FileManagerError
            If the file does not exist at *path*.
        """
        resolved = Path(path).resolve()

        if not resolved.is_file():
            raise FileManagerError(
                f"Cannot register artifact: file does not exist at '{resolved}'"
            )

        size = resolved.stat().st_size

        entry: dict = {
            "workflow_name": workflow_name,
            "artifact_type": artifact_type,
            "file_path": str(resolved),
            "created_at": datetime.now(timezone.utc),
            "size": size,
            "permanent": False,
            "referenced_by": set(),
        }

        self._registry.append(entry)
        logger.info(
            "Registered artifact: workflow=%s type=%s path=%s size=%d",
            workflow_name,
            artifact_type,
            resolved,
            size,
        )

    def cleanup(
        self,
        max_age_days: int = 30,
        exclude_permanent: bool = True,
    ) -> int:
        """Remove temporary artifacts older than *max_age_days*.

        Parameters
        ----------
        max_age_days:
            Artifacts older than this many days are eligible for deletion.
        exclude_permanent:
            When ``True`` (default), artifacts marked permanent are skipped.

        Returns
        -------
        int
            The number of files successfully deleted.
        """
        now = datetime.now(timezone.utc)
        deleted_count = 0
        surviving: list[dict] = []

        for entry in self._registry:
            age_days = (now - entry["created_at"]).total_seconds() / 86400

            if age_days <= max_age_days:
                surviving.append(entry)
                continue

            if exclude_permanent and entry["permanent"]:
                logger.debug(
                    "Skipping permanent artifact: %s", entry["file_path"]
                )
                surviving.append(entry)
                continue

            if entry["referenced_by"]:
                logger.debug(
                    "Skipping referenced artifact: %s (referenced by %s)",
                    entry["file_path"],
                    entry["referenced_by"],
                )
                surviving.append(entry)
                continue

            # Eligible for deletion
            file_path = Path(entry["file_path"])
            try:
                if file_path.is_file():
                    file_path.unlink()
                    logger.info("Deleted artifact: %s", file_path)
                else:
                    logger.warning(
                        "Artifact file already missing: %s", file_path
                    )
                deleted_count += 1
            except OSError as exc:
                logger.error(
                    "Failed to delete artifact %s: %s", file_path, exc
                )
                surviving.append(entry)

        self._registry = surviving
        logger.info("Cleanup complete: %d artifact(s) removed.", deleted_count)
        return deleted_count

    def list_artifacts(
        self,
        workflow_name: str | None = None,
    ) -> list[dict]:
        """Return registered artifacts, optionally filtered by workflow.

        Parameters
        ----------
        workflow_name:
            When provided, only artifacts from this workflow are returned.
            When ``None``, all artifacts are returned.

        Returns
        -------
        list[dict]
            A list of artifact metadata dicts.  Each dict contains:
            ``workflow_name``, ``artifact_type``, ``file_path``,
            ``created_at``, ``size``, ``permanent``, ``referenced_by``.
        """
        if workflow_name is None:
            return list(self._registry)

        return [
            entry
            for entry in self._registry
            if entry["workflow_name"] == workflow_name
        ]

    def mark_permanent(self, path: Path) -> None:
        """Mark an artifact as permanent (not deletable by cleanup).

        Parameters
        ----------
        path:
            Path to the artifact.  Must match a registered artifact.

        Raises
        ------
        FileManagerError
            If no artifact is registered at *path*.
        """
        resolved = str(Path(path).resolve())
        for entry in self._registry:
            if entry["file_path"] == resolved:
                entry["permanent"] = True
                logger.info("Marked artifact as permanent: %s", resolved)
                return

        raise FileManagerError(
            f"No registered artifact found at '{resolved}'"
        )

    def mark_referenced(self, path: Path, referencing_workflow: str) -> None:
        """Mark an artifact as referenced by another workflow.

        Referenced artifacts are protected from cleanup deletion.

        Parameters
        ----------
        path:
            Path to the artifact.  Must match a registered artifact.
        referencing_workflow:
            Name of the workflow that references this artifact.

        Raises
        ------
        FileManagerError
            If no artifact is registered at *path*.
        """
        resolved = str(Path(path).resolve())
        for entry in self._registry:
            if entry["file_path"] == resolved:
                entry["referenced_by"].add(referencing_workflow)
                logger.info(
                    "Marked artifact %s as referenced by %s",
                    resolved,
                    referencing_workflow,
                )
                return

        raise FileManagerError(
            f"No registered artifact found at '{resolved}'"
        )
