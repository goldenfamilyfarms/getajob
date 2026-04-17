"""Daily Synthesis workflow DB models.

SQLAlchemy models for DailySummaryRun and NormalizedActivity.  Tracks
daily synthesis runs and their normalized activity entries for
downstream consumption by weekly review and command center workflows.

All models use SQLAlchemy 2.0 ``Mapped`` / ``mapped_column`` style,
inheriting from the shared ``Base`` in ``automation_platform.core.models``.

Validates: Requirements 33.1, 33.2
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import Date, ForeignKey, Index, String, Text, UniqueConstraint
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
# DailySummaryRun — Req 33.1
# ---------------------------------------------------------------------------


class DailySummaryRun(Base):
    """Record of a single daily synthesis workflow execution.

    Each run targets a specific date and produces normalized activity
    entries plus summary artifacts.  The ``target_date`` column is unique
    to support upsert-by-date semantics (reruns update rather than
    duplicate).
    """

    __tablename__ = "daily_summary_run"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    target_date: Mapped[date] = mapped_column(
        Date, nullable=False, unique=True
    )
    run_timestamp: Mapped[datetime] = mapped_column(
        nullable=False, default=_utcnow
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="RUNNING"
    )
    adapters_used: Mapped[list[str] | None] = mapped_column(
        JSON, nullable=True, default=None
    )
    adapters_failed: Mapped[list[str] | None] = mapped_column(
        JSON, nullable=True, default=None
    )
    artifact_paths: Mapped[list[str] | None] = mapped_column(
        JSON, nullable=True, default=None
    )

    # Relationship to normalized activities
    activities: Mapped[list[NormalizedActivity]] = relationship(
        "NormalizedActivity",
        back_populates="run",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index("ix_daily_summary_run_status", "status"),
    )


# ---------------------------------------------------------------------------
# NormalizedActivity — Req 33.2
# ---------------------------------------------------------------------------


class NormalizedActivity(Base):
    """A normalized activity entry produced during a daily synthesis run.

    Stores the deduplicated, classified activity data ingested from
    source adapters.  The ``dedup_hash`` column is unique to prevent
    duplicate entries across reruns.
    """

    __tablename__ = "normalized_activity"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("daily_summary_run.id", ondelete="CASCADE"), nullable=False
    )
    source_adapter: Mapped[str] = mapped_column(String(64), nullable=False)
    activity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(nullable=False)
    topic: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    project: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    dedup_hash: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True
    )

    # Relationship back to run
    run: Mapped[DailySummaryRun] = relationship(
        "DailySummaryRun", back_populates="activities"
    )

    __table_args__ = (
        Index("ix_normalized_activity_run_id", "run_id"),
        Index("ix_normalized_activity_type", "activity_type"),
    )
