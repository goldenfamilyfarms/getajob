"""Tests for BookPreparationWorkflowRunner.

Validates: Requirements 17.1, 17.2, 17.5, 17.7
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from pypdf import PdfWriter
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from automation_platform.core.models import Base
from automation_platform.core.retry import WorkflowStatus
from automation_platform.core.storage import StorageManager
from automation_platform.workflows.book_preparation.models import (
    BookChunk,
    ProcessedBook,
)
from automation_platform.workflows.book_preparation.runner import (
    BookManifest,
    BookPreparationWorkflowRunner,
    _sanitize_dirname,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _enable_fk(dbapi_conn, _connection_record):
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


@pytest.fixture()
def session() -> Session:
    """In-memory SQLite session with all tables created."""
    engine = create_engine("sqlite:///:memory:")
    event.listen(engine, "connect", _enable_fk)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    sess = factory()
    yield sess
    sess.close()
    engine.dispose()


@pytest.fixture()
def storage(tmp_path: Path) -> StorageManager:
    """StorageManager rooted at a temporary directory."""
    return StorageManager(tmp_path)


@pytest.fixture()
def runner(session: Session, storage: StorageManager) -> BookPreparationWorkflowRunner:
    """A configured BookPreparationWorkflowRunner."""
    return BookPreparationWorkflowRunner(session=session, storage=storage)


def _create_test_pdf(path: Path, num_pages: int = 3, title: str | None = None) -> Path:
    """Create a minimal valid PDF at *path* with *num_pages* pages."""
    writer = PdfWriter()
    for i in range(num_pages):
        writer.add_blank_page(width=612, height=792)
    if title:
        writer.add_metadata({"/Title": title})
    with open(path, "wb") as fh:
        writer.write(fh)
    return path


# ---------------------------------------------------------------------------
# BookManifest
# ---------------------------------------------------------------------------


class TestBookManifest:
    def test_defaults(self) -> None:
        m = BookManifest(
            title="Test Book",
            original_filename="test.pdf",
            split_mode="pages",
        )
        assert m.processing_status == "completed"
        assert m.downstream_sync_status == "pending"
        assert m.chunks == []

    def test_to_dict_round_trip(self) -> None:
        m = BookManifest(
            title="My Book",
            original_filename="my_book.pdf",
            split_mode="chapters",
            chunks=[{"page_start": 0, "page_end": 10, "file_path": "chunk_000.pdf"}],
        )
        d = m.to_dict()
        assert d["title"] == "My Book"
        assert d["split_mode"] == "chapters"
        assert len(d["chunks"]) == 1

    def test_to_dict_contains_all_fields(self) -> None:
        m = BookManifest(
            title="T",
            original_filename="t.pdf",
            split_mode="pages",
        )
        d = m.to_dict()
        expected_keys = {
            "title",
            "original_filename",
            "split_mode",
            "chunks",
            "processing_status",
            "downstream_sync_status",
        }
        assert set(d.keys()) == expected_keys


# ---------------------------------------------------------------------------
# _sanitize_dirname
# ---------------------------------------------------------------------------


class TestSanitizeDirname:
    def test_simple_title(self) -> None:
        assert _sanitize_dirname("Clean Code") == "Clean_Code"

    def test_special_characters(self) -> None:
        result = _sanitize_dirname('Book: A "Great" Title?')
        assert ":" not in result
        assert '"' not in result
        assert "?" not in result

    def test_empty_title(self) -> None:
        assert _sanitize_dirname("") == "untitled"

    def test_only_special_chars(self) -> None:
        assert _sanitize_dirname("???") == "untitled"


# ---------------------------------------------------------------------------
# BookPreparationWorkflowRunner
# ---------------------------------------------------------------------------


class TestBookPreparationWorkflowRunner:
    def test_workflow_name(self, runner: BookPreparationWorkflowRunner) -> None:
        assert runner.workflow_name == "book_preparation"

    def test_run_no_pdfs(
        self, runner: BookPreparationWorkflowRunner
    ) -> None:
        """No PDFs in input → SUCCESS with 0 processed."""
        result = asyncio.get_event_loop().run_until_complete(runner.run())
        assert result.status == WorkflowStatus.SUCCESS
        assert result.data["processed"] == 0

    def test_run_processes_new_pdf(
        self,
        runner: BookPreparationWorkflowRunner,
        storage: StorageManager,
        session: Session,
    ) -> None:
        """A new PDF in input is detected, split, and recorded in DB."""
        input_dir = storage.workflow_input("book_preparation")
        _create_test_pdf(input_dir / "test_book.pdf", num_pages=5, title="Test Book")

        result = asyncio.get_event_loop().run_until_complete(runner.run())

        assert result.status == WorkflowStatus.SUCCESS
        assert result.data["processed"] == 1

        # Verify DB records
        books = session.query(ProcessedBook).all()
        assert len(books) == 1
        assert books[0].title == "Test Book"
        assert books[0].original_filename == "test_book.pdf"
        assert books[0].processing_status == "completed"
        assert books[0].split_mode == "pages"

        chunks = session.query(BookChunk).filter_by(book_id=books[0].id).all()
        assert len(chunks) > 0

    def test_run_skips_already_processed(
        self,
        runner: BookPreparationWorkflowRunner,
        storage: StorageManager,
        session: Session,
    ) -> None:
        """PDFs already in DB are not reprocessed."""
        input_dir = storage.workflow_input("book_preparation")
        _create_test_pdf(input_dir / "existing.pdf", num_pages=3)

        # Pre-record in DB
        session.add(
            ProcessedBook(
                title="Existing",
                original_filename="existing.pdf",
                split_mode="pages",
                processing_status="completed",
            )
        )
        session.commit()

        result = asyncio.get_event_loop().run_until_complete(runner.run())

        assert result.status == WorkflowStatus.SUCCESS
        assert result.data["processed"] == 0

    def test_run_multiple_pdfs(
        self,
        runner: BookPreparationWorkflowRunner,
        storage: StorageManager,
        session: Session,
    ) -> None:
        """Multiple new PDFs are all processed."""
        input_dir = storage.workflow_input("book_preparation")
        _create_test_pdf(input_dir / "book_a.pdf", num_pages=3, title="Book A")
        _create_test_pdf(input_dir / "book_b.pdf", num_pages=4, title="Book B")

        result = asyncio.get_event_loop().run_until_complete(runner.run())

        assert result.status == WorkflowStatus.SUCCESS
        assert result.data["processed"] == 2
        assert session.query(ProcessedBook).count() == 2

    def test_output_folder_created(
        self,
        runner: BookPreparationWorkflowRunner,
        storage: StorageManager,
    ) -> None:
        """Output folder named after book title is created."""
        input_dir = storage.workflow_input("book_preparation")
        _create_test_pdf(input_dir / "my_book.pdf", num_pages=3, title="My Great Book")

        asyncio.get_event_loop().run_until_complete(runner.run())

        output_dir = storage.workflow_output("book_preparation")
        book_dirs = [d for d in output_dir.iterdir() if d.is_dir()]
        assert len(book_dirs) == 1
        assert "My_Great_Book" in book_dirs[0].name

    def test_manifest_in_result_data(
        self,
        runner: BookPreparationWorkflowRunner,
        storage: StorageManager,
    ) -> None:
        """StepResult data includes the generated manifest."""
        input_dir = storage.workflow_input("book_preparation")
        _create_test_pdf(input_dir / "book.pdf", num_pages=3, title="Manifest Test")

        result = asyncio.get_event_loop().run_until_complete(runner.run())

        manifests = result.data["manifests"]
        assert len(manifests) == 1
        m = manifests[0]
        assert m["title"] == "Manifest Test"
        assert m["original_filename"] == "book.pdf"
        assert m["split_mode"] == "pages"
        assert len(m["chunks"]) > 0
        # Each chunk has page_start and page_end
        for chunk in m["chunks"]:
            assert "page_start" in chunk
            assert "page_end" in chunk
            assert "file_path" in chunk

    def test_get_checkpoints(
        self,
        runner: BookPreparationWorkflowRunner,
        storage: StorageManager,
    ) -> None:
        """Checkpoints are recorded for each processed PDF."""
        input_dir = storage.workflow_input("book_preparation")
        _create_test_pdf(input_dir / "cp_test.pdf", num_pages=2, title="CP Test")

        result = asyncio.get_event_loop().run_until_complete(runner.run())
        run_id = str(result.data["run_id"])

        checkpoints = runner.get_checkpoints(run_id)
        assert "process_cp_test.pdf" in checkpoints

    def test_chunks_have_correct_page_ranges(
        self,
        runner: BookPreparationWorkflowRunner,
        storage: StorageManager,
        session: Session,
    ) -> None:
        """BookChunk records have valid page ranges."""
        input_dir = storage.workflow_input("book_preparation")
        _create_test_pdf(input_dir / "pages.pdf", num_pages=120, title="Big Book")

        asyncio.get_event_loop().run_until_complete(runner.run())

        book = session.query(ProcessedBook).first()
        assert book is not None
        chunks = (
            session.query(BookChunk)
            .filter_by(book_id=book.id)
            .order_by(BookChunk.chunk_index)
            .all()
        )
        # 120 pages / 50 per chunk = 3 chunks (0-49, 50-99, 100-119)
        assert len(chunks) == 3
        assert chunks[0].page_start == 0
        assert chunks[0].page_end == 49
        assert chunks[1].page_start == 50
        assert chunks[1].page_end == 99
        assert chunks[2].page_start == 100
        assert chunks[2].page_end == 119
