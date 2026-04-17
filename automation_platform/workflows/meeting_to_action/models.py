"""Meeting-to-Action workflow DB models.

SQLAlchemy models for Meeting and MeetingActionItem.  Tracks meeting
records and their extracted action items for downstream consumption
by weekly review and command center workflows.

All models use SQLAlchemy 2.0 ``Mapped`` / ``mapped_column`` style,
inheriting from the shared ``Base`` in ``automation_platform.core.models``.

Validates: Requirements 33.3, 33.4
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import Date, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

from automation_platform.core.models import Base


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------


def _utcnow() -> datetime:
    """Return the current UTC datetime (timezone-aware)."""
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Meeting — Req 33.3
# ---------------------------------------------------------------------------


class Meeting(Base):
    """Record of a meeting processed by the meeting-to-action workflow.

    Stores metadata about the meeting and its processing status.
    """

    __tablename__ = "meeting"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    meeting_date: Mapped[date] = mapped_column(Date, nullable=False)
    attendees: Mapped[list[str] | None] = mapped_column(
        JSON, nullable=True, default=None
    )
    meeting_type: Mapped[str] = mapped_column(
        String(64), nullable=False, default="general"
    )
    project: Mapped[str] = mapped_column(
        String(256), nullable=False, default=""
    )
    source_path: Mapped[str | None] = mapped_column(
        String(1024), nullable=True, default=None
    )
    processing_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PENDING"
    )
    created_at: Mapped[datetime] = mapped_column(
        nullable=False, default=_utcnow
    )

    # Relationship to action items
    action_items: Mapped[list[MeetingActionItem]] = relationship(
        "MeetingActionItem",
        back_populates="meeting",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index("ix_meeting_date", "meeting_date"),
        Index("ix_meeting_status", "processing_status"),
    )


# ---------------------------------------------------------------------------
# MeetingActionItem — Req 33.4
# ---------------------------------------------------------------------------


class MeetingActionItem(Base):
    """An action item extracted from a meeting.

    Stores the description, owner, deadline, status, and optional
    follow-up notes for each extracted action item.
    """

    __tablename__ = "meeting_action_item"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    meeting_id: Mapped[int] = mapped_column(
        ForeignKey("meeting.id", ondelete="CASCADE"), nullable=False
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    owner: Mapped[str] = mapped_column(
        String(256), nullable=False, default=""
    )
    deadline: Mapped[str] = mapped_column(
        String(64), nullable=False, default=""
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="open"
    )
    follow_up_notes: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    created_at: Mapped[datetime] = mapped_column(
        nullable=False, default=_utcnow
    )

    # Relationship back to meeting
    meeting: Mapped[Meeting] = relationship(
        "Meeting", back_populates="action_items"
    )

    __table_args__ = (
        Index("ix_meeting_action_item_meeting_id", "meeting_id"),
        Index("ix_meeting_action_item_status", "status"),
    )
