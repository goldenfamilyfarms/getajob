"""Tests for LinkedInWorkflowRunner.

Validates: Requirements 15.1, 15.2, 15.5, 15.6, 15.7, 15.8, 15.9
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from automation_platform.core.config import LinkedInConfig
from automation_platform.core.models import Base, Checkpoint, WorkflowRun
from automation_platform.core.retry import StepResult, WorkflowStatus
from automation_platform.workflows.linkedin.applicant import ApplicantConfig
from automation_platform.workflows.linkedin.models import ApplicationAttempt, Job
from automation_platform.workflows.linkedin.report_models import FillReport, FillResult
from automation_platform.workflows.linkedin.runner import (
    LinkedInState,
    LinkedInWorkflowRunner,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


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
def linkedin_config() -> LinkedInConfig:
    return LinkedInConfig(
        max_pages=1,
        max_scan=5,
        max_apply=2,
        max_submit=2,
        submit_delay=0.0,
        headless=True,
        us_only=False,
    )


@pytest.fixture()
def applicant_config() -> ApplicantConfig:
    return ApplicantConfig(
        first_name="Test",
        last_name="User",
        email="test@example.com",
        phone="555-0100",
        resume_path="/tmp/resume.pdf",
    )


@pytest.fixture()
def runner(
    session: Session,
    linkedin_config: LinkedInConfig,
    applicant_config: ApplicantConfig,
) -> LinkedInWorkflowRunner:
    from automation_platform.core.safety import SafetyController

    safety = SafetyController(dry_run=True, confirm_bypass=True)
    return LinkedInWorkflowRunner(
        linkedin_config=linkedin_config,
        applicant_config=applicant_config,
        session=session,
        safety=safety,
        recon_only=True,
        live_mode=False,
    )


def _make_recon_report(
    total_scanned: int = 3,
    total_filled: int = 0,
    total_submitted: int = 0,
) -> MagicMock:
    """Build a mock ReconReport with sensible defaults."""
    from automation_platform.workflows.linkedin.linkedin_pipeline import ReconReport

    report = ReconReport()
    report.total_scanned = total_scanned
    report.total_filled = total_filled
    report.total_submitted = total_submitted
    report.fill_reports = []
    report.applications = []
    return report


# ---------------------------------------------------------------------------
# Protocol conformance
# ---------------------------------------------------------------------------


class TestProtocolConformance:
    def test_has_workflow_name(self, runner: LinkedInWorkflowRunner) -> None:
        assert runner.workflow_name == "linkedin"

    def test_has_run_method(self, runner: LinkedInWorkflowRunner) -> None:
        assert callable(runner.run)

    def test_has_resume_method(self, runner: LinkedInWorkflowRunner) -> None:
        assert callable(runner.resume)

    def test_has_get_checkpoints_method(self, runner: LinkedInWorkflowRunner) -> None:
        assert callable(runner.get_checkpoints)


# ---------------------------------------------------------------------------
# LinkedInState enum — Req 15.2
# ---------------------------------------------------------------------------


class TestLinkedInState:
    def test_all_states_present(self) -> None:
        expected = [
            "DISCOVER_JOB",
            "OPEN_JOB",
            "CHECK_APPLICATION_TYPE",
            "HANDLE_AUTH",
            "START_APPLICATION",
            "FILL_FIELDS",
            "ATTACH_RESUME",
            "PROMPT_FOR_UNKNOWN_FIELD",
            "SAVE_FIELD_MEMORY",
            "REVIEW_BEFORE_SUBMIT",
            "SUBMIT_OR_STOP",
            "RECORD_RESULT",
            "NEXT_JOB",
        ]
        actual = [s.value for s in LinkedInState]
        assert actual == expected

    def test_state_is_string_enum(self) -> None:
        assert isinstance(LinkedInState.DISCOVER_JOB, str)
        assert LinkedInState.DISCOVER_JOB == "DISCOVER_JOB"


# ---------------------------------------------------------------------------
# Initialization
# ---------------------------------------------------------------------------


class TestRunnerInit:
    def test_creates_checkpoint_manager(self, runner: LinkedInWorkflowRunner) -> None:
        assert runner._checkpoint_mgr is not None

    def test_creates_retry_handler(self, runner: LinkedInWorkflowRunner) -> None:
        assert runner._retry is not None

    def test_creates_ledger(self, runner: LinkedInWorkflowRunner) -> None:
        assert runner._ledger is not None

    def test_creates_field_memory(self, runner: LinkedInWorkflowRunner) -> None:
        assert runner._field_memory is not None


# ---------------------------------------------------------------------------
# WorkflowRun DB persistence
# ---------------------------------------------------------------------------


class TestWorkflowRunPersistence:
    def test_create_workflow_run(
        self, runner: LinkedInWorkflowRunner, session: Session
    ) -> None:
        wf_run = runner._create_workflow_run()
        assert wf_run.id is not None
        assert wf_run.workflow_name == "linkedin"
        assert wf_run.status == "RUNNING"

        db_run = session.query(WorkflowRun).filter_by(id=wf_run.id).first()
        assert db_run is not None
        assert db_run.workflow_name == "linkedin"

    def test_finalize_workflow_run_success(
        self, runner: LinkedInWorkflowRunner, session: Session
    ) -> None:
        wf_run = runner._create_workflow_run()
        runner._finalize_workflow_run(wf_run, WorkflowStatus.SUCCESS)

        session.refresh(wf_run)
        assert wf_run.status == "SUCCESS"
        assert wf_run.end_time is not None
        assert wf_run.error_details is None

    def test_finalize_workflow_run_failed(
        self, runner: LinkedInWorkflowRunner, session: Session
    ) -> None:
        wf_run = runner._create_workflow_run()
        runner._finalize_workflow_run(
            wf_run, WorkflowStatus.FAILED, error="Browser crashed"
        )

        session.refresh(wf_run)
        assert wf_run.status == "FAILED"
        assert wf_run.end_time is not None
        assert wf_run.error_details == "Browser crashed"


# ---------------------------------------------------------------------------
# Application result recording — Req 15.8
# ---------------------------------------------------------------------------


class TestRecordApplicationResults:
    def test_records_fill_reports_as_attempts(
        self, runner: LinkedInWorkflowRunner, session: Session
    ) -> None:
        from automation_platform.workflows.linkedin.linkedin_pipeline import (
            ApplicationRecon,
            LinkedInJob,
            ReconReport,
        )

        job = LinkedInJob(
            title="SWE",
            company="Acme",
            location="Remote",
            url="https://linkedin.com/jobs/view/123/",
            apply_type="easy_apply",
        )
        app_recon = ApplicationRecon(job=job)

        fill = FillReport(
            job_url="https://linkedin.com/jobs/view/123/",
            site_name="LinkedIn",
            timestamp="2024-01-01T00:00:00",
            results=[
                FillResult(field_name="first_name", status="success"),
            ],
            submit_status="dry_run",
        )

        report = ReconReport()
        report.applications = [app_recon]
        report.fill_reports = [fill]

        runner._record_application_results(run_id=1, report=report)

        attempts = session.query(ApplicationAttempt).all()
        assert len(attempts) == 1
        assert attempts[0].applicant_id == "test@example.com"
        assert attempts[0].apply_type == "easy_apply"
        assert attempts[0].status == "dry_run"

    def test_creates_job_record_if_missing(
        self, runner: LinkedInWorkflowRunner, session: Session
    ) -> None:
        from automation_platform.workflows.linkedin.linkedin_pipeline import (
            ApplicationRecon,
            LinkedInJob,
            ReconReport,
        )

        job = LinkedInJob(
            title="DevOps",
            company="Globex",
            location="NYC",
            url="https://linkedin.com/jobs/view/456/",
            apply_type="external",
        )
        app_recon = ApplicationRecon(job=job)

        fill = FillReport(
            job_url="https://linkedin.com/jobs/view/456/",
            site_name="Greenhouse",
            timestamp="2024-01-01T00:00:00",
            results=[],
            submit_status="submitted",
        )

        report = ReconReport()
        report.applications = [app_recon]
        report.fill_reports = [fill]

        runner._record_application_results(run_id=1, report=report)

        db_job = session.query(Job).filter_by(
            job_url="https://linkedin.com/jobs/view/456/"
        ).first()
        assert db_job is not None
        assert db_job.company == "Globex"
        assert db_job.role == "DevOps"


# ---------------------------------------------------------------------------
# Report generation — Req 15.9
# ---------------------------------------------------------------------------


class TestReportGeneration:
    def test_fallback_report_generation(
        self, runner: LinkedInWorkflowRunner, tmp_path
    ) -> None:
        runner._report_dir = tmp_path
        report = _make_recon_report(total_scanned=5, total_filled=2)

        path = runner._generate_reports(report)

        assert path is not None
        assert path.exists()
        assert path.suffix == ".json"

        import json

        data = json.loads(path.read_text())
        assert data["workflow"] == "linkedin"
        assert data["total_scanned"] == 5
        assert data["total_filled"] == 2


# ---------------------------------------------------------------------------
# get_checkpoints
# ---------------------------------------------------------------------------


class TestGetCheckpoints:
    def test_returns_empty_for_unknown_run(
        self, runner: LinkedInWorkflowRunner
    ) -> None:
        assert runner.get_checkpoints("999") == []

    def test_returns_completed_steps(
        self, runner: LinkedInWorkflowRunner, session: Session
    ) -> None:
        wf_run = runner._create_workflow_run()
        runner._checkpoint_mgr.record_checkpoint(
            run_id=wf_run.id,
            step_name="DISCOVER_JOB",
            status="SUCCESS",
        )
        runner._checkpoint_mgr.record_checkpoint(
            run_id=wf_run.id,
            step_name="RECORD_RESULT",
            status="SUCCESS",
        )

        steps = runner.get_checkpoints(str(wf_run.id))
        assert steps == ["DISCOVER_JOB", "RECORD_RESULT"]
