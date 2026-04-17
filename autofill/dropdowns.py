"""Dropdown resolver for native, custom JS, and React Select comboboxes.

Detects dropdown type (native <select>, custom JS widget, React Select),
delegates to the appropriate interaction strategy, and validates selection.
Both Datadog and Grafana use React Select comboboxes as the primary type.
"""

from __future__ import annotations

import logging
from enum import Enum

from selenium.common.exceptions import ElementClickInterceptedException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import Select, WebDriverWait

from autofill.report import FillResult
from autofill.retry import with_retry

logger = logging.getLogger(__name__)


def _safe_click(driver: WebDriver, element: WebElement) -> None:
    """Click an element, scrolling into view and falling back to JS click.

    Handles ElementClickInterceptedException caused by sticky nav bars
    or other overlapping elements on Datadog/Greenhouse pages.
    """
    driver.execute_script(
        "arguments[0].scrollIntoView({block: 'center'});", element
    )
    try:
        element.click()
    except ElementClickInterceptedException:
        logger.debug("Regular click intercepted — falling back to JS click")
        driver.execute_script("arguments[0].click();", element)


class DropdownType(Enum):
    """Supported dropdown widget types."""

    NATIVE_SELECT = "native_select"
    CUSTOM_JS = "custom_js"
    REACT_SELECT = "react_select"


def detect_dropdown_type(element: WebElement) -> DropdownType:
    """Detect the dropdown type from element attributes.

    Check order:
    1. React Select — class contains "select__control" or "remix-css"
    2. Native select — tag_name == "select"
    3. Custom JS — role="listbox" or aria-haspopup="true"
    4. Default fallback — NATIVE_SELECT
    """
    classes = (element.get_attribute("class") or "").lower()

    if "select__control" in classes or "remix-css" in classes:
        return DropdownType.REACT_SELECT

    if element.tag_name.lower() == "select":
        return DropdownType.NATIVE_SELECT

    role = (element.get_attribute("role") or "").lower()
    aria_haspopup = (element.get_attribute("aria-haspopup") or "").lower()

    if role == "listbox" or aria_haspopup == "true":
        return DropdownType.CUSTOM_JS

    return DropdownType.NATIVE_SELECT


def match_option(options: list[str], value: str) -> str | None:
    """Find the best matching option for *value*.

    Priority:
    1. Exact case-insensitive match
    2. First case-insensitive substring match
    3. None if no match found

    O(n) where n = len(options). Two passes in worst case.
    """
    lower_value = value.lower()
    for opt in options:
        if opt.lower() == lower_value:
            return opt
    for opt in options:
        if lower_value in opt.lower():
            return opt
    return None


def select_native(driver: WebDriver, element: WebElement, value: str) -> str | None:
    """Use Selenium Select API on a native ``<select>`` element.

    Tries exact case-insensitive match first, then substring.
    Returns the selected option text, or ``None`` on failure.
    """
    try:
        sel = Select(element)
        options = [o.text for o in sel.options]
        matched = match_option(options, value)
        if matched is None:
            logger.warning(
                "No matching option for %r in native select. Available: %s",
                value,
                options,
            )
            return None
        sel.select_by_visible_text(matched)
        return matched
    except Exception:
        logger.exception("Failed to select %r in native <select>", value)
        return None


def select_react(
    driver: WebDriver,
    control: WebElement,
    value: str,
    timeout: int = 5,
) -> str | None:
    """Interact with a React Select combobox.

    Sequence:
    1. Click the control to open the dropdown (scroll + JS fallback)
    2. Find the input and type the target value
    3. Wait for matching option to appear
    4. Press Enter to confirm the selection

    Returns the matched option text, or ``None`` on failure.
    """
    try:
        _safe_click(driver, control)
        input_el = control.find_element(
            By.CSS_SELECTOR, "input[class*='select__input'], input"
        )
        input_el.send_keys(value)

        wait = WebDriverWait(driver, timeout)
        options_els = wait.until(
            EC.presence_of_all_elements_located(
                (By.CSS_SELECTOR, "[class*='select__option']")
            )
        )

        option_texts = [el.text for el in options_els]
        matched = match_option(option_texts, value)
        if matched is None:
            logger.warning(
                "No matching React Select option for %r. Available: %s",
                value,
                option_texts,
            )
            # Clear the typed text so the dropdown resets
            input_el.send_keys(Keys.ESCAPE)
            return None

        # Press Enter to select the first matching option
        input_el.send_keys(Keys.ENTER)
        return matched
    except Exception:
        logger.exception("Failed to select %r in React Select", value)
        return None


