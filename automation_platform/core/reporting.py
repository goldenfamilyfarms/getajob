"""Shared reporting: JSON export, markdown generation, email delivery.

Provides :class:`ReportEngine` for consistent report serialization,
markdown generation from structured data, and optional email delivery
via :class:`EmailService`.

File naming convention::

    {workflow_name}_{label}_{timestamp}.{ext}   (when label is provided)
    {workflow_name}_{timestamp}.{ext}            (when label is empty)

Reports are written to the ``reports/`` directory by default, configurable
via :class:`StorageManager` or an explicit ``reports_dir`` path.

Validates: Requirements 6.1, 6.2, 6.3, 6.5
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Default markdown templates
# ---------------------------------------------------------------------------

_DEFAULT_TEMPLATES: dict[str, str] = {
    "default": (
        "# {title}\n\n"
        "**Generated:** {timestamp}\n\n"
        "---\n\n"
        "{body}\n"
    ),
    "summary": (
        "# {title}\n\n"
        "**Date:** {timestamp}\n\n"
        "## Summary\n\n"
        "{summary}\n\n"
        "## Details\n\n"
        "{body}\n"
    ),
    "report": (
        "# {title}\n\n"
        "**Workflow:** {workflow_name}\n\n"
        "**Generated:** {timestamp}\n\n"
        "---\n\n"
        "## Results\n\n"
        "{body}\n"
    ),
}


# ---------------------------------------------------------------------------
# ReportEngine
# ---------------------------------------------------------------------------


class ReportEngine:
    """Shared reporting: JSON export, markdown generation, email delivery.

    Parameters
    ----------
    reports_dir:
        Directory where reports are written.  If *storage* is provided and
        *reports_dir* is ``None``, the storage manager's ``reports_dir()``
        is used.  Falls back to ``./reports`` when neither is supplied.
    storage:
        Optional :class:`StorageManager` for path resolution.
    templates:
        Optional dict of additional markdown templates keyed by name.
        Merged with (and overrides) the built-in defaults.
    """

    def __init__(
        self,
        reports_dir: Path | None = None,
        storage: Any | None = None,
        templates: dict[str, str] | None = None,
    ) -> None:
        if reports_dir is not None:
            self._reports_dir = Path(reports_dir)
        elif storage is not None:
            self._reports_dir = storage.reports_dir()
        else:
            self._reports_dir = Path("reports")

        self._reports_dir.mkdir(parents=True, exist_ok=True)

        # Merge user templates over defaults.
        self._templates: dict[str, str] = {**_DEFAULT_TEMPLATES}
        if templates:
            self._templates.update(templates)

        # Lazy-loaded EmailService (may not exist yet).
        self._email_service: Any | None = None

    # -- public properties --------------------------------------------------

    @property
    def reports_dir(self) -> Path:
        """Absolute path to the reports directory."""
        return self._reports_dir.resolve()

    # -- filename helpers ---------------------------------------------------

    @staticmethod
    def _timestamp_str() -> str:
        """UTC timestamp string safe for filenames."""
        return datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

    @staticmethod
    def _build_filename(
        workflow_name: str,
        ext: str,
        label: str = "",
        timestamp: str | None = None,
    ) -> str:
        """Build ``{workflow_name}_{label}_{ts}.{ext}`` or ``{workflow_name}_{ts}.{ext}``."""
        ts = timestamp or ReportEngine._timestamp_str()
        if label:
            return f"{workflow_name}_{label}_{ts}.{ext}"
        return f"{workflow_name}_{ts}.{ext}"

    # -- JSON export — Req 6.1 ---------------------------------------------

    def export_json(
        self,
        data: Any,
        workflow_name: str,
        label: str = "",
    ) -> Path:
        """Serialize *data* to a JSON file in the reports directory.

        Parameters
        ----------
        data:
            Any JSON-serializable object.
        workflow_name:
            Workflow that produced the data (used in filename).
        label:
            Optional label inserted into the filename.

        Returns
        -------
        Path
            Absolute path to the written JSON file.
        """
        filename = self._build_filename(workflow_name, "json", label)
        dest = self._reports_dir / filename

        with open(dest, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False, default=str)

        logger.info("Exported JSON report: %s", dest)
        return dest.resolve()

    # -- Markdown generation — Req 6.2 -------------------------------------

    def generate_markdown(self, data: dict, template_name: str = "default") -> str:
        """Generate markdown from *data* using a named template.

        Template placeholders are filled via ``str.format_map``.  Any key
        present in *data* that matches a ``{placeholder}`` in the template
        is substituted.  Missing keys are left as-is.

        A ``timestamp`` key is injected automatically if not present in
        *data*.

        Parameters
        ----------
        data:
            Dict of values to interpolate into the template.
        template_name:
            Name of the template to use (must exist in built-in or
            user-supplied templates).

        Returns
        -------
        str
            Rendered markdown string.

        Raises
        ------
        KeyError
            If *template_name* is not found.
        """
        if template_name not in self._templates:
            raise KeyError(
                f"Unknown template '{template_name}'. "
                f"Available: {sorted(self._templates)}"
            )

        template = self._templates[template_name]

        # Inject timestamp if not provided.
        render_data = dict(data)
        if "timestamp" not in render_data:
            render_data["timestamp"] = datetime.now(timezone.utc).strftime(
                "%Y-%m-%d %H:%M:%S UTC"
            )

        # Safe format: leave unmatched placeholders alone.
        class _SafeDict(dict):  # noqa: D106
            def __missing__(self, key: str) -> str:
                return f"{{{key}}}"

        return template.format_map(_SafeDict(render_data))

    # -- Markdown export — Req 6.3 -----------------------------------------

    def export_markdown(
        self,
        content: str,
        workflow_name: str,
        label: str = "",
    ) -> Path:
        """Write markdown *content* to a file in the reports directory.

        Parameters
        ----------
        content:
            Rendered markdown string.
        workflow_name:
            Workflow that produced the content (used in filename).
        label:
            Optional label inserted into the filename.

        Returns
        -------
        Path
            Absolute path to the written markdown file.
        """
        filename = self._build_filename(workflow_name, "md", label)
        dest = self._reports_dir / filename

        dest.write_text(content, encoding="utf-8")

        logger.info("Exported Markdown report: %s", dest)
        return dest.resolve()

    # -- Email delivery — Req 6.5 ------------------------------------------

    def _get_email_service(self) -> Any:
        """Lazy-load EmailService, returning ``None`` if unavailable."""
        if self._email_service is not None:
            return self._email_service

        try:
            from automation_platform.core.email import EmailService  # noqa: F811

            self._email_service = EmailService
            return self._email_service
        except ImportError:
            logger.debug("EmailService not available — email delivery disabled.")
            return None

    async def send_report(
        self,
        report_path: Path,
        recipients: list[str],
        subject: str,
    ) -> None:
        """Email a report file to *recipients* via :class:`EmailService`.

        This is a no-op (with a warning log) if the ``EmailService`` module
        is not installed.

        Parameters
        ----------
        report_path:
            Path to the report file to attach.
        recipients:
            List of email addresses.
        subject:
            Email subject line.
        """
        email_cls = self._get_email_service()
        if email_cls is None:
            logger.warning(
                "Cannot send report — EmailService is not available. "
                "Report saved at: %s",
                report_path,
            )
            return

        try:
            service = email_cls()
            body = f"Please find the attached report: {report_path.name}"
            result = service.send(
                to=recipients,
                subject=subject,
                body=body,
                attachments=[report_path],
            )
            logger.info(
                "Report email sent to %s — status: %s",
                recipients,
                result.status if hasattr(result, "status") else result,
            )
        except Exception:
            logger.exception(
                "Failed to send report email to %s for %s",
                recipients,
                report_path,
            )
            raise
