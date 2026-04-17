"""Tests for title detection from PDF metadata.

Validates: Requirements 17.1
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pypdf import PdfWriter

from automation_platform.workflows.book_preparation.metadata import (
    _clean_title,
    detect_title,
)


# ---------------------------------------------------------------------------
# Helpers — create test PDFs
# ---------------------------------------------------------------------------


def _create_pdf_with_title(path: Path, title: str) -> Path:
    """Create a minimal PDF with the given ``/Title`` metadata field."""
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.add_metadata({"/Title": title})
    with open(path, "wb") as fh:
        writer.write(fh)
    return path


def _create_pdf_no_title(path: Path) -> Path:
    """Create a minimal PDF with no ``/Title`` metadata."""
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    with open(path, "wb") as fh:
        writer.write(fh)
    return path


def _create_corrupted_pdf(path: Path) -> Path:
    """Create a file that is not a valid PDF."""
    path.write_bytes(b"this is not a pdf at all")
    return path


# ---------------------------------------------------------------------------
# _clean_title
# ---------------------------------------------------------------------------


class TestCleanTitle:
    def test_replaces_underscores(self) -> None:
        assert _clean_title("my_book_title") == "my book title"

    def test_replaces_hyphens(self) -> None:
        assert _clean_title("my-book-title") == "my book title"

    def test_replaces_mixed(self) -> None:
        assert _clean_title("my_book-title") == "my book title"

    def test_collapses_whitespace(self) -> None:
        assert _clean_title("my   book") == "my book"

    def test_strips_edges(self) -> None:
        assert _clean_title("  hello  ") == "hello"

    def test_empty_string(self) -> None:
        assert _clean_title("") == ""


# ---------------------------------------------------------------------------
# detect_title — title from metadata (Req 17.1)
# ---------------------------------------------------------------------------


class TestDetectTitleFromMetadata:
    def test_reads_title_from_metadata(self, tmp_path: Path) -> None:
        pdf = _create_pdf_with_title(tmp_path / "book.pdf", "Clean Code")
        result = detect_title(pdf)
        assert result == "Clean Code"

    def test_strips_whitespace_from_metadata_title(self, tmp_path: Path) -> None:
        pdf = _create_pdf_with_title(tmp_path / "book.pdf", "  Clean Code  ")
        result = detect_title(pdf)
        assert result == "Clean Code"

    def test_accepts_string_path(self, tmp_path: Path) -> None:
        pdf = _create_pdf_with_title(tmp_path / "book.pdf", "My Title")
        result = detect_title(str(pdf))
        assert result == "My Title"


# ---------------------------------------------------------------------------
# detect_title — fallback to filename (Req 17.1)
# ---------------------------------------------------------------------------


class TestDetectTitleFallbackToFilename:
    def test_no_metadata_title(self, tmp_path: Path) -> None:
        pdf = _create_pdf_no_title(tmp_path / "design_patterns.pdf")
        result = detect_title(pdf)
        assert result == "design patterns"

    def test_empty_metadata_title(self, tmp_path: Path) -> None:
        pdf = _create_pdf_with_title(tmp_path / "my_great-book.pdf", "")
        result = detect_title(pdf)
        assert result == "my great book"

    def test_whitespace_only_metadata_title(self, tmp_path: Path) -> None:
        pdf = _create_pdf_with_title(tmp_path / "some_book.pdf", "   ")
        result = detect_title(pdf)
        assert result == "some book"

    def test_filename_underscores_replaced(self, tmp_path: Path) -> None:
        pdf = _create_pdf_no_title(tmp_path / "the_pragmatic_programmer.pdf")
        result = detect_title(pdf)
        assert result == "the pragmatic programmer"

    def test_filename_hyphens_replaced(self, tmp_path: Path) -> None:
        pdf = _create_pdf_no_title(tmp_path / "clean-architecture.pdf")
        result = detect_title(pdf)
        assert result == "clean architecture"


# ---------------------------------------------------------------------------
# detect_title — corrupted / unreadable PDF (Req 17.1)
# ---------------------------------------------------------------------------


class TestDetectTitleCorruptedPdf:
    def test_corrupted_file_falls_back_to_filename(self, tmp_path: Path) -> None:
        pdf = _create_corrupted_pdf(tmp_path / "broken_file.pdf")
        result = detect_title(pdf)
        assert result == "broken file"

    def test_corrupted_file_does_not_raise(self, tmp_path: Path) -> None:
        pdf = _create_corrupted_pdf(tmp_path / "bad.pdf")
        # Should not raise — graceful fallback.
        result = detect_title(pdf)
        assert isinstance(result, str)
        assert len(result) > 0
