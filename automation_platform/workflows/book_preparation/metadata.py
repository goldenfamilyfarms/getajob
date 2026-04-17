"""Title detection and metadata extraction for the Book Preparation workflow.

Reads PDF metadata and falls back to filename-based title detection.

Validates: Requirements 17.1
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from pypdf import PdfReader

logger = logging.getLogger("autoplatform.book_preparation")


def _clean_title(raw: str) -> str:
    """Normalize a raw title string.

    Replaces underscores and hyphens with spaces, collapses multiple
    whitespace characters, and strips leading/trailing whitespace.
    """
    cleaned = re.sub(r"[_\-]", " ", raw)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()


def detect_title(pdf_path: str | Path) -> str:
    """Detect the book title from a PDF file.

    Strategy:

    1. Open the PDF with :class:`pypdf.PdfReader`.
    2. Read the ``/Title`` field from PDF metadata.
    3. If the title is found and non-empty after stripping, return it.
    4. Otherwise fall back to the filename stem (without extension),
       cleaned up (underscores/hyphens → spaces, stripped).
    5. On any error (corrupted PDF, permission issue, etc.) fall back
       to the filename stem.

    Parameters
    ----------
    pdf_path:
        Path to the PDF file.

    Returns
    -------
    str
        The detected title, never empty.
    """
    pdf_path = Path(pdf_path)
    fallback = _clean_title(pdf_path.stem)

    try:
        reader = PdfReader(str(pdf_path))
        metadata = reader.metadata

        if metadata is not None:
            raw_title = metadata.get("/Title") or ""
            title = raw_title.strip()
            if title:
                logger.info(
                    "Detected title from PDF metadata: '%s' (%s)",
                    title,
                    pdf_path.name,
                )
                return title

        logger.info(
            "No title in PDF metadata — falling back to filename: '%s' (%s)",
            fallback,
            pdf_path.name,
        )
    except Exception:
        logger.warning(
            "Failed to read PDF metadata — falling back to filename: '%s' (%s)",
            fallback,
            pdf_path.name,
            exc_info=True,
        )

    return fallback
