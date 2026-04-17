"""Tests for LinkedIn workflow DB models.

Validates: Requirements 31.1, 31.2, 31.3, 31.4, 31.5
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from automation_platform.core.models import Base
from automation_platform.workflows.linkedin.models import (
    ApplicationAttempt,
    Job,
    LearnedFieldAnswer,
    SubmissionLedger,
    SubmissionLedgerEntry,
)


@pytest.fixture()
def session() -> Session:
    """In-memory SQLite session with all tables created."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    sess = factory()
    yield sess
    sess.close()
    engine.dispose()


@pytest.fixture()
def sample_job(session: Session) -> Job:
    """Insert and return a sample Job row."""
    job = Job(
        company="Acme Corp",
        role="Backend Engineer",
        job_url="https://example.com/jobs/1",
        source="linkedin",
        work_mode="remote",
    )
    session.add(job)
    session.commit()
    return job


# ---------------------------------------------------------------------------
# Job — Req 31.1
# ---------------------------------------------------------------------------


class TestJob:
    def test_create_with_defaults(self, session: Session) -> None:
        job = Job(
            company="TestCo",
            role="SWE",
            job_url="https://example.com/j/1",
        )
        session.add(job)
        session.commit()

        assert job.id is not None
        assert job.source == "linkedin"
        assert job.work_mode == "unknown"
        assert job.pipeline_stage == "saved"
        assert isinstance(job.discovery_date, datetime)

    def test_job_url_unique(self, session: Session) -> None:
        url = "https://example.com/j/unique"
        session.add(Job(company="A", role="R", job_url=url))
        session.commit()
        session.add(Job(company="B", role="R2", job_url=url))
        with pytest.raises(Exception):
            session.commit()

    def test_relationships_empty_by_default(self, sample_job: Job) -> None:
        assert sample_job.application_attempts == []
        assert sample_job.submission_ledger_entries == []


# ---------------------------------------------------------------------------
# ApplicationAttempt — Req 31.2
# ---------------------------------------------------------------------------


class TestApplicationAttempt:
    def test_create_with_fk(self, session: Session, sample_job: Job) -> None:
        attempt = ApplicationAttempt(
            job_id=sample_job.id,
            applicant_id="derrick",
            apply_type="easy_apply",
        )
        session.add(attempt)
        session.commit()

        assert attempt.id is not None
        assert attempt.status == "pending"
        assert attempt.login_required is False
        assert attempt.account_created is False
        assert attempt.resume_attached is False
        assert isinstance(attempt.timestamp, datetime)

    def test_relationship_back_to_job(self, session: Session, sample_job: Job) -> None:
        attempt = ApplicationAttempt(
            job_id=sample_job.id,
            applicant_id="andre",
            apply_type="external_ats",
            status="submitted",
            login_required=True,
            resume_attached=True,
            notes="Went smoothly",
        )
        session.add(attempt)
        session.commit()

        assert attempt.job.id == sample_job.id
        session.refresh(sample_job)
        assert len(sample_job.application_attempts) == 1

    def test_cascade_delete(self, session: Session, sample_job: Job) -> None:
        session.add(
            ApplicationAttempt(
                job_id=sample_job.id,
                applicant_id="derrick",
                apply_type="easy_apply",
            )
        )
        session.commit()
        session.delete(sample_job)
        session.commit()
        assert session.query(ApplicationAttempt).count() == 0


# ---------------------------------------------------------------------------
# LearnedFieldAnswer — Req 31.3
# ---------------------------------------------------------------------------


class TestLearnedFieldAnswer:
    def test_create_with_defaults(self, session: Session) -> None:
        answer = LearnedFieldAnswer(
            applicant_id="derrick",
            field_label_pattern="work_authorization",
            answer_value="Yes",
        )
        session.add(answer)
        session.commit()

        assert answer.id is not None
        assert answer.confidence == "high"
        assert isinstance(answer.created_at, datetime)
        assert isinstance(answer.last_used, datetime)

    def test_unique_constraint(self, session: Session) -> None:
        kwargs = dict(
            applicant_id="derrick",
            field_label_pattern="sponsorship",
            answer_value="No",
        )
        session.add(LearnedFieldAnswer(**kwargs))
        session.commit()
        session.add(LearnedFieldAnswer(**kwargs))
        with pytest.raises(Exception):
            session.commit()

    def test_different_applicants_same_pattern(self, session: Session) -> None:
        session.add(
            LearnedFieldAnswer(
                applicant_id="derrick",
                field_label_pattern="salary",
                answer_value="120000",
            )
        )
        session.add(
            LearnedFieldAnswer(
                applicant_id="andre",
                field_label_pattern="salary",
                answer_value="130000",
            )
        )
        session.commit()
        assert session.query(LearnedFieldAnswer).count() == 2


# ---------------------------------------------------------------------------
# SubmissionLedgerEntry — Req 31.4
# ---------------------------------------------------------------------------


