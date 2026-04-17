"""GitHub provider adapter.

Concrete :class:`ProviderAdapter` implementation for the GitHub REST API.
Resolves authentication from the ``AUTOPLATFORM_GITHUB_TOKEN`` env var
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

_GITHUB_API_BASE = "https://api.github.com"


class GitHubProviderAdapter(ProviderAdapter):
    """GitHub REST API adapter with token auth and rate limit handling."""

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
        return "github"

    async def authenticate(self) -> StepResult:
        """Resolve GitHub token and verify with a ``/user`` call."""
        token = self._resolve_secret("github_token")
        if not token:
            return self._auth_failure(
                "AUTOPLATFORM_GITHUB_TOKEN is not set or empty"
            )

        self._token = token
        client = self._get_client()

        try:
            resp = await client.get(
                f"{_GITHUB_API_BASE}/user",
                headers=self._auth_headers(),
            )
            if resp.status_code == 401:
                return self._auth_failure("Invalid GitHub token (401 Unauthorized)")
            resp.raise_for_status()
        except httpx.HTTPStatusError as exc:
            return self._auth_failure(str(exc))
        except httpx.RequestError as exc:
            return self._auth_failure(f"Connection error: {exc}")

        self._authenticated = True
        logger.info("[github] Authenticated successfully")
        return StepResult(status=WorkflowStatus.SUCCESS, message="GitHub authenticated")

    async def execute_request(
        self,
        method: str,
        endpoint: str,
        **kwargs: Any,
    ) -> StepResult:
        """Execute a request against the GitHub API.

        Handles 403/429 rate limit responses by waiting for the
        retry-after period and returning RETRYABLE_FAILURE.
        """
        if not self._authenticated:
            auth_result = await self.authenticate()
            if auth_result.status != WorkflowStatus.SUCCESS:
                return auth_result

        client = self._get_client()
        url = f"{_GITHUB_API_BASE}/{endpoint.lstrip('/')}"

        try:
            resp = await client.request(
                method,
                url,
                headers=self._auth_headers(),
                **kwargs,
            )

            if resp.status_code in (403, 429):
                await self.handle_rate_limit(resp)
                return StepResult(
                    status=WorkflowStatus.RETRYABLE_FAILURE,
                    message=f"[github] Rate limited on {method} {endpoint}",
                )

            resp.raise_for_status()
            data = resp.json() if resp.content else {}
            return StepResult(
                status=WorkflowStatus.SUCCESS,
                message=f"[github] {method} {endpoint} succeeded",
                data=data,
            )

        except httpx.HTTPStatusError as exc:
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=f"[github] HTTP error: {exc}",
            )
        except httpx.RequestError as exc:
            return StepResult(
                status=WorkflowStatus.RETRYABLE_FAILURE,
                message=f"[github] Connection error: {exc}",
            )

    async def handle_rate_limit(self, response: httpx.Response) -> None:
        """Wait for GitHub rate limit reset.

        GitHub uses ``X-RateLimit-Reset`` (Unix timestamp) or
        ``Retry-After`` (seconds).  Falls back to 60s.
        """
        retry_after = response.headers.get("Retry-After")
        if retry_after:
            await self._wait_retry_after(response)
            return

        # GitHub-specific: X-RateLimit-Reset is a Unix timestamp
        reset_ts = response.headers.get("X-RateLimit-Reset")
        if reset_ts:
            import time

            try:
                wait = max(float(reset_ts) - time.time(), 1.0)
            except (ValueError, TypeError):
                wait = 60.0
            logger.warning(
                "[github] Rate limited — waiting %.1fs (X-RateLimit-Reset)",
                wait,
            )
            import asyncio

            await asyncio.sleep(wait)
            return

        # Fallback
        await self._wait_retry_after(response)

    def _auth_headers(self) -> dict[str, str]:
        """Build authorization headers for GitHub API requests."""
        return {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
