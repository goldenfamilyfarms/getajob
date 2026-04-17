"""Command Center workflow DB models.

SQLAlchemy model for CommandCenterOutput.  Tracks generated command
center pages with target date, Notion page ID, and email status.

All models use SQLAlchemy 2.0 ``Mapped`` / ``mapped_column`` style,
inheriting from the shared ``Base`` in ``automation_platform.core.models``.

Validates: Requirements 34.5
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from automation_platform.core.models import Base


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------


def _utcnow() -> datetime:
    """Return the current UTC datetime (timezone-aware)."""
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# CommandCenterOutput — Req 34.5
# ---------------------------------------------------------------------------


class CommandCenterOutput(Base):
    """Record of a generated command center page.

    Each record targets a specific date and supports upsert-by-date
    semantics for regeneration throughout the day.
    """

    __tablename__ = "command_center_output"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    target_date: Mapped[date] = mapped_column(nullable=False, unique=True)
    generated_at: Mapped[datetime] = mapped_column(
        nullable=False, default=_utcnow
    )
    notion_page_id: Mapped[str | None] = mapped_column(
        String(256), nullable=True, default=None
    )
    email_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="not_sent"
    )

    __table_args__ = (
        Index("ix_command_center_output_date", "target_date"),
        Index("ix_command_center_output_email", "email_status"),
    )
