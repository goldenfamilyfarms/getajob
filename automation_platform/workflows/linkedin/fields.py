"""Field locators and fill helpers.

Migrated from pw_autofill/fields.py. Provides LocatorStrategy, FieldLocator,
fill_text_field(), upload_file(), select_dropdown(), and related helpers for
interacting with form elements via Playwright.
"""

from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass

from playwright.async_api import Page, Locator, TimeoutError as PwTimeout

from automation_platform.workflows.linkedin.report_models import FillResult

logger = logging.getLogger(__name__)


@dataclass
class LocatorStrategy:
    """A single way to find a field on the page."""

    method: str  # "id", "name", "label", "placeholder", "css", "xpath", "role"
    value: str


@dataclass
class FieldLocator:
    """Ordered list of strategies to find and fill a field."""

    field_name: str
    required: bool
    strategies: list[LocatorStrategy]


def _build_locator(page: Page, strategy: LocatorStrategy) -> Locator:
    """Convert a LocatorStrategy to a Playwright Locator."""
    match strategy.method:
        case "id":
            return page.locator(f"#{strategy.value}")
        case "name":
            return page.locator(f"[name='{strategy.value}']")
        case "css":
            return page.locator(strategy.value)
        case "xpath":
            return page.locator(f"xpath={strategy.value}")
        case "label":
            return page.get_by_label(strategy.value)
        case "placeholder":
            return page.get_by_placeholder(strategy.value)
        case "role":
            return page.get_by_role("textbox", name=strategy.value)
        case _:
            return page.locator(strategy.value)


async def fill_text_field(
    page: Page,
    value: str,
    locator_info: FieldLocator,
    retry_max: int = 3,
    retry_delay: float = 1.0,
) -> FillResult:
    """Fill a text field using ordered locator strategies with retry.

    Tries each strategy in order. For each, attempts to fill and validate.
    Retries the full chain up to retry_max times on transient failures.
    """
    for attempt in range(1, retry_max + 1):
        for strat in locator_info.strategies:
            loc = _build_locator(page, strat)
            try:
                # Check if element exists and is visible
                if await loc.count() == 0:
                    continue
                if not await loc.first.is_visible():
                    continue

                # Scroll into view, clear, fill
                await loc.first.scroll_into_view_if_needed()
                await loc.first.fill(value)

                # Validate
                actual = await loc.first.input_value()
                label = f"{strat.method}={strat.value}"

                if actual == value:
                    return FillResult(
                        field_name=locator_info.field_name,
                        status="success",
                        value_intended=value,
                        value_actual=actual,
                        locator_used=label,
                        attempts=attempt,
                    )

                # Value mismatch — try click + type as fallback
                await loc.first.click()
                await loc.first.fill("")
                await loc.first.type(value, delay=30)
                actual = await loc.first.input_value()

                if actual == value:
                    return FillResult(
                        field_name=locator_info.field_name,
                        status="success",
                        value_intended=value,
                        value_actual=actual,
                        locator_used=f"{label} (typed)",
                        attempts=attempt,
                    )

                return FillResult(
                    field_name=locator_info.field_name,
                    status="manual_attention",
                    value_intended=value,
                    value_actual=actual,
                    locator_used=label,
                    error=f"Validation mismatch: expected {value!r}, got {actual!r}",
                    attempts=attempt,
                )

            except PwTimeout:
                logger.debug("Timeout on %s=%s, trying next", strat.method, strat.value)
                continue
            except Exception as exc:
                logger.debug("Error on %s=%s: %s", strat.method, strat.value, exc)
                continue

        if attempt < retry_max:
            await asyncio.sleep(retry_delay)

    # All strategies exhausted
    status = "failed" if locator_info.required else "skipped"
    tried = ", ".join(f"{s.method}={s.value}" for s in locator_info.strategies)
    return FillResult(
        field_name=locator_info.field_name,
        status=status,
        value_intended=value,
        error=f"All locators exhausted: {tried}",
        attempts=retry_max,
    )


