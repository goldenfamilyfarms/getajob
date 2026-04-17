"""NotebookLM workflow DB models.

SQLAlchemy model for NotebookGeneration. Tracks artifact generation
requests against processed books, including generation status, output
file paths, and Notion sync state.

All models use SQLAlchemy 2.0 ``Mapped`` / ``mapped_column`` style,
inheriting from the shared ``Base`` in ``automation_platform.core.models``.

Validates: Requirements 32.3
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from automation_platform.core.models import Base


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------


def _utcnow() -> datetime:
    """Return the current UTC datetime (timezone-aware)."""
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# NotebookGeneration — Req 32.3
# ---------------------------------------------------------------------------


class NotebookGeneration(Base):
    """A NotebookLM artifact generation request for a processed book.

    Tracks the artifact type (report, audio, infographic, slide_deck),
    generation status, output file path, and Notion sync status.
    Linked to its parent ``ProcessedBook`` via ``book_id`` FK with
    referential integrity enforcement.
    """

    __tablename__ = "notebook_generation"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    book_id: Mapped[int] = mapped_column(
        ForeignKey("processed_book.id", ondelete="CASCADE"), nullable=False
    )
    artifact_type: Mapped[str] = mapped_column(String(32), nullable=False)
    generation_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )
    output_file_path: Mapped[str | None] = mapped_column(
        String(1024), nullable=True, default=None
    )
    notion_sync_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )
    created_at: Mapped[datetime] = mapped_column(nullable=False, default=_utcnow)

    # Relationship back to processed book
    book: Mapped["ProcessedBook"] = relationship("ProcessedBook")

    __table_args__ = (
        Index("ix_notebook_generation_book_id", "book_id"),
        Index("ix_notebook_generation_status", "generation_status"),
        Index("ix_notebook_generation_sync_status", "notion_sync_status"),
    )
