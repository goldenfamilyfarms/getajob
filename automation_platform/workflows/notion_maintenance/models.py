"""Notion Maintenance workflow DB models.

SQLAlchemy model for NotionMaintenanceRun.  Tracks maintenance runs
with mode (dry-run/live), issues detected, actions applied, and
summary report path.

All models use SQLAlchemy 2.0 ``Mapped`` / ``mapped_column`` style,
inheriting from the shared ``Base`` in ``automation_platform.core.models``.

Validates: Requirements 34.4
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Index, String
from sqlalchemy.orm import Mapped, mapped_column

from automation_platform.core.models import Base


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------


def _utcnow() -> datetime:
    """Return the current UTC datetime (timezone-aware)."""
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# NotionMaintenanceRun — Req 34.4
# ---------------------------------------------------------------------------


class NotionMaintenanceRun(Base):
    """Record of a Notion maintenance workflow execution.

    Tracks the mode (dry-run or live), number of issues detected,
    number of actions applied, and path to the summary report.
    """

    __tablename__ = "notion_maintenance_run"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    run_timestamp: Mapped[datetime] = mapped_column(
        nullable=False, default=_utcnow
    )
    mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default="dry_run"
    )
    issues_detected: Mapped[int] = mapped_column(nullable=False, default=0)
    actions_applied: Mapped[int] = mapped_column(nullable=False, default=0)
    summary_report_path: Mapped[str | None] = mapped_column(
        String(1024), nullable=True, default=None
    )

    __table_args__ = (
        Index("ix_notion_maintenance_run_mode", "mode"),
        Index("ix_notion_maintenance_run_timestamp", "run_timestamp"),
    )
