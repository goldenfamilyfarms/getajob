"""Tests for PDF splitting logic.

Validates: Requirements 17.3, 17.4
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter

from automation_platform.workflows.book_preparation.splitter import (
    ChunkInfo,
    split_by_chapters,
    split_by_pages,
)


# ---------------------------------------------------------------------------
# Helpers — create test PDFs
# ---------------------------------------------------------------------------


def _create_pdf(path: Path, num_pages: int) -> Path:
    """Create a minimal PDF with *num_pages* blank pages."""
    writer = PdfWriter()
    for _ in range(num_pages):
        writer.add_blank_page(width=612, height=792)
    with open(path, "wb") as fh:
        writer.write(fh)
    return path


def _create_bookmarked_pdf(
    path: Path,
    bookmarks: list[tuple[str, int]],
    num_pages: int,
) -> Path:
    """Create a PDF with *num_pages* pages and named bookmarks.

    *bookmarks* is a list of ``(title, page_index)`` pairs.
    """
    writer = PdfWriter()
    for _ in range(num_pages):
        writer.add_blank_page(width=612, height=792)
    for title, page_idx in bookmarks:
        writer.add_outline_item(title, page_idx)
    with open(path, "wb") as fh:
        writer.write(fh)
    return path


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def tmp_output(tmp_path: Path) -> Path:
    """Return a temporary output directory for chunk files."""
    out = tmp_path / "output"
    out.mkdir()
    return out


# ---------------------------------------------------------------------------
# ChunkInfo dataclass
# ---------------------------------------------------------------------------


class TestChunkInfo:
    def test_fields(self, tmp_path: Path) -> None:
        chunk = ChunkInfo(
            index=0,
            page_start=0,
            page_end=9,
            file_path=tmp_path / "chunk_000.pdf",
            title="Chapter 1",
        )
        assert chunk.index == 0
        assert chunk.page_start == 0
        assert chunk.page_end == 9
        assert chunk.title == "Chapter 1"

    def test_default_title(self, tmp_path: Path) -> None:
        chunk = ChunkInfo(
            index=0, page_start=0, page_end=4, file_path=tmp_path / "c.pdf"
        )
        assert chunk.title == ""


# ---------------------------------------------------------------------------
# split_by_pages — Req 17.4
# ---------------------------------------------------------------------------


class TestSplitByPages:
    def test_basic_split(self, tmp_path: Path, tmp_output: Path) -> None:
        pdf = _create_pdf(tmp_path / "book.pdf", num_pages=120)
        chunks = split_by_pages(pdf, tmp_output, chunk_size=50)

        assert len(chunks) == 3
        # First two chunks: 50 pages each, last chunk: 20 pages.
        assert chunks[0].page_start == 0
        assert chunks[0].page_end == 49
        assert chunks[1].page_start == 50
        assert chunks[1].page_end == 99
        assert chunks[2].page_start == 100
        assert chunks[2].page_end == 119

    def test_exact_multiple(self, tmp_path: Path, tmp_output: Path) -> None:
        pdf = _create_pdf(tmp_path / "book.pdf", num_pages=100)
        chunks = split_by_pages(pdf, tmp_output, chunk_size=50)

        assert len(chunks) == 2
        assert chunks[0].page_end == 49
        assert chunks[1].page_end == 99

    def test_single_page(self, tmp_path: Path, tmp_output: Path) -> None:
        pdf = _create_pdf(tmp_path / "tiny.pdf", num_pages=1)
        chunks = split_by_pages(pdf, tmp_output, chunk_size=50)

        assert len(chunks) == 1
        assert chunks[0].page_start == 0
        assert chunks[0].page_end == 0

    def test_empty_pdf(self, tmp_path: Path, tmp_output: Path) -> None:
        pdf = _create_pdf(tmp_path / "empty.pdf", num_pages=0)
        chunks = split_by_pages(pdf, tmp_output, chunk_size=50)

        assert chunks == []

    def test_chunk_files_exist(self, tmp_path: Path, tmp_output: Path) -> None:
        pdf = _create_pdf(tmp_path / "book.pdf", num_pages=75)
        chunks = split_by_pages(pdf, tmp_output, chunk_size=50)

        for chunk in chunks:
            assert chunk.file_path.exists()
            reader = PdfReader(str(chunk.file_path))
            expected_pages = chunk.page_end - chunk.page_start + 1
            assert len(reader.pages) == expected_pages

    def test_chunk_naming(self, tmp_path: Path, tmp_output: Path) -> None:
        pdf = _create_pdf(tmp_path / "book.pdf", num_pages=60)
        chunks = split_by_pages(pdf, tmp_output, chunk_size=50)

        assert chunks[0].file_path.name == "chunk_000.pdf"
        assert chunks[1].file_path.name == "chunk_001.pdf"

    def test_index_sequential(self, tmp_path: Path, tmp_output: Path) -> None:
        pdf = _create_pdf(tmp_path / "book.pdf", num_pages=200)
        chunks = split_by_pages(pdf, tmp_output, chunk_size=50)

        for i, chunk in enumerate(chunks):
            assert chunk.index == i

    def test_title_contains_page_range(
        self, tmp_path: Path, tmp_output: Path
    ) -> None:
        pdf = _create_pdf(tmp_path / "book.pdf", num_pages=60)
        chunks = split_by_pages(pdf, tmp_output, chunk_size=50)

        # Titles use 1-based page numbers for human readability.
        assert "1" in chunks[0].title
        assert "50" in chunks[0].title

    def test_creates_output_dir(self, tmp_path: Path) -> None:
        pdf = _create_pdf(tmp_path / "book.pdf", num_pages=10)
        new_dir = tmp_path / "does_not_exist" / "yet"
        chunks = split_by_pages(pdf, new_dir, chunk_size=50)

        assert new_dir.exists()
        assert len(chunks) == 1

    def test_total_pages_preserved(
        self, tmp_path: Path, tmp_output: Path
    ) -> None:
        """All pages from the original PDF are covered by the chunks."""
        pdf = _create_pdf(tmp_path / "book.pdf", num_pages=137)
        chunks = split_by_pages(pdf, tmp_output, chunk_size=50)

        total = sum(c.page_end - c.page_start + 1 for c in chunks)
        assert total == 137


# ---------------------------------------------------------------------------
# split_by_chapters — Req 17.3
# ---------------------------------------------------------------------------


class TestSplitByChapters:
    def test_no_bookmarks_returns_none(
        self, tmp_path: Path, tmp_output: Path
    ) -> None:
        pdf = _create_pdf(tmp_path / "plain.pdf", num_pages=100)
        result = split_by_chapters(pdf, tmp_output)

        assert result is None

    def test_empty_pdf_returns_none(
        self, tmp_path: Path, tmp_output: Path
    ) -> None:
        pdf = _create_pdf(tmp_path / "empty.pdf", num_pages=0)
        result = split_by_chapters(pdf, tmp_output)

        assert result is None

    def test_basic_chapter_split(
        self, tmp_path: Path, tmp_output: Path
    ) -> None:
        bookmarks = [
            ("Chapter 1", 0),
            ("Chapter 2", 5),
            ("Chapter 3", 10),
        ]
        pdf = _create_bookmarked_pdf(
            tmp_path / "book.pdf", bookmarks, num_pages=15
        )
        chunks = split_by_chapters(pdf, tmp_output)

        assert chunks is not None
        assert len(chunks) == 3
        assert chunks[0].title == "Chapter 1"
        assert chunks[0].page_start == 0
        assert chunks[0].page_end == 4
        assert chunks[1].title == "Chapter 2"
        assert chunks[1].page_start == 5
        assert chunks[1].page_end == 9
        assert chunks[2].title == "Chapter 3"
        assert chunks[2].page_start == 10
        assert chunks[2].page_end == 14

    def test_single_bookmark(self, tmp_path: Path, tmp_output: Path) -> None:
        bookmarks = [("Introduction", 0)]
        pdf = _create_bookmarked_pdf(
            tmp_path / "book.pdf", bookmarks, num_pages=20
        )
        chunks = split_by_chapters(pdf, tmp_output)

        assert chunks is not None
        assert len(chunks) == 1
        assert chunks[0].page_start == 0
        assert chunks[0].page_end == 19

    def test_chunk_files_exist(self, tmp_path: Path, tmp_output: Path) -> None:
        bookmarks = [("Part 1", 0), ("Part 2", 10)]
        pdf = _create_bookmarked_pdf(
            tmp_path / "book.pdf", bookmarks, num_pages=20
        )
        chunks = split_by_chapters(pdf, tmp_output)

        assert chunks is not None
        for chunk in chunks:
            assert chunk.file_path.exists()
            reader = PdfReader(str(chunk.file_path))
            expected_pages = chunk.page_end - chunk.page_start + 1
            assert len(reader.pages) == expected_pages

    def test_chunk_naming(self, tmp_path: Path, tmp_output: Path) -> None:
        bookmarks = [("A", 0), ("B", 5)]
        pdf = _create_bookmarked_pdf(
            tmp_path / "book.pdf", bookmarks, num_pages=10
        )
        chunks = split_by_chapters(pdf, tmp_output)

        assert chunks is not None
        assert chunks[0].file_path.name == "chunk_000.pdf"
        assert chunks[1].file_path.name == "chunk_001.pdf"

    def test_total_pages_preserved(
        self, tmp_path: Path, tmp_output: Path
    ) -> None:
        bookmarks = [("Ch1", 0), ("Ch2", 7), ("Ch3", 15)]
        pdf = _create_bookmarked_pdf(
            tmp_path / "book.pdf", bookmarks, num_pages=25
        )
        chunks = split_by_chapters(pdf, tmp_output)

        assert chunks is not None
        total = sum(c.page_end - c.page_start + 1 for c in chunks)
        assert total == 25

    def test_creates_output_dir(self, tmp_path: Path) -> None:
        bookmarks = [("Ch1", 0)]
        pdf = _create_bookmarked_pdf(
            tmp_path / "book.pdf", bookmarks, num_pages=5
        )
        new_dir = tmp_path / "new" / "dir"
        chunks = split_by_chapters(pdf, new_dir)

        assert new_dir.exists()
        assert chunks is not None
        assert len(chunks) == 1
