"""Notion provider adapter.

Concrete :class:`ProviderAdapter` implementation for the Notion API.
Resolves authentication from the ``AUTOPLATFORM_NOTION_API_KEY`` env var
via ConfigManager.

Validates: Requirements 13.2, 13.3, 13.4, 13.5
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from automation_platform.core.provider_adapters.base import ProviderAdapter
from automation_platform.core.retry import StepResult, WorkflowStatus

logger = logging.getLogger(__name__)

_NOTION_API_BASE = "https://api.notion.com/v1"
_NOTION_API_VERSION = "2022-06-28"


class NotionProviderAdapter(ProviderAdapter):
    """Notion API adapter with bearer token auth and rate limit handling."""

    def __init__(
        self,
        config_manager=None,
        *,
        timeout: float = 30.0,
    ) -> None:
        super().__init__(config_manager, timeout=timeout)
        self._token: str = ""

    @property
    def provider_name(self) -> str:
        return "notion"

    async def authenticate(self) -> StepResult:
        """Resolve Notion API key and verify with a ``/users/me`` call."""
        token = self._resolve_secret("notion_api_key")
        if not token:
            return self._auth_failure(
                "AUTOPLATFORM_NOTION_API_KEY is not set or empty"
            )

        self._token = token
        client = self._get_client()

        try:
            resp = await client.get(
                f"{_NOTION_API_BASE}/users/me",
                headers=self._auth_headers(),
            )
            if resp.status_code == 401:
                return self._auth_failure(
                    "Invalid Notion API key (401 Unauthorized)"
                )
            resp.raise_for_status()
        except httpx.HTTPStatusError as exc:
            return self._auth_failure(str(exc))
        except httpx.RequestError as exc:
            return self._auth_failure(f"Connection error: {exc}")

        self._authenticated = True
        logger.info("[notion] Authenticated successfully")
        return StepResult(status=WorkflowStatus.SUCCESS, message="Notion authenticated")

    async def execute_request(
        self,
        method: str,
        endpoint: str,
        **kwargs: Any,
    ) -> StepResult:
        """Execute a request against the Notion API.

        Handles 429 rate limit responses by waiting for the retry-after
        period and returning RETRYABLE_FAILURE.
        """
        if not self._authenticated:
            auth_result = await self.authenticate()
            if auth_result.status != WorkflowStatus.SUCCESS:
                return auth_result

        client = self._get_client()
        url = f"{_NOTION_API_BASE}/{endpoint.lstrip('/')}"

        try:
            resp = await client.request(
                method,
                url,
                headers=self._auth_headers(),
                **kwargs,
            )

            if resp.status_code == 429:
                await self.handle_rate_limit(resp)
                return StepResult(
                    status=WorkflowStatus.RETRYABLE_FAILURE,
                    message=f"[notion] Rate limited on {method} {endpoint}",
                )

            resp.raise_for_status()
            data = resp.json() if resp.content else {}
            return StepResult(
                status=WorkflowStatus.SUCCESS,
                message=f"[notion] {method} {endpoint} succeeded",
                data=data,
            )

        except httpx.HTTPStatusError as exc:
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=f"[notion] HTTP error: {exc}",
            )
        except httpx.RequestError as exc:
            return StepResult(
                status=WorkflowStatus.RETRYABLE_FAILURE,
                message=f"[notion] Connection error: {exc}",
            )

    async def handle_rate_limit(self, response: httpx.Response) -> None:
        """Wait for Notion rate limit reset using Retry-After header.

        Notion returns ``Retry-After`` in seconds.
        """
        await self._wait_retry_after(response)

    def _auth_headers(self) -> dict[str, str]:
        """Build authorization headers for Notion API requests."""
        return {
            "Authorization": f"Bearer {self._token}",
            "Notion-Version": _NOTION_API_VERSION,
            "Content-Type": "application/json",
        }
