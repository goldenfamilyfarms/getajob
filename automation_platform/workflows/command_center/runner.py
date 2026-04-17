"""Command Center workflow runner.

Implements the WorkflowRunner protocol: aggregate → prioritize →
compose → publish Notion (upsert by date) → optionally email.

Supports regeneration throughout the day, updating existing Notion page.
Shows "No data available" for sections where producer workflow hasn't run.

Validates: Requirements 29.1, 29.2, 29.3, 29.4, 29.5
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from automation_platform.core.models import WorkflowRun
from automation_platform.core.retry import StepResult, WorkflowStatus
from automation_platform.core.workflow_runner import CheckpointManager
from automation_platform.workflows.command_center.aggregator import (
    CommandCenterData,
    aggregate_command_center_data,
)
from automation_platform.workflows.command_center.models import CommandCenterOutput

logger = logging.getLogger("autoplatform.command_center")


class CommandCenterWorkflowRunner:
    """Orchestrates the Command Center workflow.

    Pipeline steps:

    1. **Aggregate** — Query DB for open tasks, study status, job
       pipeline, reminders, unfinished work.
    2. **Prioritize** — Synthesize priorities from aggregated data.
    3. **Compose** — Generate markdown command center page.
    4. **Publish** — Upsert Notion page by date (placeholder).
    5. **Email** — Optionally send digest (placeholder).
    """

    workflow_name: str = "command_center"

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
        """Execute the command center pipeline.

        Parameters
        ----------
        config:
            Optional dict with keys:
            - ``"target_date"`` (str): ISO date string. Defaults to today.
            - ``"send_email"`` (bool): Whether to send email digest.
        """
        config = config or {}
        target_date_str = config.get("target_date")
        send_email = config.get("send_email", False)

        if target_date_str:
            target_date = date.fromisoformat(target_date_str)
        else:
            target_date = date.today()

        logger.info("Starting command center for %s", target_date.isoformat())

        workflow_run = self._create_workflow_run()
        run_id = workflow_run.id

        try:
            # Step 1: Aggregate
            data = aggregate_command_center_data(self._session, target_date)

            # Step 2: Compose markdown
            markdown = self._compose_markdown(data)

            # Step 3: Write artifact
            artifact_paths = self._write_artifacts(markdown, target_date)

            # Step 4: Upsert DB record by date
            output = self._upsert_output(target_date)

            # Step 5: Notion sync (placeholder)
            logger.info("Notion sync placeholder — not yet implemented")

            # Step 6: Email (placeholder)
            if send_email:
                logger.info(
                    "Email delivery requested for %s (placeholder — not yet implemented)",
                    target_date.isoformat(),
                )

            self._finalize_workflow_run(workflow_run, WorkflowStatus.SUCCESS)

            return StepResult(
                status=WorkflowStatus.SUCCESS,
                message=f"Command center generated for {target_date.isoformat()}",
                data={
                    "run_id": run_id,
                    "output_id": output.id,
                    "target_date": target_date.isoformat(),
                    "artifact_paths": artifact_paths,
                },
            )

        except Exception as exc:
            logger.exception("Command center failed: %s", exc)
            self._finalize_workflow_run(
                workflow_run, WorkflowStatus.FAILED, error=str(exc)
            )
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=f"Command center failed: {exc}",
                data={"run_id": run_id},
            )

    async def resume(self, run_id: str) -> StepResult:
        """Resume is equivalent to a rerun for the command center."""
        logger.info("Resuming command center run_id=%s (rerun)", run_id)
        return await self.run()

    def get_checkpoints(self, run_id: str) -> list[str]:
        """Return completed step names for a workflow run."""
        return self._checkpoint_mgr.get_completed_steps(int(run_id))

    # -- Internal helpers ---------------------------------------------------

    def _compose_markdown(self, data: CommandCenterData) -> str:
        """Compose a markdown command center page from aggregated data."""
        lines = [
            f"# Command Center — {data.target_date.isoformat()}\n",
        ]

        for section in [
            data.priorities,
            data.study_status,
            data.job_pipeline,
            data.reminders,
            data.unfinished_work,
            data.follow_ups,
            data.deep_work,
        ]:
            lines.append(f"\n## {section.title}\n")
            if section.items:
                for item in section.items:
                    lines.append(f"- {item}")
            else:
                lines.append("_No data available._")

        return "\n".join(lines)

    def _upsert_output(self, target_date: date) -> CommandCenterOutput:
        """Create or update a CommandCenterOutput for the target date."""
        existing = (
            self._session.query(CommandCenterOutput)
            .filter_by(target_date=target_date)
            .first()
        )

        if existing:
            logger.info(
                "Regeneration detected for %s — updating existing output id=%d",
                target_date.isoformat(),
                existing.id,
            )
            existing.generated_at = datetime.now(timezone.utc)
            output = existing
        else:
            output = CommandCenterOutput(target_date=target_date)
            self._session.add(output)

        self._session.commit()
        logger.info(
            "Recorded CommandCenterOutput id=%d for %s",
            output.id,
            target_date.isoformat(),
        )
        return output

    def _write_artifacts(
        self, markdown: str, target_date: date
    ) -> list[str]:
        """Write command center artifact to disk."""
        if not self._output_dir:
            return []

        self._output_dir.mkdir(parents=True, exist_ok=True)
        filename = f"command_center_{target_date.isoformat()}.md"
        path = self._output_dir / filename
        path.write_text(markdown, encoding="utf-8")
        logger.debug("Wrote command center artifact: %s", path)
        return [str(path)]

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
