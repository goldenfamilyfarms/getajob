"""Interview Prep workflow runner.

Implements the WorkflowRunner protocol: ingest from DB → generate →
sync to Notion → record.

Validates: Requirements 26.1, 26.2, 26.3, 26.4, 26.5
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from automation_platform.core.models import WorkflowRun
from automation_platform.core.retry import StepResult, WorkflowStatus
from automation_platform.core.workflow_runner import CheckpointManager
from automation_platform.workflows.interview_prep.generator import (
    PrepInput,
    generate_prep_artifacts,
)
from automation_platform.workflows.linkedin.models import Job

logger = logging.getLogger("autoplatform.interview_prep")


class InterviewPrepWorkflowRunner:
    """Orchestrates the Interview Prep workflow.

    Pipeline steps:

    1. **Ingest** — Read job and company context from DB.
    2. **Generate** — Create prep artifacts for the target job.
    3. **Sync** — Publish to Notion (placeholder).
    4. **Record** — Persist artifact records in DB.
    """

    workflow_name: str = "interview_prep"

    def __init__(
        self,
        *,
        session: Session,
        output_dir: Path | None = None,
    ) -> None:
        self._session = session
        self._output_dir = output_dir
        self._checkpoint_mgr = CheckpointManager(session)

    async def run(self, config: Any = None) -> StepResult:
        """Execute the interview prep pipeline.

        Parameters
        ----------
        config:
            Dict with keys:
            - ``"job_id"`` (int): Required. The job to prepare for.
            - ``"resume_text"`` (str): Optional resume content.
            - ``"recruiter_notes"`` (str): Optional recruiter notes.
            - ``"company_notes"`` (str): Optional company notes.
        """
        config = config or {}
        job_id = config.get("job_id")

        if not job_id:
            return StepResult(
                status=WorkflowStatus.FAILED,
                message="job_id is required in config",
            )

        logger.info("Starting interview prep for job_id=%s", job_id)

        workflow_run = self._create_workflow_run()
        run_id = workflow_run.id

        try:
            # Step 1: Ingest — read job context from DB
            job = self._session.query(Job).filter_by(id=job_id).first()
            if not job:
                self._finalize_workflow_run(
                    workflow_run, WorkflowStatus.FAILED,
                    error=f"Job id={job_id} not found",
                )
                return StepResult(
                    status=WorkflowStatus.FAILED,
                    message=f"Job id={job_id} not found in database",
                    data={"run_id": run_id},
                )

            # Step 2: Generate prep artifacts
            prep_input = PrepInput(
                job_id=job.id,
                company=job.company,
                role=job.role,
                recruiter_notes=config.get("recruiter_notes", ""),
                company_notes=config.get("company_notes", ""),
                resume_text=config.get("resume_text", ""),
                prior_feedback=config.get("prior_feedback", ""),
            )

            artifacts = generate_prep_artifacts(
                self._session,
                prep_input,
                output_dir=self._output_dir,
            )
            self._session.commit()

            # Step 3: Notion sync (placeholder)
            logger.info("Notion sync placeholder — not yet implemented")

            self._finalize_workflow_run(workflow_run, WorkflowStatus.SUCCESS)

            return StepResult(
                status=WorkflowStatus.SUCCESS,
                message=(
                    f"Interview prep completed for {job.company} — {job.role}: "
                    f"{len(artifacts)} artifacts generated"
                ),
                data={
                    "run_id": run_id,
                    "job_id": job.id,
                    "company": job.company,
                    "role": job.role,
                    "artifacts_count": len(artifacts),
                    "artifact_types": [a.artifact_type for a in artifacts],
                },
            )

        except Exception as exc:
            logger.exception("Interview prep failed: %s", exc)
            self._finalize_workflow_run(
                workflow_run, WorkflowStatus.FAILED, error=str(exc)
            )
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=f"Interview prep failed: {exc}",
                data={"run_id": run_id},
            )

    async def resume(self, run_id: str) -> StepResult:
        """Resume is equivalent to a rerun for interview prep."""
        logger.info("Resuming interview prep run_id=%s (rerun)", run_id)
        return await self.run()

    def get_checkpoints(self, run_id: str) -> list[str]:
        """Return completed step names for a workflow run."""
        return self._checkpoint_mgr.get_completed_steps(int(run_id))

    # -- DB helpers ---------------------------------------------------------

    def _create_workflow_run(self) -> WorkflowRun:
        """Create and persist a new WorkflowRun record."""
        workflow_run = WorkflowRun(
            workflow_name=self.workflow_name,
            status="RUNNING",
        )
        self._session.add(workflow_run)
        self._session.commit()
        logger.info("Created WorkflowRun id=%s", workflow_run.id)
        return workflow_run

    def _finalize_workflow_run(
        self,
        workflow_run: WorkflowRun,
        status: WorkflowStatus,
        *,
        error: str | None = None,
    ) -> None:
        """Update the WorkflowRun record with final status and end time."""
        workflow_run.status = status.value
        workflow_run.end_time = datetime.now(timezone.utc)
        if error:
            workflow_run.error_details = error
        self._session.commit()
        logger.info(
            "Finalized WorkflowRun id=%s status=%s",
            workflow_run.id,
            status.value,
        )
