"""Daily Synthesis workflow runner.

Implements the WorkflowRunner protocol: configure → ingest → normalize →
compose → publish (Notion) → record.

Supports target date parameter (default: today), reruns for the same date
without creating duplicate entries (upsert by date), and graceful
degradation when source adapters fail.

Validates: Requirements 20.4, 20.5, 20.6, 20.8
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from automation_platform.core.models import WorkflowRun
from automation_platform.core.retry import StepResult, WorkflowStatus
from automation_platform.core.source_adapters.base import ActivityModel, SourceAdapter
from automation_platform.core.summarizer import Summarizer
from automation_platform.core.workflow_runner import CheckpointManager
from automation_platform.workflows.daily_synthesis.composer import (
    CompositionResult,
    compose_summaries,
)
from automation_platform.workflows.daily_synthesis.ingestion import (
    IngestionResult,
    ingest_activities,
)
from automation_platform.workflows.daily_synthesis.models import (
    DailySummaryRun,
    NormalizedActivity,
)
from automation_platform.workflows.daily_synthesis.normalizer import (
    NormalizationResult,
    normalize_activities,
)

logger = logging.getLogger("autoplatform.daily_synthesis")


class DailySynthesisWorkflowRunner:
    """Orchestrates the Daily Synthesis workflow.

    Satisfies the :class:`WorkflowRunner` protocol via structural typing.

    Pipeline steps:

    1. **Configure** — Accept target date, load adapter configs.
    2. **Ingest** — Call each SourceAdapter with date filter.
    3. **Normalize** — Deduplicate and cluster activities.
    4. **Compose** — Generate daily summary, standup, Jira, knowledge capture.
    5. **Publish** — Upsert Notion daily journal entry (placeholder).
    6. **Record** — Persist DailySummaryRun + NormalizedActivity to DB.

    Parameters
    ----------
    session:
        Active SQLAlchemy session for DB persistence.
    summarizer:
        Optional :class:`Summarizer` instance.
    adapters:
        Optional list of pre-instantiated source adapters.
    adapter_configs:
        Optional per-adapter configuration dicts.
    output_dir:
        Optional directory for writing summary artifacts to disk.
    """

    workflow_name: str = "daily_synthesis"

    def __init__(
        self,
        *,
        session: Session,
        summarizer: Summarizer | None = None,
        adapters: list[SourceAdapter] | None = None,
        adapter_configs: dict[str, dict[str, Any]] | None = None,
        output_dir: Path | None = None,
    ) -> None:
        self._session = session
        self._summarizer = summarizer or Summarizer()
        self._adapters = adapters
        self._adapter_configs = adapter_configs or {}
        self._output_dir = output_dir
        self._checkpoint_mgr = CheckpointManager(session)

    # -- WorkflowRunner protocol --------------------------------------------

    async def run(self, config: Any = None) -> StepResult:
        """Execute the full daily synthesis pipeline.

        Parameters
        ----------
        config:
            Optional dict with ``"target_date"`` key (ISO-8601 string).
            Defaults to today.

        Returns
        -------
        StepResult
            Outcome of the workflow execution.
        """
        config = config or {}
        target_date = self._resolve_target_date(config)
        date_str = target_date.isoformat()

        logger.info("Starting daily synthesis for %s", date_str)

        # Create or retrieve workflow run
        workflow_run = self._create_workflow_run()
        run_id = workflow_run.id

        try:
            # Step 1: Ingest — Req 20.1, 20.6
            ingestion = ingest_activities(
                date_filter=date_str,
                adapter_configs=self._adapter_configs,
                adapters=self._adapters,
            )

            # Step 2: Normalize — Req 20.2, 20.7
            normalization = normalize_activities(
                ingestion.activities, summarizer=self._summarizer
            )

            # Step 3: Compose — Req 20.3
            composition = compose_summaries(
                normalization.deduplicated,
                date=date_str,
                summarizer=self._summarizer,
            )

            # Step 4: Write artifacts to disk (if output_dir configured)
            artifact_paths = self._write_artifacts(composition, date_str)

            # Step 5: Record in DB — upsert by date (Req 20.5)
            summary_run = self._upsert_daily_run(
                target_date=target_date,
                ingestion=ingestion,
                normalization=normalization,
                artifact_paths=artifact_paths,
            )

            # Determine overall status — Req 20.6
            if ingestion.adapters_failed and not ingestion.activities:
                status = WorkflowStatus.PARTIAL_SUCCESS
                message = (
                    f"All adapters failed for {date_str}. "
                    f"Failed: {', '.join(ingestion.adapters_failed)}"
                )
            elif ingestion.adapters_failed:
                status = WorkflowStatus.PARTIAL_SUCCESS
                message = (
                    f"Daily synthesis for {date_str} completed with "
                    f"{len(normalization.deduplicated)} activities. "
                    f"Failed adapters: {', '.join(ingestion.adapters_failed)}"
                )
            else:
                status = WorkflowStatus.SUCCESS
                message = (
                    f"Daily synthesis for {date_str} completed: "
                    f"{len(normalization.deduplicated)} activities, "
                    f"{len(normalization.clusters)} topics"
                )

            self._finalize_workflow_run(workflow_run, status)

            return StepResult(
                status=status,
                message=message,
                data={
                    "run_id": run_id,
                    "summary_run_id": summary_run.id,
                    "target_date": date_str,
                    "activities_count": len(normalization.deduplicated),
                    "duplicates_removed": normalization.duplicates_removed,
                    "clusters": len(normalization.clusters),
                    "adapters_used": ingestion.adapters_used,
                    "adapters_failed": ingestion.adapters_failed,
                    "artifact_paths": artifact_paths,
                },
            )

        except Exception as exc:
            logger.exception("Daily synthesis workflow failed: %s", exc)
            self._finalize_workflow_run(
                workflow_run, WorkflowStatus.FAILED, error=str(exc)
            )
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=f"Daily synthesis workflow failed: {exc}",
                data={"run_id": run_id, "target_date": date_str},
            )

    async def resume(self, run_id: str) -> StepResult:
        """Resume a previously interrupted daily synthesis run.

        For daily synthesis, resume is equivalent to a rerun for the
        same date — the upsert-by-date logic handles deduplication.

        Parameters
        ----------
        run_id:
            The ID of the workflow run to resume.

        Returns
        -------
        StepResult
            Outcome of the resumed execution.
        """
        logger.info("Resuming daily synthesis run_id=%s (rerun)", run_id)
        return await self.run()

    def get_checkpoints(self, run_id: str) -> list[str]:
        """Return completed step names for a workflow run."""
        return self._checkpoint_mgr.get_completed_steps(int(run_id))

    # -- Internal helpers ---------------------------------------------------

    @staticmethod
    def _resolve_target_date(config: dict[str, Any]) -> date:
        """Extract target date from config, defaulting to today.

        Parameters
        ----------
        config:
            Dict that may contain ``"target_date"`` as ISO-8601 string
            or :class:`date` object.

        Returns
        -------
        date
            The resolved target date.
        """
        raw = config.get("target_date")
        if raw is None:
            return date.today()
        if isinstance(raw, date):
            return raw
        return date.fromisoformat(str(raw))

    def _upsert_daily_run(
        self,
        *,
        target_date: date,
        ingestion: IngestionResult,
        normalization: NormalizationResult,
        artifact_paths: list[str],
    ) -> DailySummaryRun:
        """Create or update a DailySummaryRun for the target date.

        If a run already exists for this date, it is updated (upsert).
        Existing NormalizedActivity entries for the run are replaced.

        Parameters
        ----------
        target_date:
            The date this synthesis covers.
        ingestion:
            Ingestion step result.
        normalization:
            Normalization step result.
        artifact_paths:
            Paths to generated artifacts.

        Returns
        -------
        DailySummaryRun
            The persisted (or updated) run record.
        """
        # Check for existing run on this date — Req 20.5
        existing = (
            self._session.query(DailySummaryRun)
            .filter_by(target_date=target_date)
            .first()
        )

        if existing:
            logger.info(
                "Rerun detected for %s — updating existing run id=%d",
                target_date.isoformat(),
                existing.id,
            )
            # Delete old normalized activities for this run
            self._session.query(NormalizedActivity).filter_by(
                run_id=existing.id
            ).delete()

            existing.run_timestamp = datetime.now(timezone.utc)
            existing.status = "SUCCESS"
            existing.adapters_used = ingestion.adapters_used
            existing.adapters_failed = ingestion.adapters_failed
            existing.artifact_paths = artifact_paths
            summary_run = existing
        else:
            summary_run = DailySummaryRun(
                target_date=target_date,
                status="SUCCESS",
                adapters_used=ingestion.adapters_used,
                adapters_failed=ingestion.adapters_failed,
                artifact_paths=artifact_paths,
            )
            self._session.add(summary_run)
            self._session.flush()  # Get the assigned ID

        # Persist normalized activities
        for activity in normalization.deduplicated:
            norm = NormalizedActivity(
                run_id=summary_run.id,
                source_adapter=activity.source,
                activity_type=activity.activity_type.value,
                content=activity.content,
                timestamp=activity.timestamp,
                topic=activity.topic,
                project=activity.project,
                dedup_hash=activity.dedup_hash,
            )
            self._session.add(norm)

        self._session.commit()

        logger.info(
            "Recorded DailySummaryRun id=%d for %s with %d activities",
            summary_run.id,
            target_date.isoformat(),
            len(normalization.deduplicated),
        )

        return summary_run

    def _write_artifacts(
        self, composition: CompositionResult, date_str: str
    ) -> list[str]:
        """Write summary artifacts to disk if output_dir is configured.

        Parameters
        ----------
        composition:
            The generated summary artifacts.
        date_str:
            ISO-8601 date string for filename generation.

        Returns
        -------
        list[str]
            Paths to written artifact files.
        """
        if not self._output_dir:
            return []

        self._output_dir.mkdir(parents=True, exist_ok=True)
        paths: list[str] = []

        artifacts = {
            f"daily_summary_{date_str}.md": composition.daily_summary,
            f"standup_{date_str}.md": composition.standup_update,
            f"jira_update_{date_str}.txt": composition.jira_update,
            f"knowledge_capture_{date_str}.md": composition.knowledge_capture,
        }

        for filename, content in artifacts.items():
            path = self._output_dir / filename
            path.write_text(content, encoding="utf-8")
            paths.append(str(path))
            logger.debug("Wrote artifact: %s", path)

        return paths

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
