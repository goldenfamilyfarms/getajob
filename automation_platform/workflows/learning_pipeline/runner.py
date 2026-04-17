"""Learning Pipeline workflow runner.

Implements the WorkflowRunner protocol: ingest → generate study units →
generate reading plan → sync to Notion → track progress.

Validates: Requirements 22.1, 22.2, 22.3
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
from automation_platform.workflows.learning_pipeline.models import StudyUnit
from automation_platform.workflows.learning_pipeline.study_generator import (
    ReadingPlan,
    StudyMaterial,
    generate_reading_plan,
    generate_study_units,
)

logger = logging.getLogger("autoplatform.learning_pipeline")


class LearningPipelineWorkflowRunner:
    """Orchestrates the Learning Pipeline workflow.

    Pipeline steps:

    1. **Ingest** — Gather materials from processed books, chunks,
       NotebookLM outputs, and manual notes.
    2. **Generate** — Create study units from ingested materials.
    3. **Plan** — Generate a reading plan from study units.
    4. **Sync** — Publish study units and plan to Notion (placeholder).
    5. **Track** — Record progress state (placeholder).
    """

    workflow_name: str = "learning_pipeline"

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
        """Execute the full learning pipeline.

        Parameters
        ----------
        config:
            Optional dict with keys:
            - ``"materials"`` (list[dict]): Study material descriptors.
            - ``"plan_title"`` (str): Title for the reading plan.
            - ``"source_type"`` (str): Filter for reading plan generation.
            - ``"source_id"`` (str): Filter for reading plan generation.
        """
        config = config or {}
        plan_title = config.get("plan_title", "Reading Plan")

        logger.info("Starting learning pipeline")

        workflow_run = self._create_workflow_run()
        run_id = workflow_run.id

        try:
            # Step 1: Ingest — build materials list
            raw_materials = config.get("materials", [])
            materials = [
                StudyMaterial(
                    source_type=m.get("source_type", "manual_note"),
                    source_id=m.get("source_id", ""),
                    unit_type=m.get("unit_type", "section"),
                    content_summary=m.get("content_summary", ""),
                )
                for m in raw_materials
            ]

            # Step 2: Generate study units
            new_units = generate_study_units(self._session, materials)
            self._session.commit()

            # Step 3: Generate reading plan
            reading_plan = generate_reading_plan(
                self._session,
                title=plan_title,
                source_type=config.get("source_type"),
                source_id=config.get("source_id"),
            )

            # Step 4: Write artifacts
            artifact_paths = self._write_artifacts(reading_plan)

            # Step 5: Notion sync (placeholder)
            logger.info("Notion sync placeholder — not yet implemented")

            self._finalize_workflow_run(workflow_run, WorkflowStatus.SUCCESS)

            total_units = (
                self._session.query(StudyUnit).count()
            )

            return StepResult(
                status=WorkflowStatus.SUCCESS,
                message=(
                    f"Learning pipeline completed: {len(new_units)} new units, "
                    f"{total_units} total, plan '{reading_plan.title}' "
                    f"with {len(reading_plan.unit_ids)} units"
                ),
                data={
                    "run_id": run_id,
                    "new_units": len(new_units),
                    "total_units": total_units,
                    "plan_title": reading_plan.title,
                    "plan_units": len(reading_plan.unit_ids),
                    "estimated_hours": reading_plan.estimated_hours,
                    "artifact_paths": artifact_paths,
                },
            )

        except Exception as exc:
            logger.exception("Learning pipeline failed: %s", exc)
            self._finalize_workflow_run(
                workflow_run, WorkflowStatus.FAILED, error=str(exc)
            )
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=f"Learning pipeline failed: {exc}",
                data={"run_id": run_id},
            )

    async def resume(self, run_id: str) -> StepResult:
        """Resume is equivalent to a rerun for the learning pipeline."""
        logger.info("Resuming learning pipeline run_id=%s (rerun)", run_id)
        return await self.run()

    def get_checkpoints(self, run_id: str) -> list[str]:
        """Return completed step names for a workflow run."""
        return self._checkpoint_mgr.get_completed_steps(int(run_id))

    # -- Internal helpers ---------------------------------------------------

    def _write_artifacts(self, plan: ReadingPlan) -> list[str]:
        """Write reading plan artifact to disk if output_dir is configured."""
        if not self._output_dir:
            return []

        self._output_dir.mkdir(parents=True, exist_ok=True)
        filename = f"reading_plan_{plan.title.replace(' ', '_').lower()}.md"
        path = self._output_dir / filename

        lines = [
            f"# {plan.title}\n",
            f"Estimated time: {plan.estimated_hours:.1f} hours\n",
            f"Total units: {len(plan.unit_ids)}\n",
            "\n## Study Units\n",
        ]
        for i, uid in enumerate(plan.unit_ids, 1):
            lines.append(f"{i}. Unit #{uid}")

        path.write_text("\n".join(lines), encoding="utf-8")
        logger.debug("Wrote reading plan artifact: %s", path)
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
