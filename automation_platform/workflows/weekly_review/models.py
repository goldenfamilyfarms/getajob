"""Weekly Review workflow DB models.

SQLAlchemy model for WeeklyReview.  Tracks weekly review runs and their
generated artifacts for downstream consumption by the command center.

All models use SQLAlchemy 2.0 ``Mapped`` / ``mapped_column`` style,
inheriting from the shared ``Base`` in ``automation_platform.core.models``.

Validates: Requirements 33.5
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from automation_platform.core.models import Base


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------


def _utcnow() -> datetime:
    """Return the current UTC datetime (timezone-aware)."""
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# WeeklyReview — Req 33.5
# ---------------------------------------------------------------------------


class WeeklyReview(Base):
    """Record of a single weekly review workflow execution.

    Each run targets a specific ISO week (e.g. ``"2024-W15"``) and
    produces summary artifacts.  The ``target_week`` column has a unique
    constraint to support upsert-by-week semantics (reruns update rather
    than duplicate).
    """

    __tablename__ = "weekly_review"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    target_week: Mapped[str] = mapped_column(
        String(16), nullable=False, unique=True
    )
    run_timestamp: Mapped[datetime] = mapped_column(
        nullable=False, default=_utcnow
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="RUNNING"
    )
    artifact_paths: Mapped[list[str] | None] = mapped_column(
        JSON, nullable=True, default=None
    )

    __table_args__ = (
        Index("ix_weekly_review_status", "status"),
    )
