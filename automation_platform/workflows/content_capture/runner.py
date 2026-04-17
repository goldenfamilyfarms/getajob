"""Content Capture workflow runner.

Implements the WorkflowRunner protocol: ingest → classify → deduplicate
by content hash → structure → sync to Notion → record.

Validates: Requirements 25.1, 25.2, 25.3, 25.4, 25.5, 25.6
"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from automation_platform.core.models import WorkflowRun
from automation_platform.core.retry import StepResult, WorkflowStatus
from automation_platform.core.workflow_runner import CheckpointManager
from automation_platform.workflows.content_capture.classifier import classify_content
from automation_platform.workflows.content_capture.models import ContentCapture

logger = logging.getLogger("autoplatform.content_capture")


class ContentCaptureWorkflowRunner:
    """Orchestrates the Content Capture workflow.

    Pipeline steps:

    1. **Ingest** — Receive content items from various sources.
    2. **Classify** — Classify each item by type and topic.
    3. **Deduplicate** — Skip items with duplicate content hashes.
    4. **Structure** — Create structured knowledge-base entries.
    5. **Sync** — Publish to Notion with tags (placeholder).
    6. **Record** — Persist in DB.
    """

    workflow_name: str = "content_capture"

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
        """Execute the content capture pipeline.

        Parameters
        ----------
        config:
            Optional dict with keys:
            - ``"items"`` (list[dict]): Content items to capture.
              Each dict has: ``"content"`` (str), ``"source_type"`` (str).
        """
        config = config or {}
        items = config.get("items", [])

        logger.info("Starting content capture with %d items", len(items))

        workflow_run = self._create_workflow_run()
        run_id = workflow_run.id

        try:
            captured = 0
            skipped = 0

            for item in items:
                content = item.get("content", "")
                source_type = item.get("source_type", "unknown")

                if not content:
                    logger.debug("Skipping empty content item")
                    skipped += 1
                    continue

                # Compute content hash for dedup
                content_hash = hashlib.sha256(
                    content.encode("utf-8")
                ).hexdigest()[:64]

                # Check for duplicate
                existing = (
                    self._session.query(ContentCapture)
                    .filter_by(content_hash=content_hash)
                    .first()
                )
                if existing:
                    logger.info(
                        "Duplicate content detected (hash=%s) — skipping",
                        content_hash[:12],
                    )
                    skipped += 1
                    continue

                # Classify
                result = classify_content(content, source_type)

                # Record
                record = ContentCapture(
                    source_type=source_type,
                    topic=result.topic,
                    classification=result.classification,
                    content_hash=content_hash,
                )
                self._session.add(record)
                captured += 1

            self._session.commit()

            # Notion sync (placeholder)
            logger.info("Notion sync placeholder — not yet implemented")

            self._finalize_workflow_run(workflow_run, WorkflowStatus.SUCCESS)

            return StepResult(
                status=WorkflowStatus.SUCCESS,
                message=(
                    f"Content capture completed: {captured} captured, "
                    f"{skipped} skipped (duplicates/empty)"
                ),
                data={
                    "run_id": run_id,
                    "captured": captured,
                    "skipped": skipped,
                    "total_input": len(items),
                },
            )

        except Exception as exc:
            logger.exception("Content capture failed: %s", exc)
            self._finalize_workflow_run(
                workflow_run, WorkflowStatus.FAILED, error=str(exc)
            )
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=f"Content capture failed: {exc}",
                data={"run_id": run_id},
            )

    async def resume(self, run_id: str) -> StepResult:
        """Resume is equivalent to a rerun for content capture."""
        logger.info("Resuming content capture run_id=%s (rerun)", run_id)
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
