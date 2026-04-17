"""PDF splitting logic for the Book Preparation workflow.

Provides chapter-based splitting (via PDF bookmarks/outlines/TOC) and
a fixed-size page-chunk fallback.

Validates: Requirements 17.3, 17.4
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from pypdf import PdfReader, PdfWriter

logger = logging.getLogger("autoplatform.book_preparation")


# ---------------------------------------------------------------------------
# ChunkInfo dataclass
# ---------------------------------------------------------------------------


@dataclass
class ChunkInfo:
    """Metadata for a single PDF chunk produced by splitting."""

    index: int
    page_start: int
    page_end: int
    file_path: Path
    title: str = ""


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _write_chunk(
    reader: PdfReader,
    page_start: int,
    page_end: int,
    output_path: Path,
) -> None:
    """Write pages ``[page_start, page_end]`` (inclusive) to *output_path*."""
    writer = PdfWriter()
    for page_idx in range(page_start, page_end + 1):
        writer.add_page(reader.pages[page_idx])
    with open(output_path, "wb") as fh:
        writer.write(fh)


def _resolve_bookmark_page(reader: PdfReader, bookmark: object) -> int | None:
    """Return the 0-based page number for a pypdf bookmark/destination.

    pypdf outlines can be nested lists or ``Destination`` objects.  We only
    care about ``Destination`` items (which have a ``page`` attribute that
    is an ``IndirectObject`` referencing a page dictionary).
    """
    # Skip nested lists — they represent sub-levels of the outline tree.
    if isinstance(bookmark, list):
        return None

    try:
        page_obj = bookmark.page  # type: ignore[union-attr]
        if page_obj is None:
            return None
        return reader.get_destination_page_number(bookmark)  # type: ignore[arg-type]
    except Exception:  # noqa: BLE001
        return None


def _collect_top_level_bookmarks(
    reader: PdfReader,
) -> list[tuple[str, int]]:
    """Return ``(title, page_number)`` pairs for top-level outline entries.

    Nested bookmarks (sub-chapters) are flattened into the top level only
    when the top level itself is empty — otherwise they are ignored so that
    we split on chapter boundaries, not sub-sections.
    """
    outline = reader.outline
    if not outline:
        return []

    results: list[tuple[str, int]] = []

    for item in outline:
        if isinstance(item, list):
            # Nested sub-level — skip unless we find nothing at top level.
            continue
        page_num = _resolve_bookmark_page(reader, item)
        if page_num is not None:
            title = getattr(item, "title", "") or ""
            results.append((title.strip(), page_num))

    # If the top level had no usable entries, try flattening one level.
    if not results:
        for item in outline:
            if isinstance(item, list):
                for sub_item in item:
                    page_num = _resolve_bookmark_page(reader, sub_item)
                    if page_num is not None:
                        title = getattr(sub_item, "title", "") or ""
                        results.append((title.strip(), page_num))

    return results


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def split_by_chapters(
    pdf_path: Path,
    output_dir: Path,
) -> list[ChunkInfo] | None:
    """Split *pdf_path* by PDF bookmarks / outlines / TOC.

    Returns a list of :class:`ChunkInfo` describing each chunk, or ``None``
    if the PDF has no usable outline structure.

    Each chunk is written to *output_dir* as ``chunk_000.pdf``,
    ``chunk_001.pdf``, etc.
    """
    pdf_path = Path(pdf_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    reader = PdfReader(str(pdf_path))
    total_pages = len(reader.pages)

    if total_pages == 0:
        logger.warning("PDF has no pages: %s", pdf_path)
        return None

    bookmarks = _collect_top_level_bookmarks(reader)
    if not bookmarks:
        logger.info("No bookmarks/outlines found in %s — returning None", pdf_path)
        return None

    # Sort bookmarks by page number to ensure correct ordering.
    bookmarks.sort(key=lambda b: b[1])

    # Deduplicate bookmarks pointing to the same page (keep first).
    seen_pages: set[int] = set()
    unique_bookmarks: list[tuple[str, int]] = []
    for title, page in bookmarks:
        if page not in seen_pages:
            seen_pages.add(page)
            unique_bookmarks.append((title, page))
    bookmarks = unique_bookmarks

    chunks: list[ChunkInfo] = []

    for idx, (title, page_start) in enumerate(bookmarks):
        # The chunk ends at the page before the next bookmark, or at the
        # last page for the final bookmark.
        if idx + 1 < len(bookmarks):
            page_end = bookmarks[idx + 1][1] - 1
        else:
            page_end = total_pages - 1

        # Guard against degenerate bookmarks that point past the end.
        if page_start >= total_pages:
            logger.warning(
                "Bookmark '%s' points to page %d beyond total %d — skipping",
                title,
                page_start,
                total_pages,
            )
            continue

        page_end = min(page_end, total_pages - 1)

        # Skip empty ranges (can happen with consecutive bookmarks on the
        # same page after dedup).
        if page_end < page_start:
            continue

        chunk_filename = f"chunk_{len(chunks):03d}.pdf"
        chunk_path = output_dir / chunk_filename

        _write_chunk(reader, page_start, page_end, chunk_path)

        chunks.append(
            ChunkInfo(
                index=len(chunks),
                page_start=page_start,
                page_end=page_end,
                file_path=chunk_path,
                title=title,
            )
        )
        logger.debug(
            "Chapter chunk %d: pages %d–%d (%s) → %s",
            chunks[-1].index,
            page_start,
            page_end,
            title,
            chunk_path,
        )

    if not chunks:
        logger.info("Bookmarks found but produced no usable chunks for %s", pdf_path)
        return None

    logger.info(
        "Split %s into %d chapter-based chunks",
        pdf_path.name,
        len(chunks),
    )
    return chunks


def split_by_pages(
    pdf_path: Path,
    output_dir: Path,
    chunk_size: int = 50,
) -> list[ChunkInfo]:
    """Split *pdf_path* into fixed-size page chunks (fallback strategy).

    Returns a list of :class:`ChunkInfo` describing each chunk.  Each chunk
    is written to *output_dir* as ``chunk_000.pdf``, ``chunk_001.pdf``, etc.

    Parameters
    ----------
    pdf_path:
        Path to the source PDF.
    output_dir:
        Directory where chunk PDFs are written.
    chunk_size:
        Maximum number of pages per chunk (default 50).
    """
    pdf_path = Path(pdf_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    reader = PdfReader(str(pdf_path))
    total_pages = len(reader.pages)

    if total_pages == 0:
        logger.warning("PDF has no pages: %s", pdf_path)
        return []

    chunks: list[ChunkInfo] = []
    idx = 0
    page_start = 0

    while page_start < total_pages:
        page_end = min(page_start + chunk_size - 1, total_pages - 1)

        chunk_filename = f"chunk_{idx:03d}.pdf"
        chunk_path = output_dir / chunk_filename

        _write_chunk(reader, page_start, page_end, chunk_path)

        chunks.append(
            ChunkInfo(
                index=idx,
                page_start=page_start,
                page_end=page_end,
                file_path=chunk_path,
                title=f"Pages {page_start + 1}–{page_end + 1}",
            )
        )
        logger.debug(
            "Page chunk %d: pages %d–%d → %s",
            idx,
            page_start,
            page_end,
            chunk_path,
        )

        page_start = page_end + 1
        idx += 1

    logger.info(
        "Split %s into %d page-based chunks (chunk_size=%d)",
        pdf_path.name,
        len(chunks),
        chunk_size,
    )
    return chunks
