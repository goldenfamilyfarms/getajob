"""Centralized storage path management.

Provides a single source of truth for all file paths so that workflows use
consistent directory structures and never hardcode paths.  Every returned
path is **absolute** (via :meth:`pathlib.Path.resolve`).

Directory layout managed by :class:`StorageManager`::

    {base_dir}/
    ├── data/{workflow_name}/input/
    ├── data/{workflow_name}/output/
    ├── reports/
    ├── logs/
    └── config/

Validates: Requirements 4.1–4.5
"""

from __future__ import annotations

from pathlib import Path


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class StorageError(Exception):
    """Raised when a storage path validation fails."""


# ---------------------------------------------------------------------------
# StorageManager
# ---------------------------------------------------------------------------


class StorageManager:
    """Centralized path resolver.  All returned paths are absolute.

    Parameters
    ----------
    base_dir:
        Root directory of the platform (where ``data/``, ``reports/``,
        ``logs/``, ``config/`` live).  Resolved to an absolute path on
        construction.
    """

    def __init__(self, base_dir: Path) -> None:
        self._base_dir = Path(base_dir).resolve()

    # -- public properties --------------------------------------------------

    @property
    def base_dir(self) -> Path:
        """Absolute root directory of the platform."""
        return self._base_dir

    # -- workflow data paths ------------------------------------------------

    def workflow_input(self, workflow_name: str) -> Path:
        """Return ``{base_dir}/data/{workflow_name}/input/``.

        Creates the directory if it does not exist.
        """
        self._validate_workflow_name(workflow_name)
        path = self._base_dir / "data" / workflow_name / "input"
        path.mkdir(parents=True, exist_ok=True)
        return path.resolve()

    def workflow_output(self, workflow_name: str) -> Path:
        """Return ``{base_dir}/data/{workflow_name}/output/``.

        Creates the directory if it does not exist.
        """
        self._validate_workflow_name(workflow_name)
        path = self._base_dir / "data" / workflow_name / "output"
        path.mkdir(parents=True, exist_ok=True)
        return path.resolve()

    # -- shared directories -------------------------------------------------

    def reports_dir(self) -> Path:
        """Return ``{base_dir}/reports/``.

        Creates the directory if it does not exist.
        """
        path = self._base_dir / "reports"
        path.mkdir(parents=True, exist_ok=True)
        return path.resolve()

    def logs_dir(self) -> Path:
        """Return ``{base_dir}/logs/``.

        Creates the directory if it does not exist.
        """
        path = self._base_dir / "logs"
        path.mkdir(parents=True, exist_ok=True)
        return path.resolve()

    def config_dir(self) -> Path:
        """Return ``{base_dir}/config/``.

        Creates the directory if it does not exist.
        """
        path = self._base_dir / "config"
        path.mkdir(parents=True, exist_ok=True)
        return path.resolve()

    # -- bulk directory creation --------------------------------------------

    def ensure_dirs(self, workflow_name: str) -> None:
        """Create all standard directories for *workflow_name*.

        Calls :meth:`workflow_input`, :meth:`workflow_output`,
        :meth:`reports_dir`, :meth:`logs_dir`, and :meth:`config_dir` to
        guarantee every expected directory exists.
        """
        self.workflow_input(workflow_name)
        self.workflow_output(workflow_name)
        self.reports_dir()
        self.logs_dir()
        self.config_dir()

    # -- path validation ----------------------------------------------------

    def validate_path(self, path: Path, workflow_name: str) -> None:
        """Raise :class:`StorageError` if *path* escapes the workflow directory.

        A path is considered valid only when its resolved absolute form is
        inside ``{base_dir}/data/{workflow_name}/``.

        Rejected cases:

        * Paths containing ``../`` that resolve outside the workflow dir.
        * Absolute paths that don't start with the workflow directory.
        * Symlinks whose target is outside the workflow directory.

        Parameters
        ----------
        path:
            The path to validate (may be relative or absolute).
        workflow_name:
            The workflow whose directory tree the path must stay within.

        Raises
        ------
        StorageError
            When the path escapes the designated workflow directory.
        """
        self._validate_workflow_name(workflow_name)
        workflow_dir = (self._base_dir / "data" / workflow_name).resolve()

        # Resolve the path relative to the workflow directory when it is
        # not absolute, so that ``../`` traversals are caught.
        if not path.is_absolute():
            resolved = (workflow_dir / path).resolve()
        else:
            resolved = path.resolve()

        # Check containment: resolved path must be the workflow dir itself
        # or a child of it.
        try:
            resolved.relative_to(workflow_dir)
        except ValueError:
            raise StorageError(
                f"Path '{path}' resolves to '{resolved}' which is outside "
                f"the designated workflow directory '{workflow_dir}'."
            )

        # If the path exists and is a symlink, verify the symlink target
        # also stays within the workflow directory.
        if path.is_symlink() or (path.is_absolute() and path.is_symlink()):
            link_target = path.resolve()
            try:
                link_target.relative_to(workflow_dir)
            except ValueError:
                raise StorageError(
                    f"Symlink '{path}' points to '{link_target}' which is "
                    f"outside the designated workflow directory '{workflow_dir}'."
                )

    # -- internal helpers ---------------------------------------------------

    @staticmethod
    def _validate_workflow_name(name: str) -> None:
        """Reject empty or path-traversal workflow names."""
        if not name or not name.strip():
            raise StorageError("Workflow name must not be empty.")
        # Prevent workflow names that are themselves traversal attempts.
        if "/" in name or "\\" in name or ".." in name:
            raise StorageError(
                f"Invalid workflow name '{name}': must not contain "
                f"'/', '\\', or '..'."
            )
