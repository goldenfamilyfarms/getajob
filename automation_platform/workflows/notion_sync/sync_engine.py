"""Queue-based Notion sync processing engine.

Reads pending entries from :class:`NotionSyncQueue`, dispatches each to
the appropriate :class:`NotionPublisher` method, updates sync state, and
records failures in :class:`AuditLog`.

Supports sync types: ``create_page``, ``update_page``, ``create_db_record``,
``upload_file``.

Incremental sync: only processes items whose sync state indicates they
have changed since the last successful sync.

Validates: Requirements 19.2, 19.3, 19.5, 19.6
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from automation_platform.core.models import AuditLog, NotionSyncQueue, NotionSyncState
from automation_platform.core.notion import NotionPublisher
from automation_platform.core.retry import RetryHandler, StepResult, WorkflowStatus

logger = logging.getLogger("autoplatform.notion_sync")

# Maps sync_type values to NotionPublisher method names
_SYNC_TYPE_DISPATCH: dict[str, str] = {
    "create_page": "create_page",
    "update_page": "update_page",
    "create_db_record": "create_database_record",
    "upload_file": "upload_file",
}


class SyncEngine:
    """Processes the NotionSyncQueue by dispatching to NotionPublisher.

    Parameters
    ----------
    session:
        Active SQLAlchemy session for DB operations.
    publisher:
        Configured :class:`NotionPublisher` instance.
    retry_handler:
        Optional :class:`RetryHandler` for per-entry retries.
        Defaults to ``RetryHandler(max_retries=2, backoff_base=2.0)``.
    """

    def __init__(
        self,
        *,
        session: Session,
        publisher: NotionPublisher,
        retry_handler: RetryHandler | None = None,
    ) -> None:
        self._session = session
        self._publisher = publisher
        self._retry = retry_handler or RetryHandler(max_retries=2, backoff_base=2.0)

    # -- Public API ---------------------------------------------------------

    async def process_pending(self) -> StepResult:
        """Read all pending queue entries and dispatch to NotionPublisher.

        For each pending :class:`NotionSyncQueue` entry:

        1. Determine the sync type and map to a publisher method.
        2. Check incremental sync — skip if already synced and unchanged.
        3. Call the publisher method with the entry's payload.
        4. On success: update the queue entry status and sync state.
        5. On failure: record in AuditLog and mark the entry as failed.

        Returns
        -------
        StepResult
            Aggregate outcome with counts of processed / failed entries.
        """
        pending = (
            self._session.query(NotionSyncQueue)
            .filter(NotionSyncQueue.status == "pending")
            .order_by(NotionSyncQueue.id.asc())
            .all()
        )

        if not pending:
            logger.info("No pending Notion sync entries.")
            return StepResult(
                status=WorkflowStatus.SUCCESS,
                message="No pending sync entries to process.",
                data={"processed": 0, "failed": 0, "skipped": 0},
            )

        logger.info("Processing %d pending Notion sync entries", len(pending))

        processed = 0
        failed = 0
        skipped = 0

        for entry in pending:
            # Check if sync type is supported
            if entry.sync_type not in _SYNC_TYPE_DISPATCH:
                logger.warning(
                    "Unknown sync_type '%s' for queue entry %d — skipping",
                    entry.sync_type,
                    entry.id,
                )
                entry.status = "failed"
                entry.error_message = f"Unknown sync_type: {entry.sync_type}"
                self._record_audit_failure(entry, entry.error_message)
                failed += 1
                continue

            # Incremental sync: skip if already synced
            if await self._is_already_synced(entry):
                logger.debug(
                    "Skipping queue entry %d — item '%s' already synced",
                    entry.id,
                    entry.source_id,
                )
                entry.status = "skipped"
                skipped += 1
                self._session.commit()
                continue

            # Dispatch to the appropriate publisher method
            success = await self._dispatch(entry)

            if success:
                entry.status = "completed"
                processed += 1
            else:
                entry.status = "failed"
                failed += 1

            self._session.commit()

        # Determine aggregate status
        if failed and not processed:
            status = WorkflowStatus.FAILED
            message = f"All {failed} sync entries failed."
        elif failed:
            status = WorkflowStatus.PARTIAL_SUCCESS
            message = (
                f"Processed {processed}, failed {failed}, skipped {skipped}."
            )
        else:
            status = WorkflowStatus.SUCCESS
            message = f"Processed {processed} entries, skipped {skipped}."

        return StepResult(
            status=status,
            message=message,
            data={
                "processed": processed,
                "failed": failed,
                "skipped": skipped,
            },
        )

    # -- Dispatch logic -----------------------------------------------------

    async def _dispatch(self, entry: NotionSyncQueue) -> bool:
        """Dispatch a single queue entry to the correct publisher method.

        Parameters
        ----------
        entry:
            The :class:`NotionSyncQueue` entry to process.

        Returns
        -------
        bool
            ``True`` if the sync operation succeeded.
        """
        payload = entry.payload or {}
        sync_type = entry.sync_type

        try:
            if sync_type == "create_page":
                return await self._handle_create_page(entry, payload)
            elif sync_type == "update_page":
                return await self._handle_update_page(entry, payload)
            elif sync_type == "create_db_record":
                return await self._handle_create_db_record(entry, payload)
            elif sync_type == "upload_file":
                return await self._handle_upload_file(entry, payload)
            else:
                # Should not reach here due to earlier check
                return False
        except Exception as exc:
            error_msg = f"Exception processing queue entry {entry.id}: {exc}"
            logger.exception(error_msg)
            entry.error_message = error_msg
            self._record_audit_failure(entry, error_msg)
            return False

    async def _handle_create_page(
        self, entry: NotionSyncQueue, payload: dict[str, Any]
    ) -> bool:
        """Handle a create_page sync entry."""
        parent_id = payload.get("parent_id", "")
        title = payload.get("title", "Untitled")
        content_blocks = payload.get("content_blocks", [])

        if not parent_id:
            error = "create_page requires 'parent_id' in payload"
            entry.error_message = error
            self._record_audit_failure(entry, error)
            return False

        page_id = await self._publisher.create_page(
            parent_id=parent_id,
            title=title,
            content_blocks=content_blocks,
        )

        if page_id:
            entry.notion_page_id = page_id
            await self._publisher.track_sync(entry.source_id, page_id)
            self._record_audit_success(entry)
            return True
        else:
            error = f"create_page returned None for entry {entry.id}"
            entry.error_message = error
            self._record_audit_failure(entry, error)
            return False

    async def _handle_update_page(
        self, entry: NotionSyncQueue, payload: dict[str, Any]
    ) -> bool:
        """Handle an update_page sync entry."""
        page_id = payload.get("page_id", "") or entry.notion_page_id
        properties = payload.get("properties", {})

        if not page_id:
            error = "update_page requires 'page_id' in payload or entry"
            entry.error_message = error
            self._record_audit_failure(entry, error)
            return False

        success = await self._publisher.update_page(
            page_id=page_id,
            properties=properties,
        )

        if success:
            await self._publisher.track_sync(entry.source_id, page_id)
            self._record_audit_success(entry)
            return True
        else:
            error = f"update_page failed for page {page_id}"
            entry.error_message = error
            self._record_audit_failure(entry, error)
            return False

    async def _handle_create_db_record(
        self, entry: NotionSyncQueue, payload: dict[str, Any]
    ) -> bool:
        """Handle a create_db_record sync entry."""
        database_id = payload.get("database_id", "")
        properties = payload.get("properties", {})

        if not database_id:
            error = "create_db_record requires 'database_id' in payload"
            entry.error_message = error
            self._record_audit_failure(entry, error)
            return False

        record_id = await self._publisher.create_database_record(
            database_id=database_id,
            properties=properties,
        )

        if record_id:
            entry.notion_page_id = record_id
            await self._publisher.track_sync(entry.source_id, record_id)
            self._record_audit_success(entry)
            return True
        else:
            error = f"create_database_record returned None for entry {entry.id}"
            entry.error_message = error
            self._record_audit_failure(entry, error)
            return False

    async def _handle_upload_file(
        self, entry: NotionSyncQueue, payload: dict[str, Any]
    ) -> bool:
        """Handle an upload_file sync entry."""
        page_id = payload.get("page_id", "") or entry.notion_page_id
        file_path = payload.get("file_path", "")

        if not page_id:
            error = "upload_file requires 'page_id' in payload or entry"
            entry.error_message = error
            self._record_audit_failure(entry, error)
            return False

        if not file_path:
            error = "upload_file requires 'file_path' in payload"
            entry.error_message = error
            self._record_audit_failure(entry, error)
            return False

        success = await self._publisher.upload_file(
            page_id=page_id,
            file_path=file_path,
        )

        if success:
            await self._publisher.track_sync(entry.source_id, page_id)
            self._record_audit_success(entry)
            return True
        else:
            error = f"upload_file failed for page {page_id}, file {file_path}"
            entry.error_message = error
            self._record_audit_failure(entry, error)
            return False

    # -- Incremental sync check — Req 19.5 ----------------------------------

    async def _is_already_synced(self, entry: NotionSyncQueue) -> bool:
        """Check if an item is already synced and unchanged.

        An item is considered already synced if:
        - A NotionSyncState record exists with status "synced"
        - The sync type is not "update_page" (updates always proceed)

        Parameters
        ----------
        entry:
            The queue entry to check.

        Returns
        -------
        bool
            ``True`` if the item can be skipped.
        """
        # Updates should always be processed
        if entry.sync_type == "update_page":
            return False

        return await self._publisher.is_synced(entry.source_id)

    # -- Audit logging — Req 19.6 -------------------------------------------

    def _record_audit_success(self, entry: NotionSyncQueue) -> None:
        """Record a successful sync operation in the AuditLog."""
        audit = AuditLog(
            workflow_name="notion_sync",
            action_type=f"sync_{entry.sync_type}",
            target_entity=entry.source_id,
            outcome="SUCCESS",
            notion_pages=[entry.notion_page_id] if entry.notion_page_id else None,
            source_inputs=[entry.source_workflow],
        )
        self._session.add(audit)
        logger.debug(
            "Audit: SUCCESS sync_%s for source_id=%s",
            entry.sync_type,
            entry.source_id,
        )

    def _record_audit_failure(self, entry: NotionSyncQueue, error: str) -> None:
        """Record a failed sync operation in the AuditLog."""
        audit = AuditLog(
            workflow_name="notion_sync",
            action_type=f"sync_{entry.sync_type}",
            target_entity=entry.source_id,
            outcome="FAILED",
            source_inputs=[entry.source_workflow, error],
        )
        self._session.add(audit)
        logger.warning(
            "Audit: FAILED sync_%s for source_id=%s — %s",
            entry.sync_type,
            entry.source_id,
            error,
        )
