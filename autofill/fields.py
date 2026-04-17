"""Field handler for text inputs and file uploads.

Provides LocatorChain (ordered locator strategies), fill_text_field
(clear + send_keys with retry and validation), and upload_file
(file input interaction with fallback strategies).
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass

from selenium.common.exceptions import NoSuchElementException
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from autofill.report import FillResult
from autofill.retry import with_retry
from autofill.validator import validate_file_upload, validate_text_field

logger = logging.getLogger(__name__)

# Mapping from short strategy names to Selenium By constants.
BY_MAP: dict[str, str] = {
    "id": By.ID,
    "name": By.NAME,
    "css": By.CSS_SELECTOR,
    "xpath": By.XPATH,
}


@dataclass
class LocatorChain:
    """Ordered list of (By, selector) pairs to try for a field."""

    field_name: str
    required: bool
    strategies: list[tuple[str, str]]  # e.g. [("id", "first_name"), ("name", "first_name")]


def fill_text_field(
    driver: WebDriver,
    value: str,
    locators: LocatorChain,
    retry_max: int = 3,
    backoff: float = 2.0,
) -> FillResult:
    """Fill a text field with retry logic. Validates after fill."""

    def _attempt() -> FillResult:
        for strategy, selector in locators.strategies:
            by = BY_MAP.get(strategy, strategy)
            try:
                element = driver.find_element(by, selector)
            except NoSuchElementException:
                continue

            # Clear existing content, then type the new value.
            element.clear()
            element.send_keys(value)

            # Validate the value was entered correctly.
            passed, actual = validate_text_field(driver, element, value)
            locator_label = f"{strategy}={selector}"

            if passed:
                return FillResult(
                    field_name=locators.field_name,
                    status="success",
                    value_intended=value,
                    value_actual=actual,
                    locator_used=locator_label,
                )

            # Validation failed — report as manual_attention.
            return FillResult(
                field_name=locators.field_name,
                status="manual_attention",
                value_intended=value,
                value_actual=actual,
                locator_used=locator_label,
                error=f"Validation mismatch: expected {value!r}, got {actual!r}",
            )

        # No locator strategy found the element.
        attempted = ", ".join(f"{s}={sel}" for s, sel in locators.strategies)
        status = "failed" if locators.required else "skipped"
        log_fn = logger.error if locators.required else logger.warning
        log_fn(
            "No locator succeeded for %s field %r — tried: %s",
            "required" if locators.required else "optional",
            locators.field_name,
            attempted,
        )
        raise _LocatorExhausted(locators.field_name, attempted, status)

    try:
        return with_retry(_attempt, max_attempts=retry_max, backoff=backoff)
    except _LocatorExhausted as exc:
        return FillResult(
            field_name=locators.field_name,
            status=exc.status,
            value_intended=value,
            error=f"All locators exhausted: {exc.attempted}",
            attempts=retry_max,
        )
    except Exception as exc:
        status = "failed" if locators.required else "skipped"
        return FillResult(
            field_name=locators.field_name,
            status=status,
            value_intended=value,
            error=str(exc),
            attempts=retry_max,
        )


def upload_file(
    driver: WebDriver,
    file_path: str,
    retry_max: int = 3,
    backoff: float = 2.0,
) -> FillResult:
    """Upload a file via the file input element.

    Tries CSS selector first, then XPath fallback to locate the
    ``<input type="file">`` element.  Sends the absolute path and
    validates upload confirmation.
    """
    abs_path = os.path.abspath(file_path)

    file_input_strategies: list[tuple[str, str]] = [
        (By.CSS_SELECTOR, "input[type='file']"),
        (By.XPATH, "//input[@type='file']"),
    ]

    def _attempt() -> FillResult:
        for by, selector in file_input_strategies:
            try:
                element = driver.find_element(by, selector)
            except NoSuchElementException:
                continue

            element.send_keys(abs_path)

            passed, confirmation = validate_file_upload(driver)
            locator_label = f"{by}={selector}"

            if passed:
                return FillResult(
                    field_name="resume",
                    status="success",
                    value_intended=abs_path,
                    value_actual=confirmation,
                    locator_used=locator_label,
                )

            # Upload happened but no confirmation detected.
            return FillResult(
                field_name="resume",
                status="manual_attention",
                value_intended=abs_path,
                value_actual=confirmation,
                locator_used=locator_label,
                error="File sent but no upload confirmation detected",
            )

        # No file input found at all.
        logger.error("File input element not found for upload")
        raise _LocatorExhausted(
            "resume",
            ", ".join(f"{by}={sel}" for by, sel in file_input_strategies),
            "manual_attention",
        )

    try:
        return with_retry(_attempt, max_attempts=retry_max, backoff=backoff)
    except _LocatorExhausted as exc:
        return FillResult(
            field_name="resume",
            status="manual_attention",
            value_intended=abs_path,
            error=f"File input not found: {exc.attempted}",
            attempts=retry_max,
        )
    except Exception as exc:
        return FillResult(
            field_name="resume",
            status="manual_attention",
            value_intended=abs_path,
            error=str(exc),
            attempts=retry_max,
        )


class _LocatorExhausted(Exception):
    """Internal signal: all locator strategies exhausted."""

    def __init__(self, field_name: str, attempted: str, status: str) -> None:
        self.field_name = field_name
        self.attempted = attempted
        self.status = status
        super().__init__(f"All locators exhausted for {field_name}: {attempted}")
