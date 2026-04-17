"""Book Preparation workflow DB models.

SQLAlchemy models for ProcessedBook and BookChunk. Tracks processed
books and their split chunks for downstream consumption by NotebookLM,
Notion sync, and the learning pipeline.

All models use SQLAlchemy 2.0 ``Mapped`` / ``mapped_column`` style,
inheriting from the shared ``Base`` in ``automation_platform.core.models``.

Validates: Requirements 32.1, 32.2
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
# ProcessedBook — Req 32.1
# ---------------------------------------------------------------------------


class ProcessedBook(Base):
    """A processed book or learning material PDF.

    Stores title, original filename, split mode, processing status, and
    downstream sync status.  Each book has zero or more ``BookChunk``
    children representing the split output.
    """

    __tablename__ = "processed_book"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(512), nullable=False)
    split_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unknown"
    )
    processing_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )
    downstream_sync_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )
    created_at: Mapped[datetime] = mapped_column(nullable=False, default=_utcnow)

    # Relationship to chunks
    chunks: Mapped[list[BookChunk]] = relationship(
        "BookChunk",
        back_populates="book",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index("ix_processed_book_status", "processing_status"),
        Index("ix_processed_book_sync_status", "downstream_sync_status"),
    )


# ---------------------------------------------------------------------------
# BookChunk — Req 32.2
# ---------------------------------------------------------------------------


class BookChunk(Base):
    """A chunk produced by splitting a processed book.

    Stores the chunk index, page range, file path, and processing status.
    Linked to its parent ``ProcessedBook`` via ``book_id`` FK with cascade
    delete for referential integrity.
    """

    __tablename__ = "book_chunk"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    book_id: Mapped[int] = mapped_column(
        ForeignKey("processed_book.id", ondelete="CASCADE"), nullable=False
    )
    chunk_index: Mapped[int] = mapped_column(nullable=False)
    page_start: Mapped[int] = mapped_column(nullable=False)
    page_end: Mapped[int] = mapped_column(nullable=False)
    file_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    processing_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )

    # Relationship back to book
    book: Mapped[ProcessedBook] = relationship(
        "ProcessedBook", back_populates="chunks"
    )

    __table_args__ = (
        Index("ix_book_chunk_book_id", "book_id"),
        Index("ix_book_chunk_status", "processing_status"),
    )
