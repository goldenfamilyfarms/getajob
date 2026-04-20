"""Field filler for Playwright MCP browser automation.

Provides functions to fill text fields, dropdowns, and file uploads via
Playwright MCP tool calls.  Each function accepts a *browser* protocol
object whose methods mirror the MCP tools (``click``, ``type``,
``select_option``, ``snapshot``).  This indirection allows unit tests to
supply lightweight fakes without touching a real browser.

Public API
----------
- :func:`find_best_option` — case-insensitive dropdown option matching
- :func:`fill_text_field` — clear-and-type into a text input
- :func:`fill_dropdown` — select an option from a dropdown
- :func:`fill_file_upload` — upload a file via a file input
- :func:`fill_field` — route to the correct filler based on field role
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from typing import Protocol

from autofill_pw.models import FieldDescriptor, FillResult
from autofill_pw.retry import with_retry

logger = logging.getLogger(__name__)


# ── Browser protocol ───────────────────────────────────────────────────────

class BrowserOps(Protocol):
    """Minimal interface for the browser operations used by the filler.

    In production the orchestrator supplies an adapter that calls the
    Playwright MCP tools.  In tests a simple fake is injected instead.
    """

    def click(self, ref: str) -> None: ...
    def type(self, ref: str, text: str) -> None: ...
    def select_option(self, ref: str, value: str) -> None: ...
    def snapshot(self) -> dict: ...
    def triple_click(self, ref: str) -> None: ...


# ── Dropdown option matching ───────────────────────────────────────────────

def find_best_option(target: str, options: list[str]) -> str | None:
    """Find the best matching option from *options* for *target*.

    Matching priority:
    1. Exact case-insensitive match — return the original option string.
    2. First case-insensitive substring match (target contained in option)
       — return the original option string.
    3. ``None`` if no match found.
    """
    if not target or not options:
        return None

    target_lower = target.lower()

    # Pass 1: exact case-insensitive match
    for opt in options:
        if opt.lower() == target_lower:
            return opt

    # Pass 2: first substring match (target is a substring of option)
    for opt in options:
        if target_lower in opt.lower():
            return opt

    return None


# ── Text field filler ──────────────────────────────────────────────────────

def fill_text_field(
    ref: str,
    value: str,
    *,
    browser: BrowserOps,
    field_name: str = "",
) -> FillResult:
    """Click to focus, clear via triple-click select-all, then type *value*.

    Parameters
    ----------
    ref : str
        Playwright ref identifier for the text field.
    value : str
        The text to enter.
    browser : BrowserOps
        Browser operations adapter.
    field_name : str
        Human-readable field name for the result record.

    Returns
    -------
    FillResult
        Status ``"success"`` on success, ``"failed"`` on error.
    """
    try:
        # Focus the field
        browser.click(ref)
        # Clear existing content via triple-click (select all) then type
        browser.triple_click(ref)
        browser.type(ref, value)
        logger.info("Filled text field %r (ref=%s) with value", field_name, ref)
        return FillResult(
            field_name=field_name,
            status="success",
            value_intended=value,
            value_actual=value,
            ref_used=ref,
        )
    except Exception as exc:
        logger.error(
            "Failed to fill text field %r (ref=%s): %s", field_name, ref, exc
        )
        return FillResult(
            field_name=field_name,
            status="failed",
            value_intended=value,
            ref_used=ref,
            error=str(exc),
        )


# ── Dropdown filler ────────────────────────────────────────────────────────

def _extract_options_from_snapshot(snapshot: dict) -> list[str]:
    """Walk the accessibility snapshot and collect option names."""
    options: list[str] = []

    def _walk(node: dict) -> None:
        role = node.get("role", "")
        name = node.get("name", "")
        if role in ("option", "menuitem", "menuitemradio", "listitem"):
            if name:
                options.append(name)
        for child in node.get("children", []):
            if isinstance(child, dict):
                _walk(child)

    _walk(snapshot)
    return options


def fill_dropdown(
    ref: str,
    value: str,
    snapshot: dict,
    *,
    browser: BrowserOps,
    field_name: str = "",
) -> FillResult:
    """Select *value* from a dropdown identified by *ref*.

    Strategy:
    1. Try ``browser.select_option`` directly.
    2. On failure, fall back to click → snapshot → find matching option → click.
    3. If no matching option is found, record ``"manual_attention"``.

    Parameters
    ----------
    ref : str
        Playwright ref for the dropdown element.
    value : str
        The desired option value.
    snapshot : dict
        Current accessibility snapshot (used for fallback option search).
    browser : BrowserOps
        Browser operations adapter.
    field_name : str
        Human-readable field name for the result record.
    """
    # Strategy 1: direct select_option
    try:
        browser.select_option(ref, value)
        logger.info(
            "Selected option %r for dropdown %r (ref=%s) via select_option",
            value,
            field_name,
            ref,
        )
        return FillResult(
            field_name=field_name,
            status="success",
            value_intended=value,
            value_actual=value,
            ref_used=ref,
        )
    except Exception:
        logger.debug(
            "select_option failed for %r (ref=%s), falling back to click",
            field_name,
            ref,
        )

    # Strategy 2: click to open → snapshot → find option → click option
    try:
        browser.click(ref)
        opened_snapshot = browser.snapshot()
        available_options = _extract_options_from_snapshot(opened_snapshot)
        match = find_best_option(value, available_options)

        if match is None:
            logger.warning(
                "No matching option for %r in dropdown %r (ref=%s). "
                "Available: %s",
                value,
                field_name,
                ref,
                available_options,
            )
            return FillResult(
                field_name=field_name,
                status="manual_attention",
                value_intended=value,
                ref_used=ref,
                error=f"No matching option found. Available: {available_options}",
            )

        # Find the ref for the matched option in the opened snapshot
        option_ref = _find_option_ref(opened_snapshot, match)
        if option_ref:
            browser.click(option_ref)
        else:
            # If we can't find a ref, try typing the match value
            browser.type(ref, match)

        logger.info(
            "Selected option %r (matched %r) for dropdown %r (ref=%s) via click",
            match,
            value,
            field_name,
            ref,
        )
        return FillResult(
            field_name=field_name,
            status="success",
            value_intended=value,
            value_actual=match,
            ref_used=ref,
        )
    except Exception as exc:
        logger.error(
            "Failed to fill dropdown %r (ref=%s): %s", field_name, ref, exc
        )
        return FillResult(
            field_name=field_name,
            status="failed",
            value_intended=value,
            ref_used=ref,
            error=str(exc),
        )


def _find_option_ref(snapshot: dict, option_name: str) -> str | None:
    """Find the ref for an option node matching *option_name* in the snapshot."""

    def _walk(node: dict) -> str | None:
        role = node.get("role", "")
        name = node.get("name", "")
        ref = node.get("ref", "")
        if role in ("option", "menuitem", "menuitemradio", "listitem"):
            if name == option_name and ref:
                return ref
        for child in node.get("children", []):
            if isinstance(child, dict):
                found = _walk(child)
                if found:
                    return found
        return None

    return _walk(snapshot)


# ── Workday dropdown filler ────────────────────────────────────────────────

def _find_workday_overlay_ref(snapshot: dict, option_name: str) -> str | None:
    """Find a Workday ``[data-automation-id="click_filter"]`` overlay ref.

    Workday dropdowns use overlay ``div`` elements with
    ``data-automation-id="click_filter"`` on top of the actual option
    elements.  This helper walks the snapshot looking for an option
    matching *option_name* and returns the ref of the overlay element
    if present, otherwise the option ref itself.
    """

    def _walk(node: dict) -> str | None:
        role = node.get("role", "")
        name = node.get("name", "")
        ref = node.get("ref", "")
        attrs = node.get("attributes", {})

        # Check for Workday overlay on option-like elements.
        if role in ("option", "menuitem", "listitem"):
            if name == option_name and ref:
                # Look for a click_filter overlay child.
                for child in node.get("children", []):
                    if isinstance(child, dict):
                        child_attrs = child.get("attributes", {})
                        if child_attrs.get("data-automation-id") == "click_filter":
                            child_ref = child.get("ref", "")
                            if child_ref:
                                return child_ref
                return ref

        for child in node.get("children", []):
            if isinstance(child, dict):
                found = _walk(child)
                if found:
                    return found
        return None

    return _walk(snapshot)


def fill_workday_dropdown(
    ref: str,
    value: str,
    *,
    browser: BrowserOps,
    field_name: str = "",
) -> FillResult:
    """Handle Workday-specific button+overlay dropdown pattern.

    Workday dropdowns use ``button[aria-haspopup="listbox"]`` instead of
    native ``<select>`` elements.  The options may have
    ``[data-automation-id="click_filter"]`` overlay divs that intercept
    clicks.

    Strategy:
    1. Click the button dropdown to open the listbox.
    2. Take a snapshot of the opened listbox.
    3. Look for ``[role="option"]`` elements matching *value*.
    4. If options have ``click_filter`` overlays, click those instead.

    Parameters
    ----------
    ref : str
        Playwright ref for the Workday button dropdown.
    value : str
        The desired option value.
    browser : BrowserOps
        Browser operations adapter.
    field_name : str
        Human-readable field name for the result record.

    Returns
    -------
    FillResult
        Status ``"success"`` on success, ``"manual_attention"`` if no
        matching option is found, ``"failed"`` on error.
    """
    try:
        # Step 1: Click the button to open the dropdown.
        browser.click(ref)
        opened_snapshot = browser.snapshot()

        # Step 2: Find matching options.
        available_options = _extract_options_from_snapshot(opened_snapshot)
        match = find_best_option(value, available_options)

        if match is None:
            logger.warning(
                "No matching Workday option for %r in dropdown %r (ref=%s). "
                "Available: %s",
                value,
                field_name,
                ref,
                available_options,
            )
            return FillResult(
                field_name=field_name,
                status="manual_attention",
                value_intended=value,
                ref_used=ref,
                error=f"No matching option found. Available: {available_options}",
            )

        # Step 3: Try to find a click_filter overlay ref first.
        overlay_ref = _find_workday_overlay_ref(opened_snapshot, match)
        if overlay_ref:
            browser.click(overlay_ref)
        else:
            # Fall back to clicking the option directly.
            option_ref = _find_option_ref(opened_snapshot, match)
            if option_ref:
                browser.click(option_ref)
            else:
                browser.type(ref, match)

        logger.info(
            "Selected Workday option %r (matched %r) for %r (ref=%s)",
            match,
            value,
            field_name,
            ref,
        )
        return FillResult(
            field_name=field_name,
            status="success",
            value_intended=value,
            value_actual=match,
            ref_used=ref,
        )
    except Exception as exc:
        logger.error(
            "Failed to fill Workday dropdown %r (ref=%s): %s",
            field_name,
            ref,
            exc,
        )
        return FillResult(
            field_name=field_name,
            status="failed",
            value_intended=value,
            ref_used=ref,
            error=str(exc),
        )


# ── File upload filler ─────────────────────────────────────────────────────

def fill_file_upload(
    ref: str,
    file_path: str,
    *,
    browser: BrowserOps,
    field_name: str = "",
) -> FillResult:
    """Upload a file via the file input identified by *ref*.

    Parameters
    ----------
    ref : str
        Playwright ref for the file input element.
    file_path : str
        Absolute or relative path to the file to upload.
    browser : BrowserOps
        Browser operations adapter.
    field_name : str
        Human-readable field name for the result record.
    """
    # Check file exists
    if not os.path.isfile(file_path):
        logger.error("File not found for upload: %s", file_path)
        return FillResult(
            field_name=field_name,
            status="failed",
            value_intended=file_path,
            ref_used=ref,
            error=f"resume file not found at {file_path}",
        )

    try:
        browser.click(ref)
        # In Playwright MCP, after clicking a file input the file path
        # is provided via the type mechanism or a dedicated upload call.
        browser.type(ref, file_path)

        # Verify upload via snapshot
        snap = browser.snapshot()
        snap_text = str(snap).lower()
        file_basename = os.path.basename(file_path).lower()

        if file_basename in snap_text:
            logger.info(
                "Uploaded file %r to %r (ref=%s)", file_path, field_name, ref
            )
            return FillResult(
                field_name=field_name,
                status="success",
                value_intended=file_path,
                value_actual=file_path,
                ref_used=ref,
            )
        else:
            logger.warning(
                "Upload verification failed for %r (ref=%s) — "
                "file name not found in snapshot",
                field_name,
                ref,
            )
            return FillResult(
                field_name=field_name,
                status="manual_attention",
                value_intended=file_path,
                ref_used=ref,
                error="file upload requires manual intervention",
            )
    except Exception as exc:
        logger.error(
            "Failed to upload file to %r (ref=%s): %s", field_name, ref, exc
        )
        return FillResult(
            field_name=field_name,
            status="failed",
            value_intended=file_path,
            ref_used=ref,
            error=str(exc),
        )


# ── Unified field filler with retry ───────────────────────────────────────

# Roles that are treated as dropdowns
_DROPDOWN_ROLES: set[str] = {"combobox", "listbox", "select"}

# Roles that are treated as file inputs
_FILE_ROLES: set[str] = {"file", "fileinput", "file input"}


def fill_field(
    field: FieldDescriptor,
    value: str,
    *,
    browser: BrowserOps,
    snapshot: dict | None = None,
    retry_max: int = 3,
    retry_backoff: float = 2.0,
) -> FillResult:
    """Route to the appropriate fill method based on *field.role*, with retry.

    Parameters
    ----------
    field : FieldDescriptor
        The field to fill.
    value : str
        The value to enter.
    browser : BrowserOps
        Browser operations adapter.
    snapshot : dict | None
        Current accessibility snapshot (needed for dropdown fallback).
    retry_max : int
        Maximum number of attempts.
    retry_backoff : float
        Base backoff delay in seconds.

    Returns
    -------
    FillResult
        The outcome of the fill attempt.
    """
    role_lower = field.role.lower()

    def _do_fill() -> FillResult:
        if role_lower in _DROPDOWN_ROLES:
            return fill_dropdown(
                field.ref,
                value,
                snapshot or {},
                browser=browser,
                field_name=field.name,
            )
        elif role_lower in _FILE_ROLES or field.field_type == "file_input":
            return fill_file_upload(
                field.ref,
                value,
                browser=browser,
                field_name=field.name,
            )
        else:
            # Default: text field (textbox, textarea, checkbox, radio, etc.)
            return fill_text_field(
                field.ref,
                value,
                browser=browser,
                field_name=field.name,
            )

    def _fill_with_raise() -> FillResult:
        """Wrapper that raises on failure so retry can catch it."""
        result = _do_fill()
        if result.status == "failed" and result.error:
            # Only raise for transient-looking errors so retry kicks in
            raise TimeoutError(result.error)
        return result

    try:
        result = with_retry(
            _fill_with_raise,
            max_attempts=retry_max,
            backoff=retry_backoff,
        )
        result.attempts = 1  # will be updated below
        return result
    except (TimeoutError, Exception) as exc:
        # All retries exhausted — return the failure result
        logger.error(
            "All %d attempts exhausted for field %r (ref=%s): %s",
            retry_max,
            field.name,
            field.ref,
            exc,
        )
        return FillResult(
            field_name=field.name,
            status="failed",
            value_intended=value,
            ref_used=field.ref,
            error=str(exc),
            attempts=retry_max,
        )