def select_custom_js(
    driver: WebDriver,
    trigger: WebElement,
    value: str,
    timeout: int = 5,
) -> str | None:
    """Interact with a custom JS dropdown widget.

    Clicks the trigger, waits for listbox/option elements, clicks the match.
    Returns the selected option text, or ``None`` on failure.
    """
    try:
        _safe_click(driver, trigger)

        wait = WebDriverWait(driver, timeout)
        options_els = wait.until(
            EC.presence_of_all_elements_located(
                (By.CSS_SELECTOR, "[role='option'], [role='listbox'] li")
            )
        )

        option_texts = [el.text for el in options_els]
        matched = match_option(option_texts, value)
        if matched is None:
            logger.warning(
                "No matching custom JS option for %r. Available: %s",
                value,
                option_texts,
            )
            return None

        for el in options_els:
            if el.text == matched:
                _safe_click(driver, el)
                break

        return matched
    except Exception:
        logger.exception("Failed to select %r in custom JS dropdown", value)
        return None


def select_react_multi(
    driver: WebDriver,
    control: WebElement,
    values: list[str],
    timeout: int = 5,
) -> list[str]:
    """Select multiple values in a React Select multi-select combobox.

    For each value: click control, type into input, wait for options,
    press Enter to confirm. Returns list of successfully selected values.

    Raises ValueError if no values were selected.
    """
    selected: list[str] = []
    for val in values:
        try:
            _safe_click(driver, control)
            input_el = control.find_element(
                By.CSS_SELECTOR, "input[class*='select__input'], input"
            )
            input_el.clear()
            input_el.send_keys(val)

            wait = WebDriverWait(driver, timeout)
            options_els = wait.until(
                EC.presence_of_all_elements_located(
                    (By.CSS_SELECTOR, "[class*='select__option']")
                )
            )

            option_texts = [el.text for el in options_els]
            matched = match_option(option_texts, val)
            if matched is None:
                logger.warning(
                    "No matching React Select option for %r. Available: %s",
                    val,
                    option_texts,
                )
                input_el.send_keys(Keys.ESCAPE)
                continue

            input_el.send_keys(Keys.ENTER)
            selected.append(matched)
        except Exception:
            logger.exception("Failed to select %r in React Select multi", val)

    if not selected:
        raise ValueError(f"No values selected from {values!r}")
    return selected


def select_dropdown_multi(
    driver: WebDriver,
    element: WebElement,
    values: list[str],
    retry_max: int = 3,
    backoff: float = 2.0,
) -> FillResult:
    """Select multiple values in a multi-select dropdown. React Select only.

    Returns a :class:`FillResult` with comma-joined selected values.
    """
    dd_type = detect_dropdown_type(element)
    if dd_type != DropdownType.REACT_SELECT:
        return FillResult(
            field_name="dropdown_multi",
            status="failed",
            value_intended=",".join(values),
            error=f"Multi-select only supported for React Select, got {dd_type.value}",
        )

    def _attempt() -> list[str]:
        return select_react_multi(driver, element, values)

    try:
        selected = with_retry(
            _attempt,
            max_attempts=retry_max,
            backoff=backoff,
            retryable=(Exception,),
        )
        joined = ",".join(selected)
        return FillResult(
            field_name="dropdown_multi",
            status="success",
            value_intended=",".join(values),
            value_actual=joined,
            locator_used=dd_type.value,
        )
    except Exception as exc:
        return FillResult(
            field_name="dropdown_multi",
            status="failed",
            value_intended=",".join(values),
            error=str(exc),
            attempts=retry_max,
        )


def select_dropdown(
    driver: WebDriver,
    element: WebElement,
    value: str,
    retry_max: int = 3,
    backoff: float = 2.0,
) -> FillResult:
    """Detect dropdown type, delegate to the appropriate handler, retry on failure.

    Returns a :class:`FillResult` with status ``"success"`` or ``"failed"``.
    """
    dd_type = detect_dropdown_type(element)
    logger.info("Detected dropdown type %s for value %r", dd_type.value, value)

    handler_map = {
        DropdownType.NATIVE_SELECT: lambda: select_native(driver, element, value),
        DropdownType.REACT_SELECT: lambda: select_react(driver, element, value),
        DropdownType.CUSTOM_JS: lambda: select_custom_js(driver, element, value),
    }
    handler = handler_map[dd_type]

    def _attempt() -> str:
        result = handler()
        if result is None:
            raise ValueError(f"No matching option for {value!r}")
        return result

    try:
        selected = with_retry(
            _attempt,
            max_attempts=retry_max,
            backoff=backoff,
            retryable=(Exception,),
        )
        return FillResult(
            field_name="dropdown",
            status="success",
            value_intended=value,
            value_actual=selected,
            locator_used=dd_type.value,
        )
    except Exception as exc:
        return FillResult(
            field_name="dropdown",
            status="failed",
            value_intended=value,
            error=str(exc),
            attempts=retry_max,
        )
