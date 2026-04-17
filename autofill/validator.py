"""Field validation functions for post-fill verification.

Provides validate_text_field (read-back value comparison),
validate_dropdown (selected option verification for native/React Select/custom),
and validate_file_upload (upload confirmation detection).
"""

from __future__ import annotations

import logging

from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import Select

from autofill.dropdowns import DropdownType, detect_dropdown_type

logger = logging.getLogger(__name__)


def validate_text_field(
    driver: WebDriver,
    element: WebElement,
    expected: str,
) -> tuple[bool, str | None]:
    """Read back a text field's value and compare to *expected*.

    Returns ``(passed, actual_value)``.  *actual_value* is ``None`` only
    when the read-back itself fails.
    """
    try:
        actual = element.get_attribute("value")
    except Exception:
        logger.exception("Failed to read value from text field")
        return False, None

    passed = actual == expected
    if not passed:
        logger.warning(
            "Text field validation failed: expected %r, got %r", expected, actual
        )
    return passed, actual


def validate_dropdown(
    driver: WebDriver,
    element: WebElement,
    expected: str,
) -> tuple[bool, str | None]:
    """Read the currently selected value from a dropdown and compare to *expected*.

    Strategy depends on dropdown type:
    - Native ``<select>``: read ``first_selected_option.text``
    - React Select: read ``.select__single-value`` text
    - Custom JS: read trigger element text

    Returns ``(passed, actual_value)``.
    """
    try:
        dd_type = detect_dropdown_type(element)
    except Exception:
        logger.exception("Failed to detect dropdown type during validation")
        return False, None

    actual: str | None = None

    try:
        if dd_type == DropdownType.NATIVE_SELECT:
            actual = Select(element).first_selected_option.text

        elif dd_type == DropdownType.REACT_SELECT:
            # The single-value span lives inside the control container.
            single_value_els = element.find_elements(
                By.CSS_SELECTOR, "[class*='select__single-value']"
            )
            if single_value_els:
                actual = single_value_els[0].text
            else:
                logger.warning("No select__single-value element found in React Select")

        elif dd_type == DropdownType.CUSTOM_JS:
            # Custom JS dropdowns typically display the selected value
            # as the trigger element's text content.
            actual = element.text

    except Exception:
        logger.exception("Failed to read selected value from %s dropdown", dd_type.value)
        return False, None

    if actual is None:
        return False, None

    passed = actual.strip().lower() == expected.strip().lower()
    if not passed:
        logger.warning(
            "Dropdown validation failed: expected %r, got %r", expected, actual
        )
    return passed, actual


def validate_file_upload(
    driver: WebDriver,
) -> tuple[bool, str | None]:
    """Check for an upload confirmation element on the page.

    Looks for common Greenhouse upload confirmation indicators:
    1. An element with a filename display (e.g. ``[data-field='resume'] .filename``)
    2. An element with a success/confirmation class

    Returns ``(passed, confirmation_text)``.
    """
    confirmation_selectors = [
        "[class*='filename']",
        "[class*='file-name']",
        "[class*='upload-success']",
        "[class*='attachment']",
        "[data-field='resume'] .filename",
        "span.file-uploaded",
    ]

    for selector in confirmation_selectors:
        try:
            els = driver.find_elements(By.CSS_SELECTOR, selector)
            if els:
                text = els[0].text.strip()
                if text:
                    logger.info("File upload confirmed: %s", text)
                    return True, text
        except Exception:
            continue

    logger.warning("No file upload confirmation element found")
    return False, None
