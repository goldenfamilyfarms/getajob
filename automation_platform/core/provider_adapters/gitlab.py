"""GitLab provider adapter.

Concrete :class:`ProviderAdapter` implementation for the GitLab REST API.
Resolves authentication from the ``AUTOPLATFORM_GITLAB_TOKEN`` env var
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

_GITLAB_API_BASE = "https://gitlab.com/api/v4"


class GitLabProviderAdapter(ProviderAdapter):
    """GitLab REST API adapter with token auth and rate limit handling.

    Parameters
    ----------
    config_manager:
        ConfigManager for secret resolution.
    base_url:
        Override the GitLab API base URL for self-hosted instances.
    timeout:
        HTTP request timeout in seconds.
    """

    def __init__(
        self,
        config_manager=None,
        *,
        base_url: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        super().__init__(config_manager, timeout=timeout)
        self._base_url = (base_url or _GITLAB_API_BASE).rstrip("/")
        self._token: str = ""

    @property
    def provider_name(self) -> str:
        return "gitlab"

    async def authenticate(self) -> StepResult:
        """Resolve GitLab token and verify with a ``/user`` call."""
        token = self._resolve_secret("gitlab_token")
        if not token:
            return self._auth_failure(
                "AUTOPLATFORM_GITLAB_TOKEN is not set or empty"
            )

        self._token = token
        client = self._get_client()

        try:
            resp = await client.get(
                f"{self._base_url}/user",
                headers=self._auth_headers(),
            )
            if resp.status_code == 401:
                return self._auth_failure("Invalid GitLab token (401 Unauthorized)")
            resp.raise_for_status()
        except httpx.HTTPStatusError as exc:
            return self._auth_failure(str(exc))
        except httpx.RequestError as exc:
            return self._auth_failure(f"Connection error: {exc}")

        self._authenticated = True
        logger.info("[gitlab] Authenticated successfully")
        return StepResult(status=WorkflowStatus.SUCCESS, message="GitLab authenticated")

    async def execute_request(
        self,
        method: str,
        endpoint: str,
        **kwargs: Any,
    ) -> StepResult:
        """Execute a request against the GitLab API.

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
                headers=self._auth_headers(),
                **kwargs,
            )

            if resp.status_code == 429:
                await self.handle_rate_limit(resp)
                return StepResult(
                    status=WorkflowStatus.RETRYABLE_FAILURE,
                    message=f"[gitlab] Rate limited on {method} {endpoint}",
                )

            resp.raise_for_status()
            data = resp.json() if resp.content else {}
            return StepResult(
                status=WorkflowStatus.SUCCESS,
                message=f"[gitlab] {method} {endpoint} succeeded",
                data=data,
            )

        except httpx.HTTPStatusError as exc:
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=f"[gitlab] HTTP error: {exc}",
            )
        except httpx.RequestError as exc:
            return StepResult(
                status=WorkflowStatus.RETRYABLE_FAILURE,
                message=f"[gitlab] Connection error: {exc}",
            )

    async def handle_rate_limit(self, response: httpx.Response) -> None:
        """Wait for GitLab rate limit reset.

        GitLab uses ``Retry-After`` or ``RateLimit-Reset`` headers.
        """
        await self._wait_retry_after(response)

    def _auth_headers(self) -> dict[str, str]:
        """Build authorization headers for GitLab API requests."""
        return {
            "PRIVATE-TOKEN": self._token,
            "Content-Type": "application/json",
        }
