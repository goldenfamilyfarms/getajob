"""Interview Prep workflow DB models.

SQLAlchemy model for InterviewPrep.  Tracks generated interview
preparation artifacts linked to job records.

All models use SQLAlchemy 2.0 ``Mapped`` / ``mapped_column`` style,
inheriting from the shared ``Base`` in ``automation_platform.core.models``.

Validates: Requirements 34.2
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from automation_platform.core.models import Base


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------


def _utcnow() -> datetime:
    """Return the current UTC datetime (timezone-aware)."""
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# InterviewPrep — Req 34.2
# ---------------------------------------------------------------------------


class InterviewPrep(Base):
    """Record of a generated interview preparation artifact.

    Each record links to a Job via ``job_id`` and tracks the artifact
    type, generation timestamp, file path, and Notion sync status.
    """

    __tablename__ = "interview_prep"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(
        ForeignKey("job.id"), nullable=False
    )
    artifact_type: Mapped[str] = mapped_column(String(64), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(
        nullable=False, default=_utcnow
    )
    file_path: Mapped[str | None] = mapped_column(
        String(1024), nullable=True, default=None
    )
    notion_sync_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )

    __table_args__ = (
        Index("ix_interview_prep_job_id", "job_id"),
        Index("ix_interview_prep_artifact_type", "artifact_type"),
        Index("ix_interview_prep_sync_status", "notion_sync_status"),
    )
