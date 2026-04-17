"""Page navigator for Playwright MCP browser automation.

Provides functions to navigate to a job URL and find/click the Apply
button on the resulting page.  Each function accepts a *browser* protocol
object whose methods mirror the MCP tools (``navigate``, ``click``,
``snapshot``).  This indirection allows unit tests to supply lightweight
fakes without touching a real browser.

Public API
----------
- :func:`navigate_to_job` — navigate to a job URL and return the snapshot
- :func:`find_and_click_apply_button` — locate and click the Apply button
"""

from __future__ import annotations

import logging
from typing import Protocol

from autofill_pw.models import FillResult

logger = logging.getLogger(__name__)


# ── Browser protocol ───────────────────────────────────────────────────────

class NavigatorBrowserOps(Protocol):
    """Minimal interface for the browser operations used by the navigator.

    In production the orchestrator supplies an adapter that calls the
    Playwright MCP tools.  In tests a simple fake is injected instead.
    """

    def navigate(self, url: str) -> None: ...
    def click(self, ref: str) -> None: ...
    def snapshot(self) -> dict: ...


# ── Apply-button keywords ─────────────────────────────────────────────────

# Checked in priority order: "Easy Apply" is preferred over plain "Apply".
_APPLY_KEYWORDS: list[str] = [
    "easy apply",
    "apply",
]


# ── navigate_to_job ───────────────────────────────────────────────────────

def navigate_to_job(
    job_url: str,
    *,
    browser: NavigatorBrowserOps,
) -> dict | FillResult:
    """Navigate to *job_url* and return the accessibility snapshot.

    Calls ``browser.navigate`` followed by ``browser.snapshot``.

    Parameters
    ----------
    job_url : str
        The full LinkedIn job URL to navigate to.
    browser : NavigatorBrowserOps
        Browser operations adapter.

    Returns
    -------
    dict
        The accessibility snapshot of the loaded page.
    FillResult
        A ``FillResult`` with status ``"failed"`` if a timeout occurs
        (page load > 30 s).
    """
    try:
        browser.navigate(job_url)
        snapshot = browser.snapshot()
        logger.info("Navigated to %s", job_url)
        return snapshot
    except TimeoutError as exc:
        logger.error("Page load timeout for %s: %s", job_url, exc)
        return FillResult(
            field_name="__navigation__",
            status="failed",
            value_intended=job_url,
            error="page load timeout",
        )
    except Exception as exc:
        logger.error("Navigation failed for %s: %s", job_url, exc)
        return FillResult(
            field_name="__navigation__",
            status="failed",
            value_intended=job_url,
            error=str(exc),
        )


# ── find_and_click_apply_button ───────────────────────────────────────────

def _find_apply_button(snapshot: dict) -> tuple[str | None, str | None]:
    """Walk the accessibility tree and find an Apply button.

    Returns ``(ref, matched_keyword)`` for the best match, or
    ``(None, None)`` if no apply button is found.

    Priority: "Easy Apply" is preferred over plain "Apply".
    """
    candidates: list[tuple[str, str, int]] = []  # (ref, name, priority)

    def _walk(node: dict) -> None:
        role = node.get("role", "").lower()
        name = node.get("name", "")
        ref = node.get("ref", "")

        if role in ("button", "link") and name and ref:
            name_lower = name.lower()
            for priority, keyword in enumerate(_APPLY_KEYWORDS):
                if keyword in name_lower:
                    candidates.append((ref, name, priority))
                    break  # only record the highest-priority match per node

        for child in node.get("children", []):
            if isinstance(child, dict):
                _walk(child)

    _walk(snapshot)

    if not candidates:
        return (None, None)

    # Sort by priority (lower index = higher priority)
    candidates.sort(key=lambda c: c[2])
    best = candidates[0]
    logger.debug("Found apply button %r (ref=%s)", best[1], best[0])
    return (best[0], best[1])


def find_and_click_apply_button(
    snapshot: dict,
    *,
    browser: NavigatorBrowserOps,
) -> dict | None:
    """Find an "Easy Apply" or "Apply" button in *snapshot* and click it.

    After clicking, takes a new snapshot and returns it.

    Parameters
    ----------
    snapshot : dict
        The accessibility snapshot of the current page.
    browser : NavigatorBrowserOps
        Browser operations adapter.

    Returns
    -------
    dict
        The new accessibility snapshot after clicking the apply button.
    None
        If no apply button is found on the page.
    """
    ref, button_name = _find_apply_button(snapshot)

    if ref is None:
        logger.warning("No apply button found in snapshot")
        return None

    logger.info("Clicking apply button %r (ref=%s)", button_name, ref)
    browser.click(ref)
    new_snapshot = browser.snapshot()
    return new_snapshot
