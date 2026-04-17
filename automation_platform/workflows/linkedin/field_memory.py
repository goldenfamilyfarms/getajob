"""Learned field memory persistence.

LearnedFieldMemory class backed by SQLAlchemy. Stores and retrieves field
answers keyed by normalized label patterns, with per-applicant isolation.
Sensitive self-identification data encrypted at rest via SafetyController.

Validates: Requirements 16.1, 16.2, 16.3, 16.4, 16.5
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from automation_platform.core.safety import SafetyController
from automation_platform.workflows.linkedin.models import LearnedFieldAnswer

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Sensitive field patterns — Req 16.5
# ---------------------------------------------------------------------------

SENSITIVE_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"veteran", re.IGNORECASE),
    re.compile(r"disability", re.IGNORECASE),
    re.compile(r"protected\s+veteran", re.IGNORECASE),
    re.compile(r"self[- ]?identification", re.IGNORECASE),
    re.compile(r"disabled", re.IGNORECASE),
]


def _is_sensitive(normalized_label: str) -> bool:
    """Return ``True`` if *normalized_label* matches any sensitive pattern."""
    return any(pat.search(normalized_label) for pat in SENSITIVE_PATTERNS)


# ---------------------------------------------------------------------------
# Label normalization — Req 16.1
# ---------------------------------------------------------------------------

# Trailing punctuation to strip (colon, question mark, asterisk, period, etc.)
_TRAILING_PUNCT = re.compile(r"[?:.*!;,]+$")
_MULTI_SPACE = re.compile(r"\s+")


def normalize_label(raw_label: str) -> str:
    """Normalize a field label for consistent matching.

    Steps:
    1. Strip leading/trailing whitespace.
    2. Lowercase.
    3. Collapse multiple whitespace characters into a single space.
    4. Remove trailing punctuation (``?``, ``:``, ``*``, ``.``, ``!``, ``;``, ``,``).
    """
    label = raw_label.strip().lower()
    label = _MULTI_SPACE.sub(" ", label)
    label = _TRAILING_PUNCT.sub("", label)
    return label.strip()


# ---------------------------------------------------------------------------
# LearnedFieldMemory — Req 16.1–16.5
# ---------------------------------------------------------------------------


class LearnedFieldMemory:
    """Persistent field answer store backed by SQLAlchemy.

    Stores and retrieves field answers keyed by a normalized label pattern,
    with per-applicant isolation.  Sensitive self-identification data
    (veteran status, disability status) is encrypted at rest when a
    ``SafetyController`` is provided.

    Parameters
    ----------
    session:
        An active SQLAlchemy ``Session`` used for all queries and writes.
    applicant_id:
        Identifier for the applicant whose answers are managed.
    safety:
        Optional ``SafetyController`` for encrypting/decrypting sensitive
        field values.  When ``None``, sensitive values are stored in
        plaintext (development/testing convenience).
    """

    def __init__(
        self,
        session: Session,
        applicant_id: str,
        safety: SafetyController | None = None,
    ) -> None:
        self._session = session
        self._applicant_id = applicant_id
        self._safety = safety

    # -- public API ---------------------------------------------------------

    def lookup(self, field_label: str) -> str | None:
        """Look up a stored answer by *field_label*.

        The label is normalized before querying.  If the field is sensitive
        and a ``SafetyController`` is available, the stored value is
        decrypted before returning.

        Returns ``None`` when no matching entry exists.
        """
        key = normalize_label(field_label)
        if not key:
            return None

        entry = (
            self._session.query(LearnedFieldAnswer)
            .filter(
                LearnedFieldAnswer.applicant_id == self._applicant_id,
                LearnedFieldAnswer.field_label_pattern == key,
            )
            .first()
        )
        if entry is None:
            return None

        # Update last_used timestamp
        entry.last_used = datetime.now(timezone.utc)
        self._session.flush()

        value = entry.answer_value

        # Decrypt if sensitive and safety controller is available
        if _is_sensitive(key) and self._safety is not None:
            try:
                value = self._safety.decrypt_sensitive(value)
            except Exception:
                logger.warning(
                    "Failed to decrypt sensitive field '%s' for applicant '%s'. "
                    "Returning raw value.",
                    key,
                    self._applicant_id,
                )

        return value

    def store(
        self, field_label: str, answer: str, confidence: str = "high"
    ) -> None:
        """Store (or update) an answer for *field_label*.

        The label is normalized before storage.  If the field is sensitive
        and a ``SafetyController`` is available, the answer is encrypted
        before persisting.

        Performs an upsert: if an entry for the same applicant + normalized
        label already exists, its ``answer_value``, ``confidence``, and
        ``last_used`` are updated.
        """
        key = normalize_label(field_label)
        if not key:
            logger.warning("Attempted to store answer with empty field label — skipped.")
            return

        value = answer

        # Encrypt if sensitive and safety controller is available
        if _is_sensitive(key) and self._safety is not None:
            value = self._safety.encrypt_sensitive(answer)

        existing = (
            self._session.query(LearnedFieldAnswer)
            .filter(
                LearnedFieldAnswer.applicant_id == self._applicant_id,
                LearnedFieldAnswer.field_label_pattern == key,
            )
            .first()
        )

        if existing is not None:
            existing.answer_value = value
            existing.confidence = confidence
            existing.last_used = datetime.now(timezone.utc)
            logger.debug(
                "Updated field memory: applicant=%s key='%s'",
                self._applicant_id,
                key,
            )
        else:
            entry = LearnedFieldAnswer(
                applicant_id=self._applicant_id,
                field_label_pattern=key,
                answer_value=value,
                confidence=confidence,
            )
            self._session.add(entry)
            logger.debug(
                "Stored new field memory: applicant=%s key='%s'",
                self._applicant_id,
                key,
            )

        self._session.flush()

    def all_entries(self) -> list[dict]:
        """Return all field memory entries for this applicant as dicts.

        Sensitive values are decrypted if a ``SafetyController`` is
        available.  Each dict contains: ``field_label``, ``answer``,
        ``confidence``, ``created_at``, ``last_used``.
        """
        rows = (
            self._session.query(LearnedFieldAnswer)
            .filter(LearnedFieldAnswer.applicant_id == self._applicant_id)
            .order_by(LearnedFieldAnswer.field_label_pattern)
            .all()
        )

        results: list[dict] = []
        for row in rows:
            value = row.answer_value
            if _is_sensitive(row.field_label_pattern) and self._safety is not None:
                try:
                    value = self._safety.decrypt_sensitive(value)
                except Exception:
                    logger.warning(
                        "Failed to decrypt sensitive field '%s' for applicant '%s' "
                        "in all_entries(). Returning raw value.",
                        row.field_label_pattern,
                        self._applicant_id,
                    )

            results.append(
                {
                    "field_label": row.field_label_pattern,
                    "answer": value,
                    "confidence": row.confidence,
                    "created_at": row.created_at,
                    "last_used": row.last_used,
                }
            )

        return results
