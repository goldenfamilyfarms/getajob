"""Notion Sync workflow runner.

Implements the WorkflowRunner protocol: read pending sync queue entries →
dispatch to NotionPublisher via SyncEngine → update sync state → record
results.

Validates: Requirements 19.1–19.6, 35.5
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from automation_platform.core.models import WorkflowRun
from automation_platform.core.notion import NotionPublisher
from automation_platform.core.retry import RetryHandler, StepResult, WorkflowStatus
from automation_platform.core.workflow_runner import CheckpointManager
from automation_platform.workflows.notion_sync.sync_engine import SyncEngine

logger = logging.getLogger("autoplatform.notion_sync")


class NotionSyncWorkflowRunner:
    """Orchestrates the Notion Sync workflow.

    Satisfies the :class:`WorkflowRunner` protocol via structural typing.

    Pipeline:

    1. **Read Queue** — Query pending NotionSyncQueue entries.
    2. **Process** — Dispatch each entry to NotionPublisher via SyncEngine.
    3. **Record** — Update sync state and audit log.

    Parameters
    ----------
    session:
        Active SQLAlchemy session for DB persistence.
    publisher:
        Configured :class:`NotionPublisher` instance.
    retry_handler:
        Optional :class:`RetryHandler` for retries.
    """

    workflow_name: str = "notion_sync"

    def __init__(
        self,
        *,
        session: Session,
        publisher: NotionPublisher,
        retry_handler: RetryHandler | None = None,
    ) -> None:
        self._session = session
        self._publisher = publisher
        self._retry = retry_handler or RetryHandler(max_retries=3, backoff_base=2.0)
        self._checkpoint_mgr = CheckpointManager(session)
        self._engine = SyncEngine(
            session=session,
            publisher=publisher,
            retry_handler=self._retry,
        )

    # -- WorkflowRunner protocol --------------------------------------------

    async def run(self, config: Any = None) -> StepResult:
        """Execute the Notion Sync workflow.

        Processes all pending entries in the NotionSyncQueue.

        Parameters
        ----------
        config:
            Optional override config (unused).

        Returns
        -------
        StepResult
            Outcome of the sync run.
        """
        workflow_run = self._create_workflow_run()
        run_id = workflow_run.id

        logger.info("Starting notion_sync workflow run_id=%s", run_id)

        try:
            result = await self._engine.process_pending()

            # Checkpoint the sync run
            self._checkpoint_mgr.record_checkpoint(
                run_id=run_id,
                step_name="process_pending",
                status=result.status.value,
                data=result.data,
            )

            self._finalize_workflow_run(workflow_run, result.status)

            result.data = result.data or {}
            result.data["run_id"] = run_id

            return result

        except Exception as exc:
            logger.exception("Notion sync workflow failed: %s", exc)
            self._finalize_workflow_run(
                workflow_run, WorkflowStatus.FAILED, error=str(exc)
            )
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=f"Notion sync workflow failed: {exc}",
                data={"run_id": run_id},
            )

    async def resume(self, run_id: str) -> StepResult:
        """Resume a previously interrupted Notion Sync workflow run.

        Since the sync engine processes all pending entries, resuming
        is equivalent to running again — any entries that were already
        completed will be skipped by the incremental sync check.

        Parameters
        ----------
        run_id:
            The ID of the workflow run to resume.

        Returns
        -------
        StepResult
            Outcome of the resumed execution.
        """
        int_run_id = int(run_id)
        last_checkpoint = self._checkpoint_mgr.get_last_checkpoint(int_run_id)

        if last_checkpoint is None:
            logger.warning(
                "No checkpoint found for run_id=%s — starting fresh", run_id
            )
            return await self.run()

        logger.info(
            "Resuming run_id=%s from checkpoint '%s'",
            run_id,
            last_checkpoint.step_name,
        )

        # For notion_sync, resume is effectively a re-run of pending entries
        workflow_run = (
            self._session.query(WorkflowRun)
            .filter_by(id=int_run_id)
            .first()
        )
        if workflow_run is None:
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=f"WorkflowRun with id={run_id} not found",
            )

        workflow_run.status = "RUNNING"
        self._session.commit()

        try:
            result = await self._engine.process_pending()

            self._checkpoint_mgr.record_checkpoint(
                run_id=int_run_id,
                step_name="process_pending_resume",
                status=result.status.value,
                data=result.data,
            )

            self._finalize_workflow_run(workflow_run, result.status)

            result.data = result.data or {}
            result.data["run_id"] = int_run_id
            result.data["resumed_from"] = last_checkpoint.step_name

            return result

        except Exception as exc:
            logger.exception("Notion sync resume failed: %s", exc)
            self._finalize_workflow_run(
                workflow_run, WorkflowStatus.FAILED, error=str(exc)
            )
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=f"Notion sync resume failed: {exc}",
                data={"run_id": int_run_id},
            )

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
