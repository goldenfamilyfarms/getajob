"""Weekly Review workflow runner.

Implements the WorkflowRunner protocol: ingest → group → generate →
publish Notion → optionally email.

Supports target week parameter (default: current week), reruns that
update existing reviews rather than creating duplicates.

Validates: Requirements 24.1, 24.2, 24.3, 24.4, 24.5, 24.6
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from automation_platform.core.models import WorkflowRun
from automation_platform.core.retry import StepResult, WorkflowStatus
from automation_platform.core.summarizer import Summarizer
from automation_platform.core.workflow_runner import CheckpointManager
from automation_platform.workflows.weekly_review.aggregator import (
    WeeklyAggregation,
    aggregate_week_data,
    current_iso_week,
)
from automation_platform.workflows.weekly_review.models import WeeklyReview

logger = logging.getLogger("autoplatform.weekly_review")


class WeeklyReviewWorkflowRunner:
    """Orchestrates the Weekly Review workflow.

    Satisfies the :class:`WorkflowRunner` protocol via structural typing.

    Pipeline steps:

    1. **Ingest** — Query DB for daily summaries, meetings, activities.
    2. **Group** — Cluster by theme/project.
    3. **Generate** — Weekly summary, wins, blockers, carryover,
       priorities, reflection.
    4. **Publish** — Upsert Notion weekly review page (placeholder).
    5. **Email** — Optionally send digest (placeholder).

    Parameters
    ----------
    session:
        Active SQLAlchemy session for DB persistence.
    summarizer:
        Optional :class:`Summarizer` instance.
    output_dir:
        Optional directory for writing summary artifacts to disk.
    """

    workflow_name: str = "weekly_review"

    def __init__(
        self,
        *,
        session: Session,
        summarizer: Summarizer | None = None,
        output_dir: Path | None = None,
    ) -> None:
        self._session = session
        self._summarizer = summarizer or Summarizer()
        self._output_dir = output_dir
        self._checkpoint_mgr = CheckpointManager(session)

    # -- WorkflowRunner protocol --------------------------------------------

    async def run(self, config: Any = None) -> StepResult:
        """Execute the full weekly review pipeline.

        Parameters
        ----------
        config:
            Optional dict with keys:
            - ``"target_week"`` (str): ISO week string (e.g. "2024-W15").
              Defaults to current week.
            - ``"send_email"`` (bool): Whether to send email digest.

        Returns
        -------
        StepResult
            Outcome of the workflow execution.
        """
        config = config or {}
        target_week = config.get("target_week") or current_iso_week()
        send_email = config.get("send_email", False)

        logger.info("Starting weekly review for %s", target_week)

        # Create workflow run record
        workflow_run = self._create_workflow_run()
        run_id = workflow_run.id

        try:
            # Step 1: Aggregate — Req 24.1
            aggregation = aggregate_week_data(self._session, target_week)

            # Step 2: Generate — Req 24.3
            summary_md = self._generate_weekly_markdown(aggregation)

            # Step 3: Write artifacts
            artifact_paths = self._write_artifacts(summary_md, target_week)

            # Step 4: Record — upsert by week (Req 24.5)
            review = self._upsert_weekly_review(
                target_week=target_week,
                artifact_paths=artifact_paths,
            )

            # Step 5: Email (placeholder) — Req 24.4
            if send_email:
                logger.info(
                    "Email delivery requested for %s (placeholder — not yet implemented)",
                    target_week,
                )

            self._finalize_workflow_run(workflow_run, WorkflowStatus.SUCCESS)

            return StepResult(
                status=WorkflowStatus.SUCCESS,
                message=(
                    f"Weekly review for {target_week} completed: "
                    f"{len(aggregation.daily_summaries)} daily summaries, "
                    f"{len(aggregation.meetings)} meetings, "
                    f"{len(aggregation.activities_by_project)} projects"
                ),
                data={
                    "run_id": run_id,
                    "review_id": review.id,
                    "target_week": target_week,
                    "daily_summaries_count": len(aggregation.daily_summaries),
                    "meetings_count": len(aggregation.meetings),
                    "projects_count": len(aggregation.activities_by_project),
                    "action_items_count": len(aggregation.action_items),
                    "blockers_count": len(aggregation.blockers),
                    "carryover_count": len(aggregation.carryover),
                    "artifact_paths": artifact_paths,
                },
            )

        except Exception as exc:
            logger.exception("Weekly review workflow failed: %s", exc)
            self._finalize_workflow_run(
                workflow_run, WorkflowStatus.FAILED, error=str(exc)
            )
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=f"Weekly review workflow failed: {exc}",
                data={"run_id": run_id, "target_week": target_week},
            )

    async def resume(self, run_id: str) -> StepResult:
        """Resume is equivalent to a rerun for weekly reviews."""
        logger.info("Resuming weekly review run_id=%s (rerun)", run_id)
        return await self.run()

    def get_checkpoints(self, run_id: str) -> list[str]:
        """Return completed step names for a workflow run."""
        return self._checkpoint_mgr.get_completed_steps(int(run_id))

    # -- Internal helpers ---------------------------------------------------

    def _generate_weekly_markdown(
        self, aggregation: WeeklyAggregation
    ) -> str:
        """Generate a markdown weekly review from aggregated data.

        Uses the Summarizer for the weekly summary structure, then
        appends meeting notes, action items, and reflection sections.

        Parameters
        ----------
        aggregation:
            Aggregated data for the target week.

        Returns
        -------
        str
            Markdown-formatted weekly review.
        """
        # Build daily summary strings for the Summarizer
        daily_summary_strs: list[str] = []
        for run in aggregation.daily_summaries:
            paths = run.artifact_paths or []
            if paths:
                # Use first artifact path content if available
                daily_summary_strs.append(
                    f"### {run.target_date.isoformat()}\n"
                    f"Status: {run.status} | Artifacts: {len(paths)}"
                )
            else:
                daily_summary_strs.append(
                    f"### {run.target_date.isoformat()}\n"
                    f"Status: {run.status}"
                )

        # Build extras for the Summarizer
        extras: dict[str, list[str]] = {}

        if aggregation.wins:
            extras["wins"] = aggregation.wins

        if aggregation.blockers:
            extras["blockers"] = aggregation.blockers

        if aggregation.carryover:
            extras["carryover"] = aggregation.carryover

        # Generate base summary via Summarizer — Req 24.3
        summary = self._summarizer.generate_weekly_summary(
            daily_summaries=daily_summary_strs,
            extras=extras if extras else None,
        )

        # Append project breakdown
        lines: list[str] = [summary]

        if aggregation.activities_by_project:
            lines.append("\n## Projects\n")
            for project, acts in sorted(aggregation.activities_by_project.items()):
                lines.append(f"\n### {project}\n")
                for act in acts[:10]:  # Cap per project
                    lines.append(f"- [{act['type']}] {act['content']}")

        # Append meeting notes
        if aggregation.meetings:
            lines.append("\n## Meetings\n")
            for mtg in aggregation.meetings:
                lines.append(
                    f"- **{mtg.title}** ({mtg.meeting_date.isoformat()}) "
                    f"— {mtg.meeting_type}"
                )

        # Append action items
        if aggregation.action_items:
            lines.append("\n## Action Items\n")
            for ai in aggregation.action_items:
                owner_tag = f" (@{ai.owner})" if ai.owner else ""
                status_tag = f" [{ai.status}]"
                lines.append(f"- {ai.description}{owner_tag}{status_tag}")

        # Reflection placeholder — Req 24.3
        lines.append("\n## Reflection\n")
        lines.append("_Add your weekly reflection here._\n")

        # Priorities placeholder — Req 24.3
        lines.append("\n## Next Week Priorities\n")
        lines.append("_Add next week's priorities here._\n")

        return "\n".join(lines)

    def _upsert_weekly_review(
        self,
        *,
        target_week: str,
        artifact_paths: list[str],
    ) -> WeeklyReview:
        """Create or update a WeeklyReview for the target week.

        If a review already exists for this week, it is updated (upsert).

        Parameters
        ----------
        target_week:
            ISO week string (e.g. ``"2024-W15"``).
        artifact_paths:
            Paths to generated artifacts.

        Returns
        -------
        WeeklyReview
            The persisted (or updated) review record.
        """
        existing = (
            self._session.query(WeeklyReview)
            .filter_by(target_week=target_week)
            .first()
        )

        if existing:
            logger.info(
                "Rerun detected for %s — updating existing review id=%d",
                target_week,
                existing.id,
            )
            existing.run_timestamp = datetime.now(timezone.utc)
            existing.status = "SUCCESS"
            existing.artifact_paths = artifact_paths
            review = existing
        else:
            review = WeeklyReview(
                target_week=target_week,
                status="SUCCESS",
                artifact_paths=artifact_paths,
            )
            self._session.add(review)

        self._session.commit()

        logger.info(
            "Recorded WeeklyReview id=%d for %s",
            review.id,
            target_week,
        )
        return review

    def _write_artifacts(
        self, summary_md: str, target_week: str
    ) -> list[str]:
        """Write weekly review artifact to disk if output_dir is configured."""
        if not self._output_dir:
            return []

        self._output_dir.mkdir(parents=True, exist_ok=True)
        filename = f"weekly_review_{target_week}.md"
        path = self._output_dir / filename
        path.write_text(summary_md, encoding="utf-8")
        logger.debug("Wrote weekly review artifact: %s", path)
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