async def upload_file(
    page: Page,
    file_path: str,
    retry_max: int = 3,
    retry_delay: float = 2.0,
) -> FillResult:
    """Upload a file via input[type='file'] element.

    Playwright handles file uploads by setting input files directly,
    no need for send_keys workarounds.
    """
    abs_path = os.path.abspath(file_path)

    if not os.path.exists(abs_path):
        return FillResult(
            field_name="resume",
            status="failed",
            value_intended=abs_path,
            error=f"File not found: {abs_path}",
        )

    for attempt in range(1, retry_max + 1):
        try:
            file_input = page.locator("input[type='file']")
            if await file_input.count() == 0:
                if attempt < retry_max:
                    await asyncio.sleep(retry_delay)
                    continue
                return FillResult(
                    field_name="resume",
                    status="manual_attention",
                    value_intended=abs_path,
                    error="No file input found on page",
                    attempts=attempt,
                )

            await file_input.first.set_input_files(abs_path)

            # Brief wait for upload confirmation
            await asyncio.sleep(1.5)

            # Check for confirmation indicators
            confirmation = await _check_upload_confirmation(page)
            if confirmation:
                return FillResult(
                    field_name="resume",
                    status="success",
                    value_intended=abs_path,
                    value_actual=confirmation,
                    locator_used="input[type='file']",
                    attempts=attempt,
                )

            return FillResult(
                field_name="resume",
                status="manual_attention",
                value_intended=abs_path,
                value_actual="File sent, no confirmation detected",
                locator_used="input[type='file']",
                attempts=attempt,
            )

        except Exception as exc:
            if attempt < retry_max:
                await asyncio.sleep(retry_delay)
                continue
            return FillResult(
                field_name="resume",
                status="failed",
                value_intended=abs_path,
                error=str(exc),
                attempts=attempt,
            )

    return FillResult(
        field_name="resume",
        status="failed",
        value_intended=abs_path,
        error="Upload failed after all retries",
        attempts=retry_max,
    )


async def _check_upload_confirmation(page: Page) -> str | None:
    """Look for common upload confirmation indicators."""
    selectors = [
        "[class*='filename']",
        "[class*='file-name']",
        "[class*='upload-success']",
        "[class*='attachment']",
        "span.file-uploaded",
        "[class*='file-upload'] [class*='name']",
    ]
    for sel in selectors:
        try:
            loc = page.locator(sel)
            if await loc.count() > 0:
                text = await loc.first.inner_text()
                if text.strip():
                    return text.strip()
        except Exception:
            continue
    return None


async def select_dropdown(
    page: Page,
    locator: Locator,
    value: str,
) -> FillResult:
    """Select a value from a dropdown (native select or React Select).

    Detects type and delegates accordingly.
    """
    try:
        tag = await locator.evaluate("el => el.tagName.toLowerCase()")

        if tag == "select":
            return await _select_native(page, locator, value)

        # Check for React Select
        classes = await locator.evaluate("el => el.className || ''")
        if "select__control" in classes.lower() or "remix-css" in classes.lower():
            return await _select_react(page, locator, value)

        # Try as a generic clickable dropdown
        return await _select_generic(page, locator, value)

    except Exception as exc:
        return FillResult(
            field_name="dropdown",
            status="failed",
            value_intended=value,
            error=str(exc),
        )


async def _select_native(page: Page, locator: Locator, value: str) -> FillResult:
    """Handle native <select> element."""
    try:
        options = await locator.evaluate(
            "el => Array.from(el.options).map(o => o.text)"
        )
        # Find best match
        matched = _match_option(options, value)
        if not matched:
            return FillResult(
                field_name="dropdown",
                status="failed",
                value_intended=value,
                error=f"No match in options: {options[:10]}",
            )
        await locator.select_option(label=matched)
        return FillResult(
            field_name="dropdown",
            status="success",
            value_intended=value,
            value_actual=matched,
            locator_used="native_select",
        )
    except Exception as exc:
        return FillResult(
            field_name="dropdown",
            status="failed",
            value_intended=value,
            error=str(exc),
        )


async def _select_react(page: Page, control: Locator, value: str) -> FillResult:
    """Handle React Select combobox."""
    try:
        await control.click()
        input_el = control.locator("input").first
        await input_el.fill(value)
        await asyncio.sleep(0.5)

        # Wait for options
        options = page.locator("[class*='select__option']")
        count = await options.count()
        if count == 0:
            await input_el.press("Escape")
            return FillResult(
                field_name="dropdown",
                status="failed",
                value_intended=value,
                error="No React Select options appeared",
            )

        await input_el.press("Enter")
        return FillResult(
            field_name="dropdown",
            status="success",
            value_intended=value,
            locator_used="react_select",
        )
    except Exception as exc:
        return FillResult(
            field_name="dropdown",
            status="failed",
            value_intended=value,
            error=str(exc),
        )


async def _select_generic(page: Page, trigger: Locator, value: str) -> FillResult:
    """Handle generic JS dropdown — click trigger, find option, click it."""
    try:
        await trigger.click()
        await asyncio.sleep(0.5)

        option = page.locator(f"[role='option']:has-text('{value}')").first
        if await option.count() > 0:
            await option.click()
            return FillResult(
                field_name="dropdown",
                status="success",
                value_intended=value,
                locator_used="generic_js",
            )

        return FillResult(
            field_name="dropdown",
            status="failed",
            value_intended=value,
            error="No matching option found in generic dropdown",
        )
    except Exception as exc:
        return FillResult(
            field_name="dropdown",
            status="failed",
            value_intended=value,
            error=str(exc),
        )


def _match_option(options: list[str], value: str) -> str | None:
    """Find best matching option: exact > substring > None."""
    lower = value.lower()
    for opt in options:
        if opt.lower() == lower:
            return opt
    for opt in options:
        if lower in opt.lower():
            return opt
    return None
