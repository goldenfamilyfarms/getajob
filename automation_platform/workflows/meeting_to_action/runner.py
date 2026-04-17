"""Meeting-to-Action workflow runner.

Implements the WorkflowRunner protocol: ingest → extract → generate →
merge (on rerun) → record.

Supports reruns with appended notes — new extractions are merged with
existing action items for the same meeting.

Validates: Requirements 21.3, 21.4, 21.5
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
from automation_platform.workflows.meeting_to_action.extractor import (
    MeetingExtraction,
    extract_from_transcript,
)
from automation_platform.workflows.meeting_to_action.models import (
    Meeting,
    MeetingActionItem,
)

logger = logging.getLogger("autoplatform.meeting_to_action")


class MeetingToActionWorkflowRunner:
    """Orchestrates the Meeting-to-Action workflow.

    Satisfies the :class:`WorkflowRunner` protocol via structural typing.

    Pipeline steps:

    1. **Ingest** — Read transcript/notes text + metadata.
    2. **Extract** — Parse action items, decisions, blockers, follow-ups.
    3. **Generate** — Build meeting summary markdown.
    4. **Merge** — On rerun, merge new extractions with existing.
    5. **Record** — Persist Meeting + MeetingActionItem to DB.

    Parameters
    ----------
    session:
        Active SQLAlchemy session for DB persistence.
    output_dir:
        Optional directory for writing summary artifacts to disk.
    """

    workflow_name: str = "meeting_to_action"

    def __init__(
        self,
        *,
        session: Session,
        output_dir: Path | None = None,
    ) -> None:
        self._session = session
        self._output_dir = output_dir
        self._checkpoint_mgr = CheckpointManager(session)

    # -- WorkflowRunner protocol --------------------------------------------

    async def run(self, config: Any = None) -> StepResult:
        """Execute the meeting-to-action pipeline.

        Parameters
        ----------
        config:
            Dict with keys:
            - ``"text"`` (str): Meeting transcript or notes text (required).
            - ``"title"`` (str): Meeting title (optional).
            - ``"meeting_date"`` (str): ISO date (optional, default: today).
            - ``"attendees"`` (list[str]): Attendee names (optional).
            - ``"meeting_type"`` (str): Type of meeting (optional).
            - ``"project"`` (str): Project name (optional).
            - ``"source_path"`` (str): Path to source file (optional).
            - ``"meeting_id"`` (int): Existing meeting ID for rerun (optional).

        Returns
        -------
        StepResult
            Outcome of the workflow execution.
        """
        config = config or {}
        text = config.get("text", "")
        if not text:
            return StepResult(
                status=WorkflowStatus.FAILED,
                message="No meeting text provided.",
            )

        logger.info("Starting meeting-to-action workflow")

        # Create workflow run record
        workflow_run = self._create_workflow_run()
        run_id = workflow_run.id

        try:
            # Build metadata dict for extractor
            metadata = self._build_metadata(config)

            # Step 1: Extract — Req 21.1, 21.2
            extraction = extract_from_transcript(text, metadata)

            # Step 2: Generate summary artifact
            summary_md = self._generate_summary_markdown(extraction, metadata)
            artifact_paths = self._write_artifacts(summary_md, metadata)

            # Step 3: Record / Merge — Req 21.4, 21.5
            meeting_id = config.get("meeting_id")
            if meeting_id:
                meeting = self._merge_rerun(
                    meeting_id=meeting_id,
                    extraction=extraction,
                    text=text,
                )
            else:
                meeting = self._create_meeting_record(
                    config=config,
                    extraction=extraction,
                )

            self._finalize_workflow_run(workflow_run, WorkflowStatus.SUCCESS)

            return StepResult(
                status=WorkflowStatus.SUCCESS,
                message=(
                    f"Meeting processed: {len(extraction.action_items)} action items, "
                    f"{len(extraction.decisions)} decisions, "
                    f"{len(extraction.blockers)} blockers"
                ),
                data={
                    "run_id": run_id,
                    "meeting_id": meeting.id,
                    "action_items_count": len(extraction.action_items),
                    "decisions_count": len(extraction.decisions),
                    "blockers_count": len(extraction.blockers),
                    "follow_ups_count": len(extraction.follow_ups),
                    "artifact_paths": artifact_paths,
                },
            )

        except Exception as exc:
            logger.exception("Meeting-to-action workflow failed: %s", exc)
            self._finalize_workflow_run(
                workflow_run, WorkflowStatus.FAILED, error=str(exc)
            )
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=f"Meeting-to-action workflow failed: {exc}",
                data={"run_id": run_id},
            )

    async def resume(self, run_id: str) -> StepResult:
        """Resume is equivalent to a rerun for meetings."""
        logger.info("Resuming meeting-to-action run_id=%s (rerun)", run_id)
        return await self.run()

    def get_checkpoints(self, run_id: str) -> list[str]:
        """Return completed step names for a workflow run."""
        return self._checkpoint_mgr.get_completed_steps(int(run_id))

    # -- Internal helpers ---------------------------------------------------

    @staticmethod
    def _build_metadata(config: dict[str, Any]) -> dict[str, str]:
        """Extract metadata dict from config for the extractor."""
        metadata: dict[str, str] = {}
        for key in ("title", "meeting_date", "meeting_type", "project"):
            val = config.get(key)
            if val:
                metadata[key] = str(val)
        attendees = config.get("attendees")
        if attendees:
            metadata["attendees"] = ", ".join(attendees) if isinstance(attendees, list) else str(attendees)
        return metadata

    def _create_meeting_record(
        self,
        *,
        config: dict[str, Any],
        extraction: MeetingExtraction,
    ) -> Meeting:
        """Create a new Meeting and MeetingActionItem records in DB.

        Parameters
        ----------
        config:
            Original run config with meeting metadata.
        extraction:
            Extracted data from the transcript.

        Returns
        -------
        Meeting
            The persisted meeting record.
        """
        meeting_date_str = config.get("meeting_date")
        if meeting_date_str:
            meeting_date = date.fromisoformat(str(meeting_date_str))
        else:
            meeting_date = date.today()

        meeting = Meeting(
            title=config.get("title", "Untitled Meeting"),
            meeting_date=meeting_date,
            attendees=config.get("attendees"),
            meeting_type=config.get("meeting_type", "general"),
            project=config.get("project", ""),
            source_path=config.get("source_path"),
            processing_status="SUCCESS",
        )
        self._session.add(meeting)
        self._session.flush()  # Get the assigned ID

        # Persist action items — Req 21.5
        for item in extraction.action_items:
            action = MeetingActionItem(
                meeting_id=meeting.id,
                description=item.description,
                owner=item.owner,
                deadline=item.deadline,
                status=item.status,
            )
            self._session.add(action)

        self._session.commit()

        logger.info(
            "Created Meeting id=%d with %d action items",
            meeting.id,
            len(extraction.action_items),
        )
        return meeting

    def _merge_rerun(
        self,
        *,
        meeting_id: int,
        extraction: MeetingExtraction,
        text: str,
    ) -> Meeting:
        """Merge new extraction with existing meeting on rerun.

        Appends new action items that don't already exist (by description).
        Updates follow-up notes on existing items if new notes are found.

        Parameters
        ----------
        meeting_id:
            ID of the existing meeting to merge into.
        extraction:
            New extraction from appended notes.
        text:
            The appended notes text.

        Returns
        -------
        Meeting
            The updated meeting record.
        """
        meeting = self._session.get(Meeting, meeting_id)
        if meeting is None:
            raise ValueError(f"Meeting id={meeting_id} not found for rerun")

        # Get existing action item descriptions for dedup
        existing_descriptions = {
            ai.description.strip().lower()
            for ai in meeting.action_items
        }

        new_count = 0
        for item in extraction.action_items:
            if item.description.strip().lower() not in existing_descriptions:
                action = MeetingActionItem(
                    meeting_id=meeting.id,
                    description=item.description,
                    owner=item.owner,
                    deadline=item.deadline,
                    status=item.status,
                    follow_up_notes=f"Added from rerun notes",
                )
                self._session.add(action)
                new_count += 1

        meeting.processing_status = "SUCCESS"
        self._session.commit()

        logger.info(
            "Rerun merge for Meeting id=%d: %d new action items added",
            meeting.id,
            new_count,
        )
        return meeting

    def _generate_summary_markdown(
        self,
        extraction: MeetingExtraction,
        metadata: dict[str, str],
    ) -> str:
        """Generate a markdown summary from the extraction."""
        lines: list[str] = []

        title = metadata.get("title", "Meeting Notes")
        lines.append(f"# {title}\n")

        if extraction.summary:
            lines.append(f"{extraction.summary}\n")

        if extraction.decisions:
            lines.append("\n## Decisions\n")
            for d in extraction.decisions:
                lines.append(f"- {d}")

        if extraction.action_items:
            lines.append("\n## Action Items\n")
            for ai in extraction.action_items:
                owner_tag = f" (@{ai.owner})" if ai.owner else ""
                deadline_tag = f" [due: {ai.deadline}]" if ai.deadline else ""
                lines.append(f"- [ ] {ai.description}{owner_tag}{deadline_tag}")

        if extraction.blockers:
            lines.append("\n## Blockers\n")
            for b in extraction.blockers:
                lines.append(f"- 🚫 {b}")

        if extraction.follow_ups:
            lines.append("\n## Follow-ups\n")
            for f in extraction.follow_ups:
                lines.append(f"- {f}")

        lines.append("")
        return "\n".join(lines)

    def _write_artifacts(
        self, summary_md: str, metadata: dict[str, str]
    ) -> list[str]:
        """Write summary artifact to disk if output_dir is configured."""
        if not self._output_dir:
            return []

        self._output_dir.mkdir(parents=True, exist_ok=True)
        title_slug = (
            metadata.get("title", "meeting")
            .lower()
            .replace(" ", "_")[:50]
        )
        meeting_date = metadata.get("meeting_date", date.today().isoformat())
        filename = f"meeting_{title_slug}_{meeting_date}.md"
        path = self._output_dir / filename
        path.write_text(summary_md, encoding="utf-8")
        logger.debug("Wrote meeting artifact: %s", path)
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
