"""NotebookLM workflow runner.

Implements the WorkflowRunner protocol: ingest processed books from DB →
upload to NotebookLM → trigger generation → download artifacts → enqueue
Notion sync → record results.

Browser automation failures are caught and returned as RETRYABLE_FAILURE
with selector details so the RetryHandler can attempt recovery.

Validates: Requirements 18.1, 18.2, 18.3, 18.4, 18.6
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from automation_platform.core.models import NotionSyncQueue, WorkflowRun
from automation_platform.core.retry import StepResult, WorkflowStatus
from automation_platform.core.storage import StorageManager
from automation_platform.core.workflow_runner import CheckpointManager
from automation_platform.workflows.book_preparation.models import (
    BookChunk,
    ProcessedBook,
)
from automation_platform.workflows.notebooklm.browser_automation import (
    BrowserResult,
    create_notebook,
    download_artifact,
    trigger_generation,
    upload_to_notebooklm,
)
from automation_platform.workflows.notebooklm.models import NotebookGeneration

logger = logging.getLogger("autoplatform.notebooklm")

# Artifact types that NotebookLM can generate
ARTIFACT_TYPES = ("report", "audio", "infographic", "slide_deck")


# ---------------------------------------------------------------------------
# NotebookLMWorkflowRunner — Req 18.1–18.6
# ---------------------------------------------------------------------------


class NotebookLMWorkflowRunner:
    """Orchestrates the NotebookLM artifact generation workflow.

    Satisfies the :class:`WorkflowRunner` protocol via structural typing.

    Pipeline steps per book:

    1. **Ingest** — Query ProcessedBook records not yet processed by NotebookLM.
    2. **Create Notebook** — Create a new NotebookLM notebook for the book.
    3. **Upload** — Upload the full book PDF and/or individual chunks.
    4. **Trigger Generation** — Request each artifact type (report, audio,
       infographic, slide_deck).
    5. **Download** — Export generated artifacts to the output directory.
    6. **Enqueue Notion Sync** — Insert NotionSyncQueue entries for each artifact.
    7. **Record** — Persist NotebookGeneration records to DB.

    Parameters
    ----------
    session:
        Active SQLAlchemy session for DB persistence.
    storage:
        StorageManager for resolving input/output paths.
    page:
        An active Playwright page for browser automation.
        When ``None``, the runner will skip browser operations (useful
        for testing the DB/orchestration logic in isolation).
    """

    workflow_name: str = "notebooklm"

    def __init__(
        self,
        *,
        session: Session,
        storage: StorageManager,
        page: Any | None = None,
    ) -> None:
        self._session = session
        self._storage = storage
        self._page = page
        self._checkpoint_mgr = CheckpointManager(session)

    # -- WorkflowRunner protocol --------------------------------------------

    async def run(self, config: Any = None) -> StepResult:
        """Execute the full NotebookLM workflow pipeline.

        Queries for unprocessed books, then for each book: creates a
        notebook, uploads sources, triggers generation for each artifact
        type, downloads results, enqueues Notion sync, and records
        NotebookGeneration entries.

        Parameters
        ----------
        config:
            Optional override config (unused — instance config preferred).

        Returns
        -------
        StepResult
            Outcome of the workflow execution.
        """
        workflow_run = self._create_workflow_run()
        run_id = workflow_run.id

        logger.info("Starting notebooklm workflow run_id=%s", run_id)

        try:
            books = self._get_unprocessed_books()

            if not books:
                logger.info("No unprocessed books found for NotebookLM")
                self._finalize_workflow_run(workflow_run, WorkflowStatus.SUCCESS)
                return StepResult(
                    status=WorkflowStatus.SUCCESS,
                    message="No unprocessed books to generate artifacts for.",
                    data={"run_id": run_id, "processed": 0},
                )

            logger.info("Found %d book(s) to process", len(books))

            output_dir = self._storage.workflow_output(self.workflow_name)
            processed: list[dict[str, Any]] = []
            failed: list[str] = []

            for book in books:
                result = await self._process_single_book(book, output_dir, run_id)
                if result.success:
                    processed.append(result.data)
                else:
                    failed.append(result.book_title)
                    # On browser failure, return RETRYABLE_FAILURE immediately
                    if result.is_retryable:
                        self._finalize_workflow_run(
                            workflow_run, WorkflowStatus.RETRYABLE_FAILURE
                        )
                        return StepResult(
                            status=WorkflowStatus.RETRYABLE_FAILURE,
                            message=result.error_message,
                            data={
                                "run_id": run_id,
                                "selector_failed": result.selector_failed,
                                "book": result.book_title,
                                "processed_so_far": len(processed),
                            },
                        )

            # Determine overall status
            if failed and not processed:
                status = WorkflowStatus.FAILED
                message = f"All {len(failed)} book(s) failed NotebookLM processing."
            elif failed:
                status = WorkflowStatus.PARTIAL_SUCCESS
                message = (
                    f"Processed {len(processed)} book(s), "
                    f"{len(failed)} failed: {', '.join(failed)}"
                )
            else:
                status = WorkflowStatus.SUCCESS
                message = f"Processed {len(processed)} book(s) successfully."

            self._finalize_workflow_run(workflow_run, status)

            return StepResult(
                status=status,
                message=message,
                data={
                    "run_id": run_id,
                    "processed": len(processed),
                    "failed": failed,
                    "artifacts": processed,
                },
            )

        except Exception as exc:
            logger.exception("NotebookLM workflow failed: %s", exc)
            self._finalize_workflow_run(
                workflow_run, WorkflowStatus.FAILED, error=str(exc)
            )
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=f"NotebookLM workflow failed: {exc}",
                data={"run_id": run_id},
            )

    async def resume(self, run_id: str) -> StepResult:
        """Resume a previously interrupted NotebookLM workflow run.

        Uses CheckpointManager to skip books that were already processed
        in the prior run.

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
            books = self._get_unprocessed_books()
            output_dir = self._storage.workflow_output(self.workflow_name)

            # Filter out books already checkpointed
            completed_steps = self._checkpoint_mgr.get_completed_steps(int_run_id)
            remaining = [
                b for b in books
                if f"notebooklm_{b.id}" not in completed_steps
            ]

            if not remaining:
                self._finalize_workflow_run(workflow_run, WorkflowStatus.SUCCESS)
                return StepResult(
                    status=WorkflowStatus.SUCCESS,
                    message="No remaining books to process on resume.",
                    data={"run_id": int_run_id, "processed": 0},
                )

            processed: list[dict[str, Any]] = []
            failed: list[str] = []

            for book in remaining:
                result = await self._process_single_book(
                    book, output_dir, int_run_id
                )
                if result.success:
                    processed.append(result.data)
                else:
                    failed.append(result.book_title)
                    if result.is_retryable:
                        self._finalize_workflow_run(
                            workflow_run, WorkflowStatus.RETRYABLE_FAILURE
                        )
                        return StepResult(
                            status=WorkflowStatus.RETRYABLE_FAILURE,
                            message=result.error_message,
                            data={
                                "run_id": int_run_id,
                                "selector_failed": result.selector_failed,
                                "book": result.book_title,
                            },
                        )

            status = (
                WorkflowStatus.SUCCESS
                if not failed
                else WorkflowStatus.PARTIAL_SUCCESS
            )
            self._finalize_workflow_run(workflow_run, status)

            return StepResult(
                status=status,
                message=f"Resumed: processed {len(processed)}, failed {len(failed)}.",
                data={
                    "run_id": int_run_id,
                    "resumed_from": last_checkpoint.step_name,
                    "processed": len(processed),
                    "failed": failed,
                },
            )

        except Exception as exc:
            logger.exception("NotebookLM resume failed: %s", exc)
            self._finalize_workflow_run(
                workflow_run, WorkflowStatus.FAILED, error=str(exc)
            )
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=f"NotebookLM resume failed: {exc}",
                data={"run_id": int_run_id},
            )

    def get_checkpoints(self, run_id: str) -> list[str]:
        """Return completed step names for a workflow run."""
        return self._checkpoint_mgr.get_completed_steps(int(run_id))

    # -- Pipeline steps -----------------------------------------------------

    def _get_unprocessed_books(self) -> list[ProcessedBook]:
        """Query ProcessedBook records that haven't been processed by NotebookLM.

        A book is considered unprocessed if it has ``processing_status='completed'``
        (from book_preparation) and no NotebookGeneration records with
        ``generation_status='completed'`` for all artifact types.

        Returns
        -------
        list[ProcessedBook]
            Books ready for NotebookLM processing.
        """
        # Get books that are fully processed by book_preparation
        completed_books = (
            self._session.query(ProcessedBook)
            .filter(ProcessedBook.processing_status == "completed")
            .all()
        )

        # Filter to those without complete NotebookLM generation records
        unprocessed = []
        for book in completed_books:
            existing_generations = (
                self._session.query(NotebookGeneration)
                .filter(
                    NotebookGeneration.book_id == book.id,
                    NotebookGeneration.generation_status == "completed",
                )
                .count()
            )
            # Need all artifact types generated
            if existing_generations < len(ARTIFACT_TYPES):
                unprocessed.append(book)

        logger.debug(
            "Found %d completed book(s), %d need NotebookLM processing",
            len(completed_books),
            len(unprocessed),
        )
        return unprocessed

    async def _process_single_book(
        self,
        book: ProcessedBook,
        output_dir: Path,
        run_id: int,
    ) -> _BookProcessingResult:
        """Process a single book through the NotebookLM pipeline.

        Steps: create notebook → upload → trigger generation per artifact
        type → download → enqueue Notion sync → record in DB.

        Parameters
        ----------
        book:
            The ProcessedBook to process.
        output_dir:
            Base output directory for artifacts.
        run_id:
            The workflow run ID for checkpoint tracking.

        Returns
        -------
        _BookProcessingResult
            Outcome with artifact details or error info.
        """
        book_title = book.title
        book_output_dir = output_dir / _sanitize_dirname(book_title)
        book_output_dir.mkdir(parents=True, exist_ok=True)

        logger.info("Processing book: '%s' (id=%d)", book_title, book.id)

        # If no page is available (testing mode), skip browser operations
        if self._page is None:
            return await self._process_book_without_browser(
                book, book_output_dir, run_id
            )

        # Step 1: Create notebook
        result = await create_notebook(self._page, book_title)
        if not result.success:
            return _BookProcessingResult.from_browser_failure(
                book_title, result, "create_notebook"
            )

        # Step 2: Upload sources
        file_paths = self._collect_book_files(book)
        if file_paths:
            result = await upload_to_notebooklm(self._page, file_paths)
            if not result.success:
                return _BookProcessingResult.from_browser_failure(
                    book_title, result, "upload"
                )

        # Step 3 & 4: Trigger generation + download for each artifact type
        artifacts: list[dict[str, Any]] = []
        for artifact_type in ARTIFACT_TYPES:
            # Check if already generated (resume support)
            existing = (
                self._session.query(NotebookGeneration)
                .filter(
                    NotebookGeneration.book_id == book.id,
                    NotebookGeneration.artifact_type == artifact_type,
                    NotebookGeneration.generation_status == "completed",
                )
                .first()
            )
            if existing:
                logger.info(
                    "Skipping %s for '%s' — already generated",
                    artifact_type,
                    book_title,
                )
                continue

            # Trigger generation
            gen_result = await trigger_generation(self._page, artifact_type)
            if not gen_result.success:
                return _BookProcessingResult.from_browser_failure(
                    book_title, gen_result, f"trigger_{artifact_type}"
                )

            # Download artifact
            dl_result = await download_artifact(self._page, book_output_dir)
            if not dl_result.success:
                return _BookProcessingResult.from_browser_failure(
                    book_title, dl_result, f"download_{artifact_type}"
                )

            # Record in DB
            output_path = str(dl_result.file_path) if dl_result.file_path else None
            generation = self._record_generation(
                book_id=book.id,
                artifact_type=artifact_type,
                status="completed",
                output_path=output_path,
            )

            # Enqueue Notion sync
            self._enqueue_notion_sync(book, generation)

            artifacts.append(
                {
                    "artifact_type": artifact_type,
                    "output_path": output_path,
                    "generation_id": generation.id,
                }
            )

        # Checkpoint this book as processed
        self._checkpoint_mgr.record_checkpoint(
            run_id=run_id,
            step_name=f"notebooklm_{book.id}",
            status=WorkflowStatus.SUCCESS,
            data={"book_title": book_title, "artifacts": len(artifacts)},
        )

        logger.info(
            "Completed NotebookLM processing for '%s': %d artifact(s)",
            book_title,
            len(artifacts),
        )

        return _BookProcessingResult(
            success=True,
            book_title=book_title,
            data={
                "book_id": book.id,
                "book_title": book_title,
                "artifacts": artifacts,
            },
        )

    async def _process_book_without_browser(
        self,
        book: ProcessedBook,
        book_output_dir: Path,
        run_id: int,
    ) -> _BookProcessingResult:
        """Process a book in no-browser mode (records pending generations).

        Used when no Playwright page is available — records
        NotebookGeneration entries with ``generation_status='pending'``
        for later manual or browser-assisted completion.

        Parameters
        ----------
        book:
            The ProcessedBook to process.
        book_output_dir:
            Output directory for this book's artifacts.
        run_id:
            The workflow run ID for checkpoint tracking.

        Returns
        -------
        _BookProcessingResult
            Result with pending generation records.
        """
        logger.info(
            "No browser page available — recording pending generations for '%s'",
            book.title,
        )

        artifacts: list[dict[str, Any]] = []
        for artifact_type in ARTIFACT_TYPES:
            existing = (
                self._session.query(NotebookGeneration)
                .filter(
                    NotebookGeneration.book_id == book.id,
                    NotebookGeneration.artifact_type == artifact_type,
                )
                .first()
            )
            if existing:
                continue

            generation = self._record_generation(
                book_id=book.id,
                artifact_type=artifact_type,
                status="pending",
                output_path=None,
            )
            artifacts.append(
                {
                    "artifact_type": artifact_type,
                    "generation_id": generation.id,
                    "status": "pending",
                }
            )

        self._checkpoint_mgr.record_checkpoint(
            run_id=run_id,
            step_name=f"notebooklm_{book.id}",
            status=WorkflowStatus.SUCCESS,
            data={"book_title": book.title, "artifacts": len(artifacts), "mode": "no_browser"},
        )

        return _BookProcessingResult(
            success=True,
            book_title=book.title,
            data={
                "book_id": book.id,
                "book_title": book.title,
                "artifacts": artifacts,
                "mode": "no_browser",
            },
        )

    # -- Helpers ------------------------------------------------------------

    def _collect_book_files(self, book: ProcessedBook) -> list[Path]:
        """Collect file paths for a book (original + chunks).

        Parameters
        ----------
        book:
            The ProcessedBook whose files to collect.

        Returns
        -------
        list[Path]
            Paths to the book's PDF files.
        """
        paths: list[Path] = []

        # Add chunk files
        chunks = (
            self._session.query(BookChunk)
            .filter(BookChunk.book_id == book.id)
            .order_by(BookChunk.chunk_index)
            .all()
        )
        for chunk in chunks:
            chunk_path = Path(chunk.file_path)
            if chunk_path.exists():
                paths.append(chunk_path)
            else:
                logger.warning(
                    "Chunk file not found: %s (book='%s', chunk=%d)",
                    chunk.file_path,
                    book.title,
                    chunk.chunk_index,
                )

        logger.debug(
            "Collected %d file(s) for book '%s'", len(paths), book.title
        )
        return paths

    def _record_generation(
        self,
        *,
        book_id: int,
        artifact_type: str,
        status: str,
        output_path: str | None,
    ) -> NotebookGeneration:
        """Persist a NotebookGeneration record.

        Parameters
        ----------
        book_id:
            FK to the ProcessedBook.
        artifact_type:
            The artifact type (report, audio, infographic, slide_deck).
        status:
            Generation status (pending, completed, failed).
        output_path:
            Path to the generated artifact file, if available.

        Returns
        -------
        NotebookGeneration
            The persisted record.
        """
        generation = NotebookGeneration(
            book_id=book_id,
            artifact_type=artifact_type,
            generation_status=status,
            output_file_path=output_path,
        )
        self._session.add(generation)
        self._session.flush()

        logger.info(
            "Recorded NotebookGeneration id=%d book_id=%d type=%s status=%s",
            generation.id,
            book_id,
            artifact_type,
            status,
        )
        return generation

    def _enqueue_notion_sync(
        self,
        book: ProcessedBook,
        generation: NotebookGeneration,
    ) -> None:
        """Insert a NotionSyncQueue entry for a generated artifact.

        Parameters
        ----------
        book:
            The source ProcessedBook.
        generation:
            The NotebookGeneration record to sync.
        """
        payload = {
            "book_title": book.title,
            "artifact_type": generation.artifact_type,
            "output_file_path": generation.output_file_path,
            "generation_id": generation.id,
        }

        sync_entry = NotionSyncQueue(
            source_workflow=self.workflow_name,
            source_id=str(generation.id),
            sync_type="create_page",
            payload=payload,
            status="pending",
        )
        self._session.add(sync_entry)
        self._session.commit()

        logger.info(
            "Enqueued Notion sync for generation_id=%d (%s)",
            generation.id,
            generation.artifact_type,
        )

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


