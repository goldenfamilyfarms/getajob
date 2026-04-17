"""Generic retry wrapper with fixed backoff.

Provides with_retry — executes a callable, retries on configurable
retryable exceptions up to max_attempts with fixed backoff interval.
"""

import logging
import time
from collections.abc import Callable
from typing import TypeVar

from selenium.common.exceptions import (
    ElementNotInteractableException,
    StaleElementReferenceException,
    TimeoutException,
)

T = TypeVar("T")

logger = logging.getLogger(__name__)


def with_retry(
    fn: Callable[[], T],
    max_attempts: int = 3,
    backoff: float = 2.0,
    retryable: tuple[type[Exception], ...] = (
        StaleElementReferenceException,
        TimeoutException,
        ElementNotInteractableException,
    ),
) -> T:
    """Execute *fn*, retrying on *retryable* exceptions.

    Uses fixed backoff (``time.sleep(backoff)``) between attempts.
    Raises the last caught exception if all *max_attempts* are exhausted.
    """
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            return fn()
        except retryable as exc:
            last_exc = exc
            if attempt < max_attempts:
                logger.warning(
                    "Attempt %d/%d failed (%s: %s) — retrying in %.1fs",
                    attempt,
                    max_attempts,
                    type(exc).__name__,
                    exc,
                    backoff,
                )
                time.sleep(backoff)
            else:
                logger.error(
                    "All %d attempts exhausted (%s: %s)",
                    max_attempts,
                    type(exc).__name__,
                    exc,
                )
    # Should only be reached when max_attempts >= 1 and all failed.
    raise last_exc  # type: ignore[misc]