class TestSubmissionLedgerEntry:
    def test_create_with_fk(self, session: Session, sample_job: Job) -> None:
        entry = SubmissionLedgerEntry(
            job_id=sample_job.id,
            job_title="Backend Engineer",
            company="Acme Corp",
            apply_type="easy_apply",
            job_url="https://example.com/jobs/1",
        )
        session.add(entry)
        session.commit()

        assert entry.id is not None
        assert isinstance(entry.timestamp, datetime)
        assert entry.job.id == sample_job.id

    def test_cascade_delete(self, session: Session, sample_job: Job) -> None:
        session.add(
            SubmissionLedgerEntry(
                job_id=sample_job.id,
                job_title="BE",
                company="Acme",
                apply_type="easy_apply",
                job_url="https://example.com/jobs/1",
            )
        )
        session.commit()
        session.delete(sample_job)
        session.commit()
        assert session.query(SubmissionLedgerEntry).count() == 0


# ---------------------------------------------------------------------------
# SubmissionLedger (service class) — Req 31.4, 15.10
# ---------------------------------------------------------------------------


class TestSubmissionLedger:
    def test_contains_false_when_empty(self, session: Session) -> None:
        ledger = SubmissionLedger(session)
        assert ledger.contains("https://example.com/j/999") is False

    def test_record_and_contains(self, session: Session, sample_job: Job) -> None:
        ledger = SubmissionLedger(session)
        url = "https://example.com/jobs/1"
        ledger.record(
            job_id=sample_job.id,
            job_title="Backend Engineer",
            company="Acme Corp",
            apply_type="easy_apply",
            job_url=url,
        )
        session.commit()
        assert ledger.contains(url) is True

    def test_all_entries_ordered_desc(self, session: Session, sample_job: Job) -> None:
        ledger = SubmissionLedger(session)
        ledger.record(
            job_id=sample_job.id,
            job_title="Role A",
            company="Co A",
            apply_type="easy_apply",
            job_url="https://example.com/a",
        )
        ledger.record(
            job_id=sample_job.id,
            job_title="Role B",
            company="Co B",
            apply_type="external_ats",
            job_url="https://example.com/b",
        )
        session.commit()

        entries = ledger.all_entries()
        assert len(entries) == 2
        # Most recent first
        assert entries[0].timestamp >= entries[1].timestamp

    def test_record_returns_entry(self, session: Session, sample_job: Job) -> None:
        ledger = SubmissionLedger(session)
        entry = ledger.record(
            job_id=sample_job.id,
            job_title="SWE",
            company="TestCo",
            apply_type="easy_apply",
            job_url="https://example.com/x",
        )
        assert isinstance(entry, SubmissionLedgerEntry)
        assert entry.job_title == "SWE"


# ---------------------------------------------------------------------------
# SubmissionLedger.migrate_from_json — Req 31.4, 15.10
# ---------------------------------------------------------------------------