# ---------------------------------------------------------------------------
# Internal result container
# ---------------------------------------------------------------------------


class _BookProcessingResult:
    """Internal result for a single book's NotebookLM processing."""

    def __init__(
        self,
        *,
        success: bool,
        book_title: str,
        data: dict[str, Any] | None = None,
        is_retryable: bool = False,
        error_message: str = "",
        selector_failed: str | None = None,
    ) -> None:
        self.success = success
        self.book_title = book_title
        self.data = data or {}
        self.is_retryable = is_retryable
        self.error_message = error_message
        self.selector_failed = selector_failed

    @classmethod
    def from_browser_failure(
        cls,
        book_title: str,
        browser_result: BrowserResult,
        step: str,
    ) -> _BookProcessingResult:
        """Create a retryable failure result from a BrowserResult.

        Parameters
        ----------
        book_title:
            Title of the book being processed.
        browser_result:
            The failed BrowserResult from browser_automation.
        step:
            The pipeline step that failed.

        Returns
        -------
        _BookProcessingResult
            A retryable failure with selector details.
        """
        return cls(
            success=False,
            book_title=book_title,
            is_retryable=True,
            error_message=(
                f"Browser automation failed at step '{step}' for "
                f"book '{book_title}': {browser_result.message}"
            ),
            selector_failed=browser_result.selector_failed,
        )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _sanitize_dirname(title: str) -> str:
    """Convert a book title into a safe directory name."""
    import re

    safe = re.sub(r'[<>:"/\\|?*]', "_", title)
    safe = re.sub(r"[_\s]+", "_", safe)
    return safe.strip("_") or "untitled"
