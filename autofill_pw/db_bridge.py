"""Optional database bridge for autofill_pw.

Conditionally imports SQLAlchemy. All public methods are safe to call
even when no DB is configured — they return None and log a warning.
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)


class DBBridge:
    """Optional database bridge for autofill_pw.

    All methods are safe to call even when no DB is configured —
    they return None and log a warning.
    """

    def __init__(self, db_url: str | None = None):
        self._session = None
        self._available: bool = False

        if db_url is None:
            logger.warning("DBBridge: no db_url provided — running without DB")
            return

        try:
            from sqlalchemy import create_engine
            from sqlalchemy.orm import Session

            engine = create_engine(db_url)
            self._session = Session(engine)
            self._available = True
            logger.info("DBBridge: connected to %s", db_url)
        except ImportError:
            logger.warning("DBBridge: SQLAlchemy not installed — running without DB")
        except Exception as exc:
            logger.warning("DBBridge: failed to connect — %s", exc)

    @property
    def available(self) -> bool:
        return self._available

    def upsert_job(
        self,
        company: str,
        role: str,
        job_url: str,
        source: str = "linkedin",
        pipeline_stage: str = "saved",
    ) -> int | None:
        """Insert or return existing Job. Returns job.id or None if no DB."""
        if not self._available or self._session is None:
            return None

        try:
            from automation_platform.workflows.linkedin.models import Job
            from sqlalchemy.exc import IntegrityError

            # Check for existing job
            existing = (
                self._session.query(Job)
                .filter(Job.job_url == job_url)
                .first()
            )
            if existing is not None:
                return existing.id

            # Insert new job
            job = Job(
                company=company,
                role=role,
                job_url=job_url,
                source=source,
                pipeline_stage=pipeline_stage,
            )
            self._session.add(job)
            try:
                self._session.flush()
            except IntegrityError:
                self._session.rollback()
                existing = (
                    self._session.query(Job)
                    .filter(Job.job_url == job_url)
                    .first()
                )
                return existing.id if existing else None

            self._session.commit()
            return job.id

        except Exception as exc:
            logger.error("DBBridge.upsert_job failed: %s", exc)
            try:
                self._session.rollback()
            except Exception:
                pass
            return None

    def record_attempt(
        self,
        job_id: int,
        applicant_id: str,
        apply_type: str,
        status: str,
        **metadata,
    ) -> None:
        """Write an ApplicationAttempt record."""
        if not self._available or self._session is None:
            return

        try:
            from automation_platform.workflows.linkedin.models import ApplicationAttempt

            attempt = ApplicationAttempt(
                job_id=job_id,
                applicant_id=applicant_id,
                apply_type=apply_type,
                status=status,
                login_required=metadata.get("login_required", False),
                account_created=metadata.get("account_created", False),
                resume_attached=metadata.get("resume_attached", False),
                failure_reason=metadata.get("failure_reason"),
                notes=metadata.get("notes"),
            )
            self._session.add(attempt)
            self._session.commit()

        except Exception as exc:
            logger.error("DBBridge.record_attempt failed: %s", exc)
            try:
                self._session.rollback()
            except Exception:
                pass

    def close(self) -> None:
        """Close the database session."""
        if self._session is not None:
            try:
                self._session.close()
            except Exception:
                pass
            self._session = None
            self._available = False