class TestSubmissionLedgerMigrateFromJson:
    """Tests for migrating legacy JSON ledger data into the DB."""

    @staticmethod
    def _write_json(path, data) -> None:
        """Helper to write JSON ledger data to a file."""
        import json

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def test_migrate_basic(self, session: Session, tmp_path) -> None:
        """Migrate a simple two-entry JSON ledger."""
        json_path = tmp_path / "ledger.json"
        self._write_json(
            json_path,
            {
                "job_001": {
                    "job_id": "job_001",
                    "job_title": "SWE",
                    "company": "Acme",
                    "apply_type": "easy_apply",
                    "job_url": "https://example.com/j/1",
                    "timestamp": "2024-06-01T12:00:00+00:00",
                },
                "job_002": {
                    "job_id": "job_002",
                    "job_title": "DevOps",
                    "company": "Globex",
                    "apply_type": "external",
                    "job_url": "https://example.com/j/2",
                    "timestamp": "2024-06-02T14:30:00+00:00",
                },
            },
        )

        ledger = SubmissionLedger(session)
        result = ledger.migrate_from_json(json_path)
        session.commit()

        assert result["migrated"] == 2
        assert result["skipped"] == 0
        assert result["total"] == 2

        # Entries are now in the DB
        assert ledger.contains("https://example.com/j/1") is True
        assert ledger.contains("https://example.com/j/2") is True

        # Job records were created
        assert session.query(Job).count() == 2

    def test_migrate_skips_existing_entries(self, session: Session, tmp_path) -> None:
        """Entries whose job_url already exists in the DB are skipped."""
        # Pre-populate a Job + ledger entry
        job = Job(
            company="Acme",
            role="SWE",
            job_url="https://example.com/j/1",
        )
        session.add(job)
        session.commit()

        ledger = SubmissionLedger(session)
        ledger.record(
            job_id=job.id,
            job_title="SWE",
            company="Acme",
            apply_type="easy_apply",
            job_url="https://example.com/j/1",
        )
        session.commit()

        json_path = tmp_path / "ledger.json"
        self._write_json(
            json_path,
            {
                "job_001": {
                    "job_id": "job_001",
                    "job_title": "SWE",
                    "company": "Acme",
                    "apply_type": "easy_apply",
                    "job_url": "https://example.com/j/1",
                    "timestamp": "2024-06-01T12:00:00+00:00",
                },
                "job_002": {
                    "job_id": "job_002",
                    "job_title": "DevOps",
                    "company": "Globex",
                    "apply_type": "external",
                    "job_url": "https://example.com/j/2",
                    "timestamp": "2024-06-02T14:30:00+00:00",
                },
            },
        )

        result = ledger.migrate_from_json(json_path)
        session.commit()

        assert result["migrated"] == 1
        assert result["skipped"] == 1
        assert result["total"] == 2

        # Only 2 ledger entries total (1 pre-existing + 1 migrated)
        assert len(ledger.all_entries()) == 2

    def test_migrate_reuses_existing_job_record(
        self, session: Session, tmp_path
    ) -> None:
        """If a Job with the same job_url exists, reuse it instead of creating a new one."""
        job = Job(
            company="Acme",
            role="SWE",
            job_url="https://example.com/j/1",
        )
        session.add(job)
        session.commit()
        original_job_id = job.id

        json_path = tmp_path / "ledger.json"
        self._write_json(
            json_path,
            {
                "job_001": {
                    "job_id": "job_001",
                    "job_title": "SWE",
                    "company": "Acme",
                    "apply_type": "easy_apply",
                    "job_url": "https://example.com/j/1",
                    "timestamp": "2024-06-01T12:00:00+00:00",
                },
            },
        )

        ledger = SubmissionLedger(session)
        result = ledger.migrate_from_json(json_path)
        session.commit()

        assert result["migrated"] == 1
        # Only 1 Job record — the existing one was reused
        assert session.query(Job).count() == 1

        entry = ledger.all_entries()[0]
        assert entry.job_id == original_job_id

    def test_migrate_nonexistent_file(self, session: Session, tmp_path) -> None:
        """Gracefully handle a missing JSON file."""
        ledger = SubmissionLedger(session)
        result = ledger.migrate_from_json(tmp_path / "does_not_exist.json")

        assert result == {"migrated": 0, "skipped": 0, "total": 0}

    def test_migrate_invalid_json(self, session: Session, tmp_path) -> None:
        """Gracefully handle a malformed JSON file."""
        json_path = tmp_path / "bad.json"
        json_path.write_text("not valid json {{{", encoding="utf-8")

        ledger = SubmissionLedger(session)
        result = ledger.migrate_from_json(json_path)

        assert result == {"migrated": 0, "skipped": 0, "total": 0}

    def test_migrate_empty_ledger(self, session: Session, tmp_path) -> None:
        """An empty JSON dict produces zero migrations."""
        json_path = tmp_path / "empty.json"
        self._write_json(json_path, {})

        ledger = SubmissionLedger(session)
        result = ledger.migrate_from_json(json_path)

        assert result == {"migrated": 0, "skipped": 0, "total": 0}

    def test_migrate_preserves_timestamp(self, session: Session, tmp_path) -> None:
        """Migrated entries preserve the original timestamp from JSON."""
        json_path = tmp_path / "ledger.json"
        self._write_json(
            json_path,
            {
                "job_001": {
                    "job_id": "job_001",
                    "job_title": "SWE",
                    "company": "Acme",
                    "apply_type": "easy_apply",
                    "job_url": "https://example.com/j/1",
                    "timestamp": "2024-01-15T09:30:00+00:00",
                },
            },
        )

        ledger = SubmissionLedger(session)
        ledger.migrate_from_json(json_path)
        session.commit()

        entry = ledger.all_entries()[0]
        assert entry.timestamp.year == 2024
        assert entry.timestamp.month == 1
        assert entry.timestamp.day == 15

    def test_migrate_entry_with_empty_job_url_skipped(
        self, session: Session, tmp_path
    ) -> None:
        """Entries with empty or missing job_url are skipped."""
        json_path = tmp_path / "ledger.json"
        self._write_json(
            json_path,
            {
                "bad_entry": {
                    "job_id": "bad",
                    "job_title": "SWE",
                    "company": "Acme",
                    "apply_type": "easy_apply",
                    "job_url": "",
                    "timestamp": "2024-06-01T12:00:00+00:00",
                },
            },
        )

        ledger = SubmissionLedger(session)
        result = ledger.migrate_from_json(json_path)

        assert result["migrated"] == 0
        assert result["skipped"] == 1

    def test_migrate_idempotent(self, session: Session, tmp_path) -> None:
        """Running migration twice on the same file produces no duplicates."""
        json_path = tmp_path / "ledger.json"
        self._write_json(
            json_path,
            {
                "job_001": {
                    "job_id": "job_001",
                    "job_title": "SWE",
                    "company": "Acme",
                    "apply_type": "easy_apply",
                    "job_url": "https://example.com/j/1",
                    "timestamp": "2024-06-01T12:00:00+00:00",
                },
            },
        )

        ledger = SubmissionLedger(session)

        result1 = ledger.migrate_from_json(json_path)
        session.commit()
        assert result1["migrated"] == 1

        result2 = ledger.migrate_from_json(json_path)
        session.commit()
        assert result2["migrated"] == 0
        assert result2["skipped"] == 1

        # Still only 1 entry
        assert len(ledger.all_entries()) == 1
        assert session.query(Job).count() == 1
