"""Retry handler with exponential backoff and standard workflow status codes.

Provides :class:`WorkflowStatus` (the platform-wide result enum),
:class:`StepResult` (lightweight result container), and
:class:`RetryHandler` (async retry executor with exponential backoff).

Validates: Requirements 8.1–8.5
"""

from __future__ import annotations

import asyncio
import enum
import logging
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable, TypeVar

T = TypeVar("T")

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# WorkflowStatus enum — Req 8.1
# ---------------------------------------------------------------------------


class WorkflowStatus(str, enum.Enum):
    """Standard result status for every workflow step.

    Inherits from ``str`` so values serialize cleanly to JSON.
    """

    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    RETRYABLE_FAILURE = "RETRYABLE_FAILURE"
    USER_INPUT_REQUIRED = "USER_INPUT_REQUIRED"
    SKIPPED = "SKIPPED"
    PARTIAL_SUCCESS = "PARTIAL_SUCCESS"


# ---------------------------------------------------------------------------
# StepResult dataclass — lightweight result container
# ---------------------------------------------------------------------------


@dataclass
class StepResult:
    """Outcome of a single workflow step execution.

    Parameters
    ----------
    status:
        The :class:`WorkflowStatus` indicating the outcome.
    message:
        Human-readable description of what happened.
    data:
        Optional payload (e.g. scraped records, generated paths).
    attempts:
        How many times the operation was attempted.
    error_details:
        Per-attempt error messages collected during retries.
    """

    status: WorkflowStatus
    message: str = ""
    data: dict | None = None
    attempts: int = 1
    error_details: list[str] | None = None


# ---------------------------------------------------------------------------
# RetryHandler — Req 8.2, 8.4, 8.5
# ---------------------------------------------------------------------------


class RetryHandler:
    """Retry async operations returning :class:`StepResult` with exponential backoff.

    Only results with status :attr:`WorkflowStatus.RETRYABLE_FAILURE` are
    retried.  All other statuses (SUCCESS, FAILED, USER_INPUT_REQUIRED,
    SKIPPED, PARTIAL_SUCCESS) are returned immediately.

    After *max_retries* consecutive retryable failures the status is
    escalated to :attr:`WorkflowStatus.FAILED` and all per-attempt error
    details are included in the returned :class:`StepResult`.

    Parameters
    ----------
    max_retries:
        Maximum number of retry attempts (does **not** include the initial
        attempt).  For example ``max_retries=3`` means up to 4 total
        executions (1 initial + 3 retries).
    backoff_base:
        Base for exponential backoff.  Delay before retry *n* is
        ``backoff_base ** n`` seconds (1-indexed).
    """

    def __init__(self, max_retries: int = 3, backoff_base: float = 2.0) -> None:
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        if backoff_base <= 0:
            raise ValueError("backoff_base must be > 0")
        self.max_retries = max_retries
        self.backoff_base = backoff_base

    async def execute(
        self,
        operation: Callable[[], Awaitable[StepResult]],
        step_name: str,
    ) -> StepResult:
        """Run *operation*, retrying on RETRYABLE_FAILURE with exponential backoff.

        Parameters
        ----------
        operation:
            An async callable (no arguments) that returns a :class:`StepResult`.
        step_name:
            Label used in log messages for context.

        Returns
        -------
        StepResult
            The final result — either the first non-retryable outcome, or a
            FAILED result after all retries are exhausted.
        """
        error_details: list[str] = []
        total_attempts = self.max_retries + 1  # initial + retries

        for attempt in range(1, total_attempts + 1):
            result = await operation()

            if result.status is not WorkflowStatus.RETRYABLE_FAILURE:
                # Non-retryable outcome — return immediately.
                result.attempts = attempt
                if error_details:
                    result.error_details = error_details
                return result

            # Collect the error detail for this attempt.
            detail = result.message or f"Attempt {attempt} failed (no message)"
            error_details.append(detail)

            if attempt < total_attempts:
                delay = self.backoff_base ** attempt
                logger.warning(
                    "[%s] Attempt %d/%d failed (%s) — retrying in %.1fs",
                    step_name,
                    attempt,
                    total_attempts,
                    detail,
                    delay,
                )
                await asyncio.sleep(delay)
            else:
                logger.error(
                    "[%s] All %d attempts exhausted — escalating to FAILED",
                    step_name,
                    total_attempts,
                )

        # All attempts exhausted — escalate to FAILED.
        return StepResult(
            status=WorkflowStatus.FAILED,
            message=f"Step '{step_name}' failed after {total_attempts} attempts",
            attempts=total_attempts,
            error_details=error_details,
        )


# ---------------------------------------------------------------------------
# Synchronous retry — consolidated from autofill_pw/retry.py
# ---------------------------------------------------------------------------


class ElementNotFoundError(Exception):
    """Raised when a target element cannot be found in the accessibility snapshot."""


def with_retry(
    fn: Callable[[], T],
    max_attempts: int = 3,
    backoff: float = 2.0,
    retryable: tuple[type[Exception], ...] = (TimeoutError, ElementNotFoundError),
) -> T:
    """Execute *fn* with exponential backoff retry on transient errors.

    On each retryable failure the delay doubles:
    ``delay = backoff * 2 ** (attempt - 1)``

    Logs each retry attempt with attempt number, context, and error message.
    Raises the last exception if all *max_attempts* are exhausted.
    """
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            return fn()
        except retryable as exc:
            last_exc = exc
            if attempt < max_attempts:
                delay = backoff * (2 ** (attempt - 1))
                logger.warning(
                    "Attempt %d/%d failed (%s: %s) — retrying in %.1fs",
                    attempt,
                    max_attempts,
                    type(exc).__name__,
                    exc,
                    delay,
                )
                time.sleep(delay)
            else:
                logger.error(
                    "All %d attempts exhausted (%s: %s)",
                    max_attempts,
                    type(exc).__name__,
                    exc,
                )
    # Only reached when max_attempts >= 1 and all attempts failed.
    raise last_exc  # type: ignore[misc]
