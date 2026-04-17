"""Job Search OS workflow runner.

Implements the WorkflowRunner protocol: ingest → deduplicate → track
pipeline stages → maintain follow-up queue → sync to Notion.

Validates: Requirements 23.1, 23.4, 23.5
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
from automation_platform.workflows.job_search_os.deduplicator import (
    deduplicate_jobs,
    link_to_linkedin_results,
)
from automation_platform.workflows.linkedin.models import Job

logger = logging.getLogger("autoplatform.job_search_os")


class JobSearchOSWorkflowRunner:
    """Orchestrates the Job Search OS workflow.

    Pipeline steps:

    1. **Ingest** — Query DB for all job records.
    2. **Deduplicate** — Remove duplicate jobs by composite key.
    3. **Link** — Link to LinkedIn Workflow application results.
    4. **Follow-up** — Identify jobs needing follow-up action.
    5. **Sync** — Publish pipeline state to Notion (placeholder).
    """

    workflow_name: str = "job_search_os"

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
        """Execute the full job search OS pipeline."""
        config = config or {}

        logger.info("Starting job search OS pipeline")

        workflow_run = self._create_workflow_run()
        run_id = workflow_run.id

        try:
            # Step 1: Ingest — query all jobs
            all_jobs = self._session.query(Job).all()
            logger.info("Ingested %d job records", len(all_jobs))

            # Step 2: Deduplicate
            unique_jobs = deduplicate_jobs(self._session, all_jobs)

            # Step 3: Link to LinkedIn results
            linked_count = link_to_linkedin_results(self._session, unique_jobs)

            # Step 4: Follow-up queue — jobs in active stages needing action
            follow_up_stages = {
                "applied", "recruiter_contact", "interview_scheduled", "interviewing",
            }
            follow_up_jobs = [
                j for j in unique_jobs if j.pipeline_stage in follow_up_stages
            ]
            logger.info(
                "Follow-up queue: %d jobs in active stages", len(follow_up_jobs)
            )

            # Step 5: Write summary artifact
            artifact_paths = self._write_summary(unique_jobs, follow_up_jobs)

            # Step 6: Notion sync (placeholder)
            logger.info("Notion sync placeholder — not yet implemented")

            self._session.commit()
            self._finalize_workflow_run(workflow_run, WorkflowStatus.SUCCESS)

            return StepResult(
                status=WorkflowStatus.SUCCESS,
                message=(
                    f"Job search OS completed: {len(all_jobs)} total, "
                    f"{len(unique_jobs)} unique, {linked_count} linked, "
                    f"{len(follow_up_jobs)} in follow-up queue"
                ),
                data={
                    "run_id": run_id,
                    "total_jobs": len(all_jobs),
                    "unique_jobs": len(unique_jobs),
                    "linked_count": linked_count,
                    "follow_up_count": len(follow_up_jobs),
                    "artifact_paths": artifact_paths,
                },
            )

        except Exception as exc:
            logger.exception("Job search OS pipeline failed: %s", exc)
            self._finalize_workflow_run(
                workflow_run, WorkflowStatus.FAILED, error=str(exc)
            )
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=f"Job search OS pipeline failed: {exc}",
                data={"run_id": run_id},
            )

    async def resume(self, run_id: str) -> StepResult:
        """Resume is equivalent to a rerun for job search OS."""
        logger.info("Resuming job search OS run_id=%s (rerun)", run_id)
        return await self.run()

    def get_checkpoints(self, run_id: str) -> list[str]:
        """Return completed step names for a workflow run."""
        return self._checkpoint_mgr.get_completed_steps(int(run_id))

    # -- Internal helpers ---------------------------------------------------

    def _write_summary(
        self,
        unique_jobs: list[Job],
        follow_up_jobs: list[Job],
    ) -> list[str]:
        """Write a pipeline summary artifact to disk."""
        if not self._output_dir:
            return []

        self._output_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        path = self._output_dir / f"job_pipeline_summary_{ts}.md"

        lines = [
            "# Job Search Pipeline Summary\n",
            f"Total unique jobs: {len(unique_jobs)}\n",
            f"Follow-up queue: {len(follow_up_jobs)}\n",
            "\n## Pipeline Stage Breakdown\n",
        ]

        # Count by stage
        stage_counts: dict[str, int] = {}
        for job in unique_jobs:
            stage_counts[job.pipeline_stage] = (
                stage_counts.get(job.pipeline_stage, 0) + 1
            )
        for stage, count in sorted(stage_counts.items()):
            lines.append(f"- {stage}: {count}")

        if follow_up_jobs:
            lines.append("\n## Follow-Up Queue\n")
            for job in follow_up_jobs:
                lines.append(
                    f"- **{job.company}** — {job.role} [{job.pipeline_stage}]"
                )

        path.write_text("\n".join(lines), encoding="utf-8")
        logger.debug("Wrote pipeline summary: %s", path)
        return [str(path)]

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
