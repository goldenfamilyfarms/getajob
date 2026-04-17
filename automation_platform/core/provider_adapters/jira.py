"""Jira provider adapter.

Concrete :class:`ProviderAdapter` implementation for the Jira REST API.
Resolves authentication from the ``AUTOPLATFORM_JIRA_TOKEN`` env var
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


class JiraProviderAdapter(ProviderAdapter):
    """Jira REST API adapter with token auth and rate limit handling.

    Parameters
    ----------
    config_manager:
        ConfigManager for secret resolution.
    base_url:
        Jira instance base URL (e.g. ``https://myorg.atlassian.net``).
    user_email:
        Email address for Jira API basic auth (paired with API token).
    timeout:
        HTTP request timeout in seconds.
    """

    def __init__(
        self,
        config_manager=None,
        *,
        base_url: str = "",
        user_email: str = "",
        timeout: float = 30.0,
    ) -> None:
        super().__init__(config_manager, timeout=timeout)
        self._base_url = base_url.rstrip("/")
        self._user_email = user_email
        self._token: str = ""

    @property
    def provider_name(self) -> str:
        return "jira"

    async def authenticate(self) -> StepResult:
        """Resolve Jira token and verify with a ``/myself`` call."""
        token = self._resolve_secret("jira_token")
        if not token:
            return self._auth_failure(
                "AUTOPLATFORM_JIRA_TOKEN is not set or empty"
            )

        if not self._base_url:
            return self._auth_failure(
                "Jira base_url is not configured"
            )

        self._token = token
        client = self._get_client()

        try:
            resp = await client.get(
                f"{self._base_url}/rest/api/3/myself",
                auth=(self._user_email, self._token) if self._user_email else None,
                headers=self._auth_headers(),
            )
            if resp.status_code == 401:
                return self._auth_failure("Invalid Jira credentials (401 Unauthorized)")
            resp.raise_for_status()
        except httpx.HTTPStatusError as exc:
            return self._auth_failure(str(exc))
        except httpx.RequestError as exc:
            return self._auth_failure(f"Connection error: {exc}")

        self._authenticated = True
        logger.info("[jira] Authenticated successfully")
        return StepResult(status=WorkflowStatus.SUCCESS, message="Jira authenticated")

    async def execute_request(
        self,
        method: str,
        endpoint: str,
        **kwargs: Any,
    ) -> StepResult:
        """Execute a request against the Jira API.

        Handles 429 rate limit responses by waiting for the retry-after
        period and returning RETRYABLE_FAILURE.
        """
        if not self._authenticated:
            auth_result = await self.authenticate()
            if auth_result.status != WorkflowStatus.SUCCESS:
                return auth_result

        client = self._get_client()
        url = f"{self._base_url}/{endpoint.lstrip('/')}"

        try:
            resp = await client.request(
                method,
                url,
                auth=(self._user_email, self._token) if self._user_email else None,
                headers=self._auth_headers(),
                **kwargs,
            )

            if resp.status_code == 429:
                await self.handle_rate_limit(resp)
                return StepResult(
                    status=WorkflowStatus.RETRYABLE_FAILURE,
                    message=f"[jira] Rate limited on {method} {endpoint}",
                )

            resp.raise_for_status()
            data = resp.json() if resp.content else {}
            return StepResult(
                status=WorkflowStatus.SUCCESS,
                message=f"[jira] {method} {endpoint} succeeded",
                data=data,
            )

        except httpx.HTTPStatusError as exc:
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=f"[jira] HTTP error: {exc}",
            )
        except httpx.RequestError as exc:
            return StepResult(
                status=WorkflowStatus.RETRYABLE_FAILURE,
                message=f"[jira] Connection error: {exc}",
            )

    async def handle_rate_limit(self, response: httpx.Response) -> None:
        """Wait for Jira rate limit reset using Retry-After header."""
        await self._wait_retry_after(response)

    def _auth_headers(self) -> dict[str, str]:
        """Build headers for Jira API requests."""
        return {
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
