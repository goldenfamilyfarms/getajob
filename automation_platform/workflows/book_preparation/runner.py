"""Book Preparation workflow runner.

Implements the WorkflowRunner protocol: detect new PDFs → extract
metadata → create folder → split → generate BookManifest → record in DB.

Validates: Requirements 17.1, 17.2, 17.5, 17.7
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from automation_platform.core.models import WorkflowRun
from automation_platform.core.retry import StepResult, WorkflowStatus
from automation_platform.core.storage import StorageManager
from automation_platform.core.workflow_runner import CheckpointManager
from automation_platform.workflows.book_preparation.metadata import detect_title
from automation_platform.workflows.book_preparation.models import (
    BookChunk,
    ProcessedBook,
)
from automation_platform.workflows.book_preparation.splitter import (
    ChunkInfo,
    split_by_chapters,
    split_by_pages,
)

logger = logging.getLogger("autoplatform.book_preparation")


# ---------------------------------------------------------------------------
# BookManifest — Req 17.5
# ---------------------------------------------------------------------------


@dataclass
class BookManifest:
    """Metadata manifest for a processed book.

    Generated after splitting a PDF, capturing all information needed by
    downstream workflows (NotebookLM, Notion sync, learning pipeline).
    """

    title: str
    original_filename: str
    split_mode: str
    chunks: list[dict[str, Any]] = field(default_factory=list)
    processing_status: str = "completed"
    downstream_sync_status: str = "pending"

    def to_dict(self) -> dict[str, Any]:
        """Serialize the manifest to a plain dict."""
        return {
            "title": self.title,
            "original_filename": self.original_filename,
            "split_mode": self.split_mode,
            "chunks": self.chunks,
            "processing_status": self.processing_status,
            "downstream_sync_status": self.downstream_sync_status,
        }


# ---------------------------------------------------------------------------
# BookPreparationWorkflowRunner — Req 17.1, 17.2, 17.5, 17.7
# ---------------------------------------------------------------------------


class BookPreparationWorkflowRunner:
    """Orchestrates the Book Preparation workflow.

    Satisfies the :class:`WorkflowRunner` protocol via structural typing.

    Pipeline steps:

    1. **Detect** — Scan input directory for new PDFs not already in DB.
    2. **Extract Metadata** — Read PDF metadata / filename for title.
    3. **Create Folder** — ``output/{title}/`` for the book's artifacts.
    4. **Split** — Chapter-based (bookmarks/TOC) with 50-page fallback.
    5. **Generate Manifest** — :class:`BookManifest` with chunk metadata.
    6. **Record** — Persist :class:`ProcessedBook` + :class:`BookChunk` to DB.

    Parameters
    ----------
    session:
        Active SQLAlchemy session for DB persistence.
    storage:
        StorageManager for resolving input/output paths.
    """

    workflow_name: str = "book_preparation"

    def __init__(
        self,
        *,
        session: Session,
        storage: StorageManager,
    ) -> None:
        self._session = session
        self._storage = storage
        self._checkpoint_mgr = CheckpointManager(session)

    # -- WorkflowRunner protocol --------------------------------------------

    async def run(self, config: Any = None) -> StepResult:
        """Execute the full book preparation pipeline.

        Scans the input directory for new PDFs, processes each one
        (detect title → create folder → split → manifest → DB record),
        and returns a summary :class:`StepResult`.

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

        logger.info("Starting book_preparation workflow run_id=%s", run_id)

        try:
            input_dir = self._storage.workflow_input(self.workflow_name)
            output_dir = self._storage.workflow_output(self.workflow_name)

            new_pdfs = self._scan_for_new_pdfs(input_dir)

            if not new_pdfs:
                logger.info("No new PDFs found in %s", input_dir)
                self._finalize_workflow_run(workflow_run, WorkflowStatus.SUCCESS)
                return StepResult(
                    status=WorkflowStatus.SUCCESS,
                    message="No new PDFs to process.",
                    data={"run_id": run_id, "processed": 0},
                )

            logger.info("Found %d new PDF(s) to process", len(new_pdfs))

            manifests: list[dict[str, Any]] = []
            failed: list[str] = []

            for pdf_path in new_pdfs:
                try:
                    manifest = self._process_single_pdf(
                        pdf_path, output_dir, run_id
                    )
                    manifests.append(manifest.to_dict())
                    logger.info(
                        "Processed '%s' → '%s' (%s, %d chunks)",
                        pdf_path.name,
                        manifest.title,
                        manifest.split_mode,
                        len(manifest.chunks),
                    )
                except Exception:
                    logger.exception("Failed to process %s", pdf_path.name)
                    failed.append(pdf_path.name)

            # Determine overall status
            if failed and not manifests:
                status = WorkflowStatus.FAILED
                message = f"All {len(failed)} PDF(s) failed processing."
            elif failed:
                status = WorkflowStatus.PARTIAL_SUCCESS
                message = (
                    f"Processed {len(manifests)} PDF(s), "
                    f"{len(failed)} failed: {', '.join(failed)}"
                )
            else:
                status = WorkflowStatus.SUCCESS
                message = f"Processed {len(manifests)} PDF(s) successfully."

            self._finalize_workflow_run(workflow_run, status)

            return StepResult(
                status=status,
                message=message,
                data={
                    "run_id": run_id,
                    "processed": len(manifests),
                    "failed": failed,
                    "manifests": manifests,
                },
            )

        except Exception as exc:
            logger.exception("Book preparation workflow failed: %s", exc)
            self._finalize_workflow_run(
                workflow_run, WorkflowStatus.FAILED, error=str(exc)
            )
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=f"Book preparation workflow failed: {exc}",
                data={"run_id": run_id},
            )

    async def resume(self, run_id: str) -> StepResult:
        """Resume a previously interrupted book preparation run.

        Uses CheckpointManager to determine which PDFs were already
        processed and skips them on the resumed run.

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
            input_dir = self._storage.workflow_input(self.workflow_name)
            output_dir = self._storage.workflow_output(self.workflow_name)

            new_pdfs = self._scan_for_new_pdfs(input_dir)

            # Filter out PDFs already checkpointed in this run
            completed_steps = self._checkpoint_mgr.get_completed_steps(int_run_id)
            remaining = [
                p for p in new_pdfs
                if f"process_{p.name}" not in completed_steps
            ]

            if not remaining:
                self._finalize_workflow_run(workflow_run, WorkflowStatus.SUCCESS)
                return StepResult(
                    status=WorkflowStatus.SUCCESS,
                    message="No remaining PDFs to process on resume.",
                    data={"run_id": int_run_id, "processed": 0},
                )

            manifests: list[dict[str, Any]] = []
            failed: list[str] = []

            for pdf_path in remaining:
                try:
                    manifest = self._process_single_pdf(
                        pdf_path, output_dir, int_run_id
                    )
                    manifests.append(manifest.to_dict())
                except Exception:
                    logger.exception("Failed to process %s", pdf_path.name)
                    failed.append(pdf_path.name)

            status = WorkflowStatus.SUCCESS if not failed else WorkflowStatus.PARTIAL_SUCCESS
            self._finalize_workflow_run(workflow_run, status)

            return StepResult(
                status=status,
                message=f"Resumed: processed {len(manifests)}, failed {len(failed)}.",
                data={
                    "run_id": int_run_id,
                    "resumed_from": last_checkpoint.step_name,
                    "processed": len(manifests),
                    "failed": failed,
                },
            )

        except Exception as exc:
            logger.exception("Book preparation resume failed: %s", exc)
            self._finalize_workflow_run(
                workflow_run, WorkflowStatus.FAILED, error=str(exc)
            )
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=f"Book preparation resume failed: {exc}",
                data={"run_id": int_run_id},
            )

    def get_checkpoints(self, run_id: str) -> list[str]:
        """Return completed step names for a workflow run.

        Parameters
        ----------
        run_id:
            The workflow run ID to query.

        Returns
        -------
        list[str]
            Step names that have been checkpointed as completed.
        """
        return self._checkpoint_mgr.get_completed_steps(int(run_id))

    # -- Pipeline steps -----------------------------------------------------

    def _scan_for_new_pdfs(self, input_dir: Path) -> list[Path]:
        """Scan input directory for PDFs not already recorded in the DB.

        Parameters
        ----------
        input_dir:
            The workflow's input directory to scan.

        Returns
        -------
        list[Path]
            Paths to PDF files that have not been processed yet.
        """
        if not input_dir.exists():
            logger.warning("Input directory does not exist: %s", input_dir)
            return []

        all_pdfs = sorted(input_dir.glob("*.pdf"))

        # Query already-processed filenames from DB
        existing_filenames: set[str] = {
            row[0]
            for row in self._session.query(ProcessedBook.original_filename).all()
        }

        new_pdfs = [p for p in all_pdfs if p.name not in existing_filenames]

        logger.debug(
            "Scanned %d PDF(s), %d already processed, %d new",
            len(all_pdfs),
            len(existing_filenames),
            len(new_pdfs),
        )
        return new_pdfs

    def _process_single_pdf(
        self,
        pdf_path: Path,
        output_dir: Path,
        run_id: int,
    ) -> BookManifest:
        """Process a single PDF through the full pipeline.

        Steps: detect title → create folder → split → manifest → DB record.

        Parameters
        ----------
        pdf_path:
            Path to the source PDF.
        output_dir:
            Base output directory for the workflow.
        run_id:
            The workflow run ID for checkpoint tracking.

        Returns
        -------
        BookManifest
            The generated manifest for this book.
        """
        # Step 1: Detect title — Req 17.1
        title = detect_title(pdf_path)
        logger.info("Detected title: '%s' for %s", title, pdf_path.name)

        # Step 2: Create output folder — Req 17.2
        book_output_dir = output_dir / _sanitize_dirname(title)
        book_output_dir.mkdir(parents=True, exist_ok=True)
        logger.debug("Created output folder: %s", book_output_dir)

        # Step 3: Split — chapters first, fallback to pages (Req 17.3, 17.4)
        chunks = split_by_chapters(pdf_path, book_output_dir)
        if chunks is not None:
            split_mode = "chapters"
            logger.info(
                "Split '%s' by chapters: %d chunks", title, len(chunks)
            )
        else:
            chunks = split_by_pages(pdf_path, book_output_dir, chunk_size=50)
            split_mode = "pages"
            logger.info(
                "Split '%s' by pages (fallback): %d chunks",
                title,
                len(chunks),
            )

        # Step 4: Generate BookManifest — Req 17.5
        manifest = self._build_manifest(
            title=title,
            original_filename=pdf_path.name,
            split_mode=split_mode,
            chunks=chunks,
        )

        # Step 5: Record in DB — Req 17.7
        self._record_in_db(manifest, chunks)

        # Checkpoint this PDF as processed
        self._checkpoint_mgr.record_checkpoint(
            run_id=run_id,
            step_name=f"process_{pdf_path.name}",
            status=WorkflowStatus.SUCCESS,
            data=manifest.to_dict(),
        )

        return manifest

    def _build_manifest(
        self,
        *,
        title: str,
        original_filename: str,
        split_mode: str,
        chunks: list[ChunkInfo],
    ) -> BookManifest:
        """Build a :class:`BookManifest` from split results.

        Parameters
        ----------
        title:
            Detected book title.
        original_filename:
            Original PDF filename.
        split_mode:
            ``"chapters"`` or ``"pages"``.
        chunks:
            List of :class:`ChunkInfo` from the splitter.

        Returns
        -------
        BookManifest
            The populated manifest.
        """
        chunk_dicts = [
            {
                "index": chunk.index,
                "page_start": chunk.page_start,
                "page_end": chunk.page_end,
                "file_path": str(chunk.file_path),
                "title": chunk.title,
            }
            for chunk in chunks
        ]

        return BookManifest(
            title=title,
            original_filename=original_filename,
            split_mode=split_mode,
            chunks=chunk_dicts,
            processing_status="completed",
            downstream_sync_status="pending",
        )

    def _record_in_db(
        self,
        manifest: BookManifest,
        chunks: list[ChunkInfo],
    ) -> ProcessedBook:
        """Persist a ProcessedBook and its BookChunks to the database.

        Parameters
        ----------
        manifest:
            The book manifest with metadata.
        chunks:
            The chunk info objects from the splitter.

        Returns
        -------
        ProcessedBook
            The persisted DB record.
        """
        processed_book = ProcessedBook(
            title=manifest.title,
            original_filename=manifest.original_filename,
            split_mode=manifest.split_mode,
            processing_status=manifest.processing_status,
            downstream_sync_status=manifest.downstream_sync_status,
        )
        self._session.add(processed_book)
        self._session.flush()  # Get the assigned ID

        for chunk in chunks:
            db_chunk = BookChunk(
                book_id=processed_book.id,
                chunk_index=chunk.index,
                page_start=chunk.page_start,
                page_end=chunk.page_end,
                file_path=str(chunk.file_path),
            )
            self._session.add(db_chunk)

        self._session.commit()

        logger.info(
            "Recorded ProcessedBook id=%d '%s' with %d chunks",
            processed_book.id,
            manifest.title,
            len(chunks),
        )
        return processed_book

    # -- DB helpers ---------------------------------------------------------

    def _create_workflow_run(self) -> WorkflowRun:
        """Create and persist a new WorkflowRun record.

        Returns
        -------
        WorkflowRun
            The persisted workflow run record with an assigned ID.
        """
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
        """Update the WorkflowRun record with final status and end time.

        Parameters
        ----------
        workflow_run:
            The workflow run to finalize.
        status:
            Final workflow status.
        error:
            Optional error details for failed runs.
        """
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
# Helpers
# ---------------------------------------------------------------------------


def _sanitize_dirname(title: str) -> str:
    """Convert a book title into a safe directory name.

    Replaces characters that are problematic in file paths with
    underscores and collapses runs of underscores.
    """
    import re

    # Replace path-unsafe characters
    safe = re.sub(r'[<>:"/\\|?*]', "_", title)
    # Collapse multiple underscores/spaces
    safe = re.sub(r"[_\s]+", "_", safe)
    return safe.strip("_") or "untitled"
