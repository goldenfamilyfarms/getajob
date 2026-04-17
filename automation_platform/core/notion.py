"""Shared Notion API client for the automation platform.

Provides :class:`NotionPublisher` — the single entry point for all Notion
interactions across workflows.  Supports page creation, database record
management, file upload, sync state tracking, and dry-run mode.

Uses the Notion API v1 (``https://api.notion.com/v1/``).

All public methods are async.  Rate-limit errors (HTTP 429) are retried
with exponential backoff via :class:`RetryHandler`.

Validates: Requirements 10.1, 10.2, 10.3, 10.4, 10.5, 10.6
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy.orm import Session

from automation_platform.core.models import NotionSyncState
from automation_platform.core.retry import RetryHandler, StepResult, WorkflowStatus

logger = logging.getLogger("autoplatform.notion")

NOTION_API_BASE = "https://api.notion.com/v1"
NOTION_API_VERSION = "2022-06-28"


# ---------------------------------------------------------------------------
# Content block helpers
# ---------------------------------------------------------------------------


def heading_block(text: str, level: int = 2) -> dict[str, Any]:
    """Build a Notion heading block (level 1–3).

    Parameters
    ----------
    text:
        The heading text.
    level:
        Heading level (1, 2, or 3).  Defaults to 2.
    """
    level = max(1, min(3, level))
    key = f"heading_{level}"
    return {
        "object": "block",
        "type": key,
        key: {
            "rich_text": [{"type": "text", "text": {"content": text}}],
        },
    }


def paragraph_block(text: str) -> dict[str, Any]:
    """Build a Notion paragraph block."""
    return {
        "object": "block",
        "type": "paragraph",
        "paragraph": {
            "rich_text": [{"type": "text", "text": {"content": text}}],
        },
    }


def file_embed_block(url: str, caption: str = "") -> dict[str, Any]:
    """Build a Notion file embed block (external URL).

    Parameters
    ----------
    url:
        Public URL of the file to embed.
    caption:
        Optional caption text.
    """
    block: dict[str, Any] = {
        "object": "block",
        "type": "file",
        "file": {
            "type": "external",
            "external": {"url": url},
        },
    }
    if caption:
        block["file"]["caption"] = [
            {"type": "text", "text": {"content": caption}}
        ]
    return block


# ---------------------------------------------------------------------------
# NotionPublisher — Req 10.1–10.6
# ---------------------------------------------------------------------------


class NotionPublisher:
    """Async Notion API client with sync tracking and dry-run support.

    Parameters
    ----------
    api_key:
        Notion integration token (``ntn_…`` or ``secret_…``).
    session:
        Active SQLAlchemy session for sync state persistence.
    retry_handler:
        Optional :class:`RetryHandler` for rate-limit retries.
        Defaults to ``RetryHandler(max_retries=3, backoff_base=2.0)``.
    """

    def __init__(
        self,
        *,
        api_key: str,
        session: Session,
        retry_handler: RetryHandler | None = None,
    ) -> None:
        self._api_key = api_key
        self._session = session
        self._retry = retry_handler or RetryHandler(max_retries=3, backoff_base=2.0)
        self._dry_run = False
        self._http_client: httpx.AsyncClient | None = None

    # -- Dry-run control — Req 10.6 -----------------------------------------

    def set_dry_run(self, enabled: bool) -> None:
        """Toggle dry-run mode.

        When enabled, all API-calling methods generate and log payloads
        but do **not** send requests to Notion.
        """
        self._dry_run = enabled
        logger.info("Notion dry-run mode %s", "ENABLED" if enabled else "DISABLED")

    @property
    def dry_run(self) -> bool:
        """Whether dry-run mode is active."""
        return self._dry_run

    # -- HTTP helpers -------------------------------------------------------

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Notion-Version": NOTION_API_VERSION,
            "Content-Type": "application/json",
        }

    async def _get_client(self) -> httpx.AsyncClient:
        """Return (or lazily create) the shared async HTTP client."""
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(
                base_url=NOTION_API_BASE,
                headers=self._headers(),
                timeout=30.0,
            )
        return self._http_client

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        step_name: str = "notion_request",
    ) -> StepResult:
        """Execute an HTTP request against the Notion API with retry on 429.

        Parameters
        ----------
        method:
            HTTP method (``POST``, ``PATCH``, ``GET``).
        path:
            API path relative to base (e.g. ``/pages``).
        json_body:
            JSON payload for the request body.
        step_name:
            Label for retry logging.

        Returns
        -------
        StepResult
            SUCCESS with response data, or FAILED / RETRYABLE_FAILURE.
        """
        if self._dry_run:
            logger.info(
                "[DRY-RUN] %s %s — payload:\n%s",
                method,
                path,
                json.dumps(json_body, indent=2, default=str) if json_body else "{}",
            )
            return StepResult(
                status=WorkflowStatus.SUCCESS,
                message=f"[DRY-RUN] {method} {path}",
                data={"dry_run": True, "payload": json_body},
            )

        async def _do_request() -> StepResult:
            client = await self._get_client()
            try:
                response = await client.request(method, path, json=json_body)

                if response.status_code == 429:
                    retry_after = response.headers.get("Retry-After", "unknown")
                    return StepResult(
                        status=WorkflowStatus.RETRYABLE_FAILURE,
                        message=(
                            f"Notion rate limit hit on {method} {path} "
                            f"(Retry-After: {retry_after})"
                        ),
                    )

                if response.status_code >= 400:
                    body = response.text
                    return StepResult(
                        status=WorkflowStatus.FAILED,
                        message=(
                            f"Notion API error {response.status_code} "
                            f"on {method} {path}: {body}"
                        ),
                    )

                return StepResult(
                    status=WorkflowStatus.SUCCESS,
                    message=f"{method} {path} succeeded",
                    data=response.json(),
                )

            except httpx.TimeoutException as exc:
                return StepResult(
                    status=WorkflowStatus.RETRYABLE_FAILURE,
                    message=f"Notion request timeout on {method} {path}: {exc}",
                )
            except httpx.HTTPError as exc:
                return StepResult(
                    status=WorkflowStatus.RETRYABLE_FAILURE,
                    message=f"Notion HTTP error on {method} {path}: {exc}",
                )

        return await self._retry.execute(_do_request, step_name=step_name)

    # -- Page operations — Req 10.1 -----------------------------------------

    async def create_page(
        self,
        parent_id: str,
        title: str,
        content_blocks: list[dict[str, Any]] | None = None,
    ) -> str | None:
        """Create a Notion page under a parent page.

        Parameters
        ----------
        parent_id:
            The Notion page ID to use as parent.
        title:
            Page title.
        content_blocks:
            Optional list of Notion block objects (headings, paragraphs,
            file embeds) to include as page children.

        Returns
        -------
        str | None
            The created page's ID, or ``None`` on failure / dry-run.
        """
        payload: dict[str, Any] = {
            "parent": {"page_id": parent_id},
            "properties": {
                "title": [{"text": {"content": title}}],
            },
        }
        if content_blocks:
            payload["children"] = content_blocks

        result = await self._request(
            "POST", "/pages", json_body=payload, step_name="create_page"
        )

        if result.status is WorkflowStatus.SUCCESS and result.data:
            page_id = result.data.get("id")
            if page_id and not self._dry_run:
                logger.info("Created Notion page '%s' → %s", title, page_id)
            return page_id
        else:
            logger.error("Failed to create page '%s': %s", title, result.message)
            return None

    async def update_page(
        self,
        page_id: str,
        properties: dict[str, Any],
    ) -> bool:
        """Update properties on an existing Notion page.

        Parameters
        ----------
        page_id:
            The Notion page ID to update.
        properties:
            Notion property objects to set.

        Returns
        -------
        bool
            ``True`` if the update succeeded.
        """
        payload = {"properties": properties}
        result = await self._request(
            "PATCH",
            f"/pages/{page_id}",
            json_body=payload,
            step_name="update_page",
        )

        if result.status is WorkflowStatus.SUCCESS:
            logger.info("Updated Notion page %s", page_id)
            return True
        else:
            logger.error("Failed to update page %s: %s", page_id, result.message)
            return False

    # -- Database operations — Req 10.2 -------------------------------------

    async def create_database_record(
        self,
        database_id: str,
        properties: dict[str, Any],
    ) -> str | None:
        """Create a record in a Notion database.

        Parameters
        ----------
        database_id:
            The Notion database ID.
        properties:
            Notion property objects for the new record.

        Returns
        -------
        str | None
            The created record's page ID, or ``None`` on failure / dry-run.
        """
        payload: dict[str, Any] = {
            "parent": {"database_id": database_id},
            "properties": properties,
        }

        result = await self._request(
            "POST",
            "/pages",
            json_body=payload,
            step_name="create_database_record",
        )

        if result.status is WorkflowStatus.SUCCESS and result.data:
            record_id = result.data.get("id")
            if record_id and not self._dry_run:
                logger.info(
                    "Created Notion DB record in %s → %s", database_id, record_id
                )
            return record_id
        else:
            logger.error(
                "Failed to create DB record in %s: %s",
                database_id,
                result.message,
            )
            return None

    # -- File upload — Req 10.3 ---------------------------------------------

    async def upload_file(
        self,
        page_id: str,
        file_path: str | Path,
    ) -> bool:
        """Upload a file as an embed block on a Notion page.

        Notion's API does not support direct binary uploads for
        integration tokens.  This method appends a file embed block
        referencing the local file path.  For actual hosting, the file
        should be uploaded to an external service first and the URL
        passed via :func:`file_embed_block`.

        For dry-run mode, the payload is logged without sending.

        Parameters
        ----------
        page_id:
            The Notion page to append the file block to.
        file_path:
            Path to the local file.

        Returns
        -------
        bool
            ``True`` if the block was appended successfully.
        """
        file_path = Path(file_path)
        if not file_path.exists() and not self._dry_run:
            logger.error("File not found: %s", file_path)
            return False

        # Append a file reference block to the page
        block = {
            "object": "block",
            "type": "paragraph",
            "paragraph": {
                "rich_text": [
                    {
                        "type": "text",
                        "text": {
                            "content": f"📎 Attached file: {file_path.name}",
                        },
                    }
                ],
            },
        }

        payload = {"children": [block]}
        result = await self._request(
            "PATCH",
            f"/blocks/{page_id}/children",
            json_body=payload,
            step_name="upload_file",
        )

        if result.status is WorkflowStatus.SUCCESS:
            logger.info("Appended file reference for '%s' to page %s", file_path.name, page_id)
            return True
        else:
            logger.error(
                "Failed to upload file '%s' to page %s: %s",
                file_path.name,
                page_id,
                result.message,
            )
            return False

    # -- Sync state tracking — Req 10.4 -------------------------------------

    async def track_sync(
        self,
        item_id: str,
        notion_page_id: str,
    ) -> None:
        """Record or update sync state for an item in the database.

        Creates a new :class:`NotionSyncState` record if the item hasn't
        been synced before, or updates the existing record with the new
        page ID and timestamp.

        Parameters
        ----------
        item_id:
            Unique identifier for the synced item (workflow-defined).
        notion_page_id:
            The Notion page ID the item was synced to.
        """
        existing = (
            self._session.query(NotionSyncState)
            .filter_by(item_id=item_id)
            .first()
        )

        now = datetime.now(timezone.utc)

        if existing:
            existing.notion_page_id = notion_page_id
            existing.sync_status = "synced"
            existing.last_synced = now
            logger.info(
                "Updated sync state for item '%s' → page %s",
                item_id,
                notion_page_id,
            )
        else:
            state = NotionSyncState(
                item_id=item_id,
                notion_page_id=notion_page_id,
                sync_status="synced",
                last_synced=now,
            )
            self._session.add(state)
            logger.info(
                "Created sync state for item '%s' → page %s",
                item_id,
                notion_page_id,
            )

        self._session.commit()

    async def is_synced(self, item_id: str) -> bool:
        """Check whether an item has been synced to Notion.

        Parameters
        ----------
        item_id:
            The item identifier to check.

        Returns
        -------
        bool
            ``True`` if a sync state record exists with status ``"synced"``.
        """
        existing = (
            self._session.query(NotionSyncState)
            .filter_by(item_id=item_id, sync_status="synced")
            .first()
        )
        return existing is not None

    # -- Cleanup ------------------------------------------------------------

    async def close(self) -> None:
        """Close the underlying HTTP client."""
        if self._http_client and not self._http_client.is_closed:
            await self._http_client.aclose()
            logger.debug("Notion HTTP client closed.")
