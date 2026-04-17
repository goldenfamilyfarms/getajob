"""LinkedIn workflow DB models.

SQLAlchemy models for Job, ApplicationAttempt, LearnedFieldAnswer,
and SubmissionLedgerEntry. Migrated from pw_autofill/report.py and
pw_autofill/ledger.py into ORM-backed persistence.

Also provides a ``SubmissionLedger`` service class that wraps
DB-backed duplicate checking and recording, including migration of
legacy JSON ledger data.

All models use SQLAlchemy 2.0 ``Mapped`` / ``mapped_column`` style,
inheriting from the shared ``Base`` in ``automation_platform.core.models``.

Validates: Requirements 31.1, 31.2, 31.3, 31.4, 31.5
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship

from automation_platform.core.models import Base

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------


def _utcnow() -> datetime:
    """Return the current UTC datetime (timezone-aware)."""
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Job — Req 31.1
# ---------------------------------------------------------------------------


class Job(Base):
    """A discovered job posting.

    Stores company, role, URL, source, work mode, discovery date, and
    current pipeline stage.  ``job_url`` is unique to prevent duplicate
    job records from repeated scraping runs.
    """

    __tablename__ = "job"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    company: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[str] = mapped_column(String(256), nullable=False)
    job_url: Mapped[str] = mapped_column(String(2048), nullable=False, unique=True)
    source: Mapped[str] = mapped_column(
        String(64), nullable=False, default="linkedin"
    )
    work_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unknown"
    )
    discovery_date: Mapped[datetime] = mapped_column(nullable=False, default=_utcnow)
    pipeline_stage: Mapped[str] = mapped_column(
        String(64), nullable=False, default="saved"
    )

    # Relationships
    application_attempts: Mapped[list[ApplicationAttempt]] = relationship(
        "ApplicationAttempt",
        back_populates="job",
        cascade="all, delete-orphan",
    )
    submission_ledger_entries: Mapped[list[SubmissionLedgerEntry]] = relationship(
        "SubmissionLedgerEntry",
        back_populates="job",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index("ix_job_company", "company"),
        Index("ix_job_pipeline_stage", "pipeline_stage"),
        Index("ix_job_source", "source"),
        Index("ix_job_discovery_date", "discovery_date"),
    )


# ---------------------------------------------------------------------------
# ApplicationAttempt — Req 31.2
# ---------------------------------------------------------------------------


class ApplicationAttempt(Base):
    """Record of a single application attempt for a job.

    Tracks the applicant, apply type (Easy Apply / external ATS), outcome,
    and metadata such as whether login was required, an account was created,
    and a resume was attached.
    """

    __tablename__ = "application_attempt"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(
        ForeignKey("job.id"), nullable=False
    )
    applicant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    apply_type: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # "easy_apply", "external_ats"
    timestamp: Mapped[datetime] = mapped_column(nullable=False, default=_utcnow)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )
    failure_reason: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    login_required: Mapped[bool] = mapped_column(nullable=False, default=False)
    account_created: Mapped[bool] = mapped_column(nullable=False, default=False)
    resume_attached: Mapped[bool] = mapped_column(nullable=False, default=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    screenshot_path: Mapped[str | None] = mapped_column(
        String(1024), nullable=True, default=None
    )

    # Relationship back to Job
    job: Mapped[Job] = relationship("Job", back_populates="application_attempts")

    __table_args__ = (
        Index("ix_application_attempt_job_id", "job_id"),
        Index("ix_application_attempt_applicant_id", "applicant_id"),
        Index("ix_application_attempt_status", "status"),
        Index("ix_application_attempt_timestamp", "timestamp"),
    )


# ---------------------------------------------------------------------------
# LearnedFieldAnswer — Req 31.3
# ---------------------------------------------------------------------------


class LearnedFieldAnswer(Base):
    """Persistent store of field answers discovered during job applications.

    Keyed by ``applicant_id`` + ``field_label_pattern``.  Standalone model
    with no FK to Job — answers are reusable across all applications for
    a given applicant.
    """

    __tablename__ = "learned_field_answer"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    applicant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    field_label_pattern: Mapped[str] = mapped_column(String(512), nullable=False)
    answer_value: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[str] = mapped_column(
        String(32), nullable=False, default="high"
    )
    created_at: Mapped[datetime] = mapped_column(nullable=False, default=_utcnow)
    last_used: Mapped[datetime] = mapped_column(nullable=False, default=_utcnow)

    __table_args__ = (
        UniqueConstraint(
            "applicant_id",
            "field_label_pattern",
            name="uq_learned_field_applicant_pattern",
        ),
        Index("ix_learned_field_applicant_id", "applicant_id"),
        Index(
            "ix_learned_field_applicant_pattern",
            "applicant_id",
            "field_label_pattern",
        ),
    )


# ---------------------------------------------------------------------------
# SubmissionLedgerEntry — Req 31.4
# ---------------------------------------------------------------------------


class SubmissionLedgerEntry(Base):
    """Persistent submission ledger entry.

    Migrated from the JSON-based ``SubmissionLedger`` in ``pw_autofill/ledger.py``.
    Each entry records a submitted application with enough denormalized data
    for quick duplicate checks (``job_url``) and human-readable listing
    (``job_title``, ``company``).
    """

    __tablename__ = "submission_ledger_entry"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(
        ForeignKey("job.id"), nullable=False
    )
    job_title: Mapped[str] = mapped_column(String(256), nullable=False)
    company: Mapped[str] = mapped_column(String(256), nullable=False)
    apply_type: Mapped[str] = mapped_column(String(32), nullable=False)
    job_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(nullable=False, default=_utcnow)

    # Relationship back to Job
    job: Mapped[Job] = relationship(
        "Job", back_populates="submission_ledger_entries"
    )

    __table_args__ = (
        Index("ix_submission_ledger_job_id", "job_id"),
        Index("ix_submission_ledger_job_url", "job_url"),
        Index("ix_submission_ledger_timestamp", "timestamp"),
    )


# ---------------------------------------------------------------------------
# SubmissionLedger — Req 31.4, 15.10 (service class)
# ---------------------------------------------------------------------------


class SubmissionLedger:
    """DB-backed submission ledger replacing the JSON-based ``pw_autofill/ledger.py``.

    Provides the same public interface (``contains``, ``record``,
    ``all_entries``) but persists data via SQLAlchemy instead of a JSON
    file.  Full implementation (including JSON migration) is completed
    in task 3.8.

    Parameters
    ----------
    session:
        An active SQLAlchemy ``Session`` used for all queries and writes.
    """

    def __init__(self, session: Session) -> None:
        self._session = session

    def contains(self, job_url: str) -> bool:
        """Return ``True`` if *job_url* already has a ledger entry."""
        entry = (
            self._session.query(SubmissionLedgerEntry)
            .filter(SubmissionLedgerEntry.job_url == job_url)
            .first()
        )
        return entry is not None

    def record(
        self,
        job_id: int,
        job_title: str,
        company: str,
        apply_type: str,
        job_url: str,
    ) -> SubmissionLedgerEntry:
        """Create a new ledger entry and flush to the session.

        The caller is responsible for committing the session.
        """
        entry = SubmissionLedgerEntry(
            job_id=job_id,
            job_title=job_title,
            company=company,
            apply_type=apply_type,
            job_url=job_url,
        )
        self._session.add(entry)
        self._session.flush()
        return entry

    def all_entries(self) -> list[SubmissionLedgerEntry]:
        """Return all ledger entries ordered by timestamp descending."""
        return (
            self._session.query(SubmissionLedgerEntry)
            .order_by(SubmissionLedgerEntry.timestamp.desc())
            .all()
        )

    def migrate_from_json(self, json_path: Path) -> dict[str, int]:
        """Migrate entries from a legacy JSON ledger file into the DB.

        The JSON format (from ``pw_autofill/ledger.py``) is a dict keyed
        by ``job_id`` where each value has keys: ``job_id``, ``job_title``,
        ``company``, ``apply_type``, ``job_url``, ``timestamp``.

        For each entry the method:

        1. Skips entries whose ``job_url`` already exists in the DB ledger.
        2. Finds or creates a ``Job`` record for the ``job_url``.
        3. Creates a ``SubmissionLedgerEntry`` linked to that ``Job``.

        The caller is responsible for committing the session.

        Parameters
        ----------
        json_path:
            Path to the legacy JSON ledger file.

        Returns
        -------
        dict[str, int]
            Counts: ``{"migrated": N, "skipped": N, "total": N}``.
        """
        if not json_path.exists():
            logger.warning("JSON ledger file not found: %s", json_path)
            return {"migrated": 0, "skipped": 0, "total": 0}

        try:
            raw = json.loads(json_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            logger.error("Failed to read JSON ledger %s: %s", json_path, exc)
            return {"migrated": 0, "skipped": 0, "total": 0}

        if not isinstance(raw, dict):
            logger.error("Unexpected JSON ledger format (expected dict): %s", json_path)
            return {"migrated": 0, "skipped": 0, "total": 0}

        migrated = 0
        skipped = 0
        total = len(raw)

        for _key, entry_data in raw.items():
            if not isinstance(entry_data, dict):
                logger.warning("Skipping non-dict entry: %s", _key)
                skipped += 1
                continue

            job_url = entry_data.get("job_url", "")
            if not job_url:
                logger.warning("Skipping entry with empty job_url: %s", _key)
                skipped += 1
                continue

            # Skip if already in the DB ledger
            if self.contains(job_url):
                logger.debug("Skipping already-migrated entry: %s", job_url)
                skipped += 1
                continue

            # Find or create a Job record for this URL
            job = (
                self._session.query(Job)
                .filter(Job.job_url == job_url)
                .first()
            )
            if job is None:
                # Parse timestamp from the JSON entry
                ts = _parse_legacy_timestamp(entry_data.get("timestamp"))
                job = Job(
                    company=entry_data.get("company", "Unknown"),
                    role=entry_data.get("job_title", "Unknown"),
                    job_url=job_url,
                    source="linkedin",
                    work_mode="unknown",
                    discovery_date=ts,
                    pipeline_stage="applied",
                )
                self._session.add(job)
                self._session.flush()  # Assign job.id

            # Parse timestamp for the ledger entry
            ts = _parse_legacy_timestamp(entry_data.get("timestamp"))

            entry = SubmissionLedgerEntry(
                job_id=job.id,
                job_title=entry_data.get("job_title", "Unknown"),
                company=entry_data.get("company", "Unknown"),
                apply_type=entry_data.get("apply_type", "unknown"),
                job_url=job_url,
                timestamp=ts,
            )
            self._session.add(entry)
            migrated += 1

        if migrated > 0:
            self._session.flush()

        logger.info(
            "JSON ledger migration complete: %d migrated, %d skipped, %d total",
            migrated,
            skipped,
            total,
        )
        return {"migrated": migrated, "skipped": skipped, "total": total}


def _parse_legacy_timestamp(value: str | None) -> datetime:
    """Parse an ISO 8601 timestamp string from the legacy JSON ledger.

    Falls back to the current UTC time if the value is missing or
    unparseable.
    """
    if not value:
        return datetime.now(timezone.utc)
    try:
        dt = datetime.fromisoformat(value)
        # Ensure timezone-aware
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (ValueError, TypeError):
        logger.warning("Unparseable timestamp '%s', using current UTC time", value)
        return datetime.now(timezone.utc)
