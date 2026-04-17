"""Learning Pipeline workflow DB models.

SQLAlchemy models for StudyUnit and StudyProgress.  Tracks study units
generated from processed books, chunks, NotebookLM outputs, and manual
notes, along with progress state transitions.

All models use SQLAlchemy 2.0 ``Mapped`` / ``mapped_column`` style,
inheriting from the shared ``Base`` in ``automation_platform.core.models``.

Validates: Requirements 32.4, 32.5
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from automation_platform.core.models import Base


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------


def _utcnow() -> datetime:
    """Return the current UTC datetime (timezone-aware)."""
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# StudyUnit — Req 32.4
# ---------------------------------------------------------------------------


class StudyUnit(Base):
    """A discrete learning item with progress tracking.

    Generated from processed book material, NotebookLM outputs, or
    manual notes.  Progress is tracked through a state machine with
    valid transitions enforced by the progress tracker.
    """

    __tablename__ = "study_unit"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source_type: Mapped[str] = mapped_column(String(64), nullable=False)
    source_id: Mapped[str] = mapped_column(String(256), nullable=False)
    unit_type: Mapped[str] = mapped_column(String(64), nullable=False)
    content_summary: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    progress_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unread"
    )

    # Relationship to progress history
    progress_entries: Mapped[list[StudyProgress]] = relationship(
        "StudyProgress",
        back_populates="study_unit",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index("ix_study_unit_source", "source_type", "source_id"),
        Index("ix_study_unit_status", "progress_status"),
    )


# ---------------------------------------------------------------------------
# StudyProgress — Req 32.5
# ---------------------------------------------------------------------------


class StudyProgress(Base):
    """Record of a study unit status transition.

    Each entry captures a single state change with the previous and new
    status plus a timestamp.
    """

    __tablename__ = "study_progress"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    study_unit_id: Mapped[int] = mapped_column(
        ForeignKey("study_unit.id"), nullable=False
    )
    from_status: Mapped[str] = mapped_column(String(32), nullable=False)
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(nullable=False, default=_utcnow)

    # Relationship back to study unit
    study_unit: Mapped[StudyUnit] = relationship(
        "StudyUnit", back_populates="progress_entries"
    )

    __table_args__ = (
        Index("ix_study_progress_unit_id", "study_unit_id"),
        Index("ix_study_progress_timestamp", "timestamp"),
    )
