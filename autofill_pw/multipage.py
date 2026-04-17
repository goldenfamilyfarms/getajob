"""Multi-page form handler for Playwright MCP browser automation.

Detects navigation buttons (Next / Continue / Review / Submit) in
accessibility snapshots, orchestrates page-by-page form filling with
loop detection, and stops on submit buttons with a ``manual_attention``
status so the user can review before final submission.

Public API
----------
- :func:`detect_navigation_button` — find a nav button in a snapshot
- :func:`is_same_page` — compare two snapshots for loop detection
- :func:`handle_multipage` — orchestrate multi-page filling
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Protocol

from autofill_pw.models import FillResult

logger = logging.getLogger(__name__)


# ── Browser protocol (same as filler.py) ───────────────────────────────────

class BrowserOps(Protocol):
    """Minimal browser interface used by the multi-page handler."""

    def click(self, ref: str) -> None: ...
    def snapshot(self) -> dict: ...


# ── Navigation button keywords ─────────────────────────────────────────────

# Maps lowercased button label substrings → button_type.
# Order matters: more specific labels are checked first.
_SUBMIT_KEYWORDS: list[str] = [
    "submit application",
    "submit",
]

_REVIEW_KEYWORDS: list[str] = [
    "review",
]

_NEXT_KEYWORDS: list[str] = [
    "continue",
    "next",
]


# ── detect_navigation_button ───────────────────────────────────────────────

def detect_navigation_button(
    snapshot: dict,
) -> tuple[str | None, str | None]:
    """Find a Next / Continue / Review / Submit button in *snapshot*.

    Walks the accessibility tree looking for elements with role ``"button"``
    (or ``"link"``) whose name contains one of the navigation keywords.

    Returns ``(ref, button_type)`` where *button_type* is one of
    ``"next"``, ``"review"``, or ``"submit"``.

    Returns ``(None, None)`` if no navigation button is found.

    Priority order: submit > review > next.  This ensures that when a page
    has both a "Next" and a "Submit" button the submit is reported.
    """
    candidates: list[tuple[str, str, str]] = []  # (ref, button_type, name)

    def _walk(node: dict) -> None:
        role = node.get("role", "").lower()
        name = node.get("name", "")
        ref = node.get("ref", "")

        if role in ("button", "link") and name and ref:
            name_lower = name.lower()

            for kw in _SUBMIT_KEYWORDS:
                if kw in name_lower:
                    candidates.append((ref, "submit", name))
                    return  # no need to check further for this node

            for kw in _REVIEW_KEYWORDS:
                if kw in name_lower:
                    candidates.append((ref, "review", name))
                    return

            for kw in _NEXT_KEYWORDS:
                if kw in name_lower:
                    candidates.append((ref, "next", name))
                    return

        for child in node.get("children", []):
            if isinstance(child, dict):
                _walk(child)

    _walk(snapshot)

    if not candidates:
        return (None, None)

    # Priority: submit > review > next
    priority = {"submit": 0, "review": 1, "next": 2}
    candidates.sort(key=lambda c: priority.get(c[1], 99))
    best = candidates[0]
    logger.debug(
        "Detected navigation button %r (type=%s, ref=%s)",
        best[2],
        best[1],
        best[0],
    )
    return (best[0], best[1])


# ── is_same_page ───────────────────────────────────────────────────────────

def is_same_page(prev_snapshot: dict, curr_snapshot: dict) -> bool:
    """Compare two accessibility snapshots to detect navigation loops.

    Returns ``True`` when the two snapshots are structurally identical,
    indicating the page did not actually change after a navigation click.
    """
    return prev_snapshot == curr_snapshot


# ── handle_multipage ───────────────────────────────────────────────────────

def handle_multipage(
    fill_page_fn: Callable[[dict], list[FillResult]],
    *,
    browser: BrowserOps,
    max_pages: int = 10,
) -> list[FillResult]:
    """Orchestrate multi-page form filling with loop detection.

    Algorithm
    ---------
    1. Take a snapshot of the current page.
    2. Call *fill_page_fn(snapshot)* to fill all visible fields.
    3. Detect the navigation button in the (post-fill) snapshot.
    4. If the button is ``"submit"`` → stop, return results with a
       ``manual_attention`` marker so the user can review.
    5. If the button is ``"next"`` or ``"review"`` → click it, take a
       new snapshot, check for loops, and repeat from step 2.
    6. If no navigation button is found → stop (single-page form).
    7. If *max_pages* is reached → stop with a warning.

    Parameters
    ----------
    fill_page_fn:
        Callable that receives an accessibility snapshot dict and returns
        a list of :class:`FillResult` for the fields filled on that page.
    browser:
        Browser operations adapter (must support ``click`` and ``snapshot``).
    max_pages:
        Safety limit on the number of pages to process (default 10).

    Returns
    -------
    list[FillResult]
        Aggregated results from all pages.
    """
    all_results: list[FillResult] = []
    prev_snapshot: dict | None = None

    for page_num in range(1, max_pages + 1):
        # 1. Snapshot current page
        snapshot = browser.snapshot()

        # 2. Loop detection — compare with previous snapshot
        if prev_snapshot is not None and is_same_page(prev_snapshot, snapshot):
            logger.warning(
                "Page %d is identical to previous page — loop detected", page_num
            )
            all_results.append(
                FillResult(
                    field_name="__navigation__",
                    status="failed",
                    value_intended="",
                    error="form navigation loop detected",
                )
            )
            break

        # 3. Fill the current page
        logger.info("Filling page %d", page_num)
        page_results = fill_page_fn(snapshot)
        all_results.extend(page_results)

        # 4. Re-snapshot after filling (fields may have changed the tree)
        post_fill_snapshot = browser.snapshot()

        # 5. Detect navigation button
        ref, button_type = detect_navigation_button(post_fill_snapshot)

        if button_type == "submit":
            logger.info(
                "Submit button found on page %d — stopping for manual review",
                page_num,
            )
            all_results.append(
                FillResult(
                    field_name="__submit__",
                    status="manual_attention",
                    value_intended="",
                    error="submit button found — awaiting manual review",
                )
            )
            break

        if ref is not None and button_type in ("next", "review"):
            logger.info(
                "Clicking %r button (ref=%s) on page %d",
                button_type,
                ref,
                page_num,
            )
            try:
                browser.click(ref)
            except Exception as exc:
                logger.error(
                    "Failed to click navigation button on page %d: %s",
                    page_num,
                    exc,
                )
                all_results.append(
                    FillResult(
                        field_name="__navigation__",
                        status="failed",
                        value_intended="",
                        error=f"navigation click failed: {exc}",
                    )
                )
                break
            prev_snapshot = post_fill_snapshot
            continue

        # No navigation button found — single page or final page
        logger.info("No navigation button found on page %d — done", page_num)
        break
    else:
        # max_pages reached
        logger.warning("Reached max pages limit (%d)", max_pages)
        all_results.append(
            FillResult(
                field_name="__navigation__",
                status="failed",
                value_intended="",
                error=f"max pages limit ({max_pages}) reached",
            )
        )

    return all_results
