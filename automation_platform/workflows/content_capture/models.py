"""Content Capture workflow DB models.

SQLAlchemy model for ContentCapture.  Tracks captured content items
with classification, topic, and content hash for deduplication.

All models use SQLAlchemy 2.0 ``Mapped`` / ``mapped_column`` style,
inheriting from the shared ``Base`` in ``automation_platform.core.models``.

Validates: Requirements 34.1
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
# ContentCapture — Req 34.1
# ---------------------------------------------------------------------------


class ContentCapture(Base):
    """Record of a captured content item.

    Each item is classified by type and topic, with a unique content
    hash to prevent storing the same content twice.
    """

    __tablename__ = "content_capture"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source_type: Mapped[str] = mapped_column(String(64), nullable=False)
    topic: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    classification: Mapped[str] = mapped_column(String(64), nullable=False)
    content_hash: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True
    )
    notion_page_id: Mapped[str | None] = mapped_column(
        String(256), nullable=True, default=None
    )
    created_at: Mapped[datetime] = mapped_column(
        nullable=False, default=_utcnow
    )

    __table_args__ = (
        Index("ix_content_capture_classification", "classification"),
        Index("ix_content_capture_topic", "topic"),
        Index("ix_content_capture_source_type", "source_type"),
    )
