"""Tests for Book Preparation workflow DB models.

Validates: Requirements 32.1, 32.2
"""

from __future__ import annotations

from datetime import datetime

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from automation_platform.core.models import Base
from automation_platform.workflows.book_preparation.models import (
    BookChunk,
    ProcessedBook,
)


def _enable_fk(dbapi_conn, _connection_record):
    """Enable foreign key enforcement on SQLite connections."""
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


@pytest.fixture()
def session() -> Session:
    """In-memory SQLite session with FK enforcement and all tables created."""
    engine = create_engine("sqlite:///:memory:")
    event.listen(engine, "connect", _enable_fk)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    sess = factory()
    yield sess
    sess.close()
    engine.dispose()


@pytest.fixture()
def sample_book(session: Session) -> ProcessedBook:
    """Insert and return a sample ProcessedBook row."""
    book = ProcessedBook(
        title="Clean Code",
        original_filename="clean_code.pdf",
        split_mode="chapter",
        processing_status="completed",
    )
    session.add(book)
    session.commit()
    return book


# ---------------------------------------------------------------------------
# ProcessedBook — Req 32.1
# ---------------------------------------------------------------------------


class TestProcessedBook:
    def test_create_with_defaults(self, session: Session) -> None:
        book = ProcessedBook(
            title="Design Patterns",
            original_filename="design_patterns.pdf",
        )
        session.add(book)
        session.commit()

        assert book.id is not None
        assert book.split_mode == "unknown"
        assert book.processing_status == "pending"
        assert book.downstream_sync_status == "pending"
        assert isinstance(book.created_at, datetime)

    def test_create_with_explicit_fields(self, session: Session) -> None:
        book = ProcessedBook(
            title="Refactoring",
            original_filename="refactoring_2nd.pdf",
            split_mode="chunk",
            processing_status="processing",
            downstream_sync_status="synced",
        )
        session.add(book)
        session.commit()

        assert book.split_mode == "chunk"
        assert book.processing_status == "processing"
        assert book.downstream_sync_status == "synced"

    def test_chunks_empty_by_default(self, sample_book: ProcessedBook) -> None:
        assert sample_book.chunks == []


# ---------------------------------------------------------------------------
# BookChunk — Req 32.2
# ---------------------------------------------------------------------------


class TestBookChunk:
    def test_create_with_fk(self, session: Session, sample_book: ProcessedBook) -> None:
        chunk = BookChunk(
            book_id=sample_book.id,
            chunk_index=0,
            page_start=1,
            page_end=50,
            file_path="/output/clean_code/chunk_000.pdf",
        )
        session.add(chunk)
        session.commit()

        assert chunk.id is not None
        assert chunk.processing_status == "pending"
        assert chunk.book_id == sample_book.id

    def test_relationship_back_to_book(
        self, session: Session, sample_book: ProcessedBook
    ) -> None:
        chunk = BookChunk(
            book_id=sample_book.id,
            chunk_index=0,
            page_start=1,
            page_end=25,
            file_path="/output/clean_code/chunk_000.pdf",
        )
        session.add(chunk)
        session.commit()

        assert chunk.book.id == sample_book.id
        session.refresh(sample_book)
        assert len(sample_book.chunks) == 1
        assert sample_book.chunks[0].chunk_index == 0

    def test_multiple_chunks_ordered(
        self, session: Session, sample_book: ProcessedBook
    ) -> None:
        for i in range(3):
            session.add(
                BookChunk(
                    book_id=sample_book.id,
                    chunk_index=i,
                    page_start=i * 50 + 1,
                    page_end=(i + 1) * 50,
                    file_path=f"/output/clean_code/chunk_{i:03d}.pdf",
                )
            )
        session.commit()
        session.refresh(sample_book)

        assert len(sample_book.chunks) == 3

    def test_cascade_delete(
        self, session: Session, sample_book: ProcessedBook
    ) -> None:
        """Deleting a book cascades to its chunks."""
        session.add(
            BookChunk(
                book_id=sample_book.id,
                chunk_index=0,
                page_start=1,
                page_end=50,
                file_path="/output/clean_code/chunk_000.pdf",
            )
        )
        session.add(
            BookChunk(
                book_id=sample_book.id,
                chunk_index=1,
                page_start=51,
                page_end=100,
                file_path="/output/clean_code/chunk_001.pdf",
            )
        )
        session.commit()
        assert session.query(BookChunk).count() == 2

        session.delete(sample_book)
        session.commit()
        assert session.query(BookChunk).count() == 0

    def test_fk_integrity(self, session: Session) -> None:
        """Cannot create a chunk referencing a non-existent book."""
        chunk = BookChunk(
            book_id=99999,
            chunk_index=0,
            page_start=1,
            page_end=50,
            file_path="/output/ghost/chunk_000.pdf",
        )
        session.add(chunk)
        with pytest.raises(Exception):
            session.commit()
