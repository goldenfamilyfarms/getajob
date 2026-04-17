"""Tests for NotebookLM workflow DB models.

Validates: Requirements 32.3
"""

from __future__ import annotations

from datetime import datetime

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from automation_platform.core.models import Base
from automation_platform.workflows.book_preparation.models import ProcessedBook
from automation_platform.workflows.notebooklm.models import NotebookGeneration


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
# NotebookGeneration — Req 32.3
# ---------------------------------------------------------------------------


class TestNotebookGeneration:
    def test_create_with_defaults(
        self, session: Session, sample_book: ProcessedBook
    ) -> None:
        gen = NotebookGeneration(
            book_id=sample_book.id,
            artifact_type="report",
        )
        session.add(gen)
        session.commit()

        assert gen.id is not None
        assert gen.generation_status == "pending"
        assert gen.output_file_path is None
        assert gen.notion_sync_status == "pending"
        assert isinstance(gen.created_at, datetime)

    def test_create_with_explicit_fields(
        self, session: Session, sample_book: ProcessedBook
    ) -> None:
        gen = NotebookGeneration(
            book_id=sample_book.id,
            artifact_type="audio",
            generation_status="completed",
            output_file_path="/output/clean_code/audio_overview.mp3",
            notion_sync_status="synced",
        )
        session.add(gen)
        session.commit()

        assert gen.artifact_type == "audio"
        assert gen.generation_status == "completed"
        assert gen.output_file_path == "/output/clean_code/audio_overview.mp3"
        assert gen.notion_sync_status == "synced"

    @pytest.mark.parametrize(
        "artifact_type",
        ["report", "audio", "infographic", "slide_deck"],
    )
    def test_valid_artifact_types(
        self,
        session: Session,
        sample_book: ProcessedBook,
        artifact_type: str,
    ) -> None:
        gen = NotebookGeneration(
            book_id=sample_book.id,
            artifact_type=artifact_type,
        )
        session.add(gen)
        session.commit()

        assert gen.artifact_type == artifact_type

    def test_relationship_back_to_book(
        self, session: Session, sample_book: ProcessedBook
    ) -> None:
        gen = NotebookGeneration(
            book_id=sample_book.id,
            artifact_type="infographic",
        )
        session.add(gen)
        session.commit()

        assert gen.book.id == sample_book.id
        assert gen.book.title == "Clean Code"

    def test_multiple_generations_per_book(
        self, session: Session, sample_book: ProcessedBook
    ) -> None:
        for artifact in ("report", "audio", "infographic", "slide_deck"):
            session.add(
                NotebookGeneration(
                    book_id=sample_book.id,
                    artifact_type=artifact,
                )
            )
        session.commit()

        count = (
            session.query(NotebookGeneration)
            .filter_by(book_id=sample_book.id)
            .count()
        )
        assert count == 4

    def test_cascade_delete_from_book(
        self, session: Session, sample_book: ProcessedBook
    ) -> None:
        """Deleting a book cascades to its notebook generations."""
        session.add(
            NotebookGeneration(
                book_id=sample_book.id,
                artifact_type="report",
            )
        )
        session.add(
            NotebookGeneration(
                book_id=sample_book.id,
                artifact_type="audio",
            )
        )
        session.commit()
        assert session.query(NotebookGeneration).count() == 2

        session.delete(sample_book)
        session.commit()
        assert session.query(NotebookGeneration).count() == 0

    def test_fk_integrity(self, session: Session) -> None:
        """Cannot create a generation referencing a non-existent book."""
        gen = NotebookGeneration(
            book_id=99999,
            artifact_type="report",
        )
        session.add(gen)
        with pytest.raises(Exception):
            session.commit()

    @pytest.mark.parametrize(
        "status",
        ["pending", "generating", "completed", "failed"],
    )
    def test_generation_status_values(
        self,
        session: Session,
        sample_book: ProcessedBook,
        status: str,
    ) -> None:
        gen = NotebookGeneration(
            book_id=sample_book.id,
            artifact_type="report",
            generation_status=status,
        )
        session.add(gen)
        session.commit()

        assert gen.generation_status == status
