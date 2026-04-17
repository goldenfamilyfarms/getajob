"""Provider adapter abstract base class.

Defines :class:`ProviderAdapter` — the ABC that every external service
adapter must implement — with standard methods for authentication,
request execution, and rate limit handling.

Validates: Requirements 13.1, 13.3, 13.4, 13.5
"""

from __future__ import annotations

import asyncio
import logging
from abc import ABC, abstractmethod
from typing import Any

import httpx

from automation_platform.core.config import ConfigManager
from automation_platform.core.retry import StepResult, WorkflowStatus

logger = logging.getLogger(__name__)


class ProviderAdapter(ABC):
    """Abstract base class for shared external service adapters.

    Concrete subclasses implement :meth:`authenticate`,
    :meth:`execute_request`, and :meth:`handle_rate_limit` for a
    specific provider (GitHub, GitLab, Jira, Notion).

    Parameters
    ----------
    config_manager:
        A :class:`ConfigManager` instance used to resolve authentication
        credentials from environment variables.
    timeout:
        HTTP request timeout in seconds.
    """

    def __init__(
        self,
        config_manager: ConfigManager | None = None,
        *,
        timeout: float = 30.0,
    ) -> None:
        self._config_manager = config_manager or ConfigManager()
        self._timeout = timeout
        self._authenticated = False
        self._client: httpx.AsyncClient | None = None

    # -- abstract interface -------------------------------------------------

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Human-readable name of the provider (e.g. ``"github"``)."""
        ...

    @abstractmethod
    async def authenticate(self) -> StepResult:
        """Resolve credentials and verify connectivity.

        Returns a :class:`StepResult` with ``SUCCESS`` on success, or
        ``FAILED`` with the service name and auth error on failure.
        """
        ...

    @abstractmethod
    async def execute_request(
        self,
        method: str,
        endpoint: str,
        **kwargs: Any,
    ) -> StepResult:
        """Execute an HTTP request against the provider API.

        Parameters
        ----------
        method:
            HTTP method (``GET``, ``POST``, ``PUT``, ``DELETE``, etc.).
        endpoint:
            API endpoint path (appended to the provider's base URL).
        **kwargs:
            Additional keyword arguments passed to ``httpx.AsyncClient.request``
            (e.g. ``json``, ``params``, ``headers``).

        Returns
        -------
        StepResult
            ``SUCCESS`` with response data, ``RETRYABLE_FAILURE`` on rate
            limit, or ``FAILED`` on unrecoverable errors.
        """
        ...

    @abstractmethod
    async def handle_rate_limit(self, response: httpx.Response) -> None:
        """Wait for the retry-after period indicated by a rate limit response.

        Parameters
        ----------
        response:
            The HTTP response containing rate limit headers.
        """
        ...

    # -- shared helpers -----------------------------------------------------

    def _get_client(self) -> httpx.AsyncClient:
        """Return (or lazily create) the shared ``httpx.AsyncClient``."""
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=self._timeout)
        return self._client

    async def close(self) -> None:
        """Close the underlying HTTP client."""
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    def _resolve_secret(self, key: str) -> str | None:
        """Resolve a secret from env vars via ConfigManager.

        Returns ``None`` (instead of raising) when the secret is not set.
        """
        try:
            return self._config_manager.get_secret(key)
        except Exception:
            return None

    async def _wait_retry_after(self, response: httpx.Response) -> float:
        """Parse ``Retry-After`` header and sleep for the indicated period.

        Falls back to 60 seconds when the header is missing or unparseable.

        Returns the number of seconds waited.
        """
        retry_after = response.headers.get("Retry-After", "")
        try:
            wait_seconds = float(retry_after)
        except (ValueError, TypeError):
            wait_seconds = 60.0

        logger.warning(
            "[%s] Rate limited — waiting %.1fs before retry",
            self.provider_name,
            wait_seconds,
        )
        await asyncio.sleep(wait_seconds)
        return wait_seconds

    def _auth_failure(self, error_msg: str) -> StepResult:
        """Build a standard FAILED StepResult for authentication errors."""
        msg = f"[{self.provider_name}] Authentication failed: {error_msg}"
        logger.error(msg)
        return StepResult(
            status=WorkflowStatus.FAILED,
            message=msg,
        )
