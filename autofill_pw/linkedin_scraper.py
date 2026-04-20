"""LinkedIn job search scraper for Playwright MCP accessibility snapshots.

Navigates LinkedIn job search result pages, extracts job card metadata from
accessibility snapshots, and resolves external application URLs.  All page
analysis works through Playwright MCP ``browser_snapshot`` accessibility
trees — no CSS selectors.

Public API (this file, task 3.1)
--------------------------------
- :class:`ScraperBrowserOps` — protocol for browser operations
- :func:`scrape_search_page` — extract job cards from a single page snapshot
"""

from __future__ import annotations

import logging
import re
import sys
from typing import Protocol

from autofill_pw.human_timing import (
    between_actions_delay,
    between_jobs_delay,
    between_pages_delay,
    page_read_delay,
    scroll_delay,
)
from autofill_pw.job_queue import ScrapedJobCard

logger = logging.getLogger(__name__)

LINKEDIN_JOB_URL_TEMPLATE = "https://www.linkedin.com/jobs/view/{job_id}/"

# Regex to extract the numeric job ID from a LinkedIn job URL.
# Matches patterns like /jobs/view/1234567890/ in link names or URLs.
_JOB_ID_PATTERN = re.compile(r"/jobs/view/(\d+)")


# ── Browser protocol ───────────────────────────────────────────────────────


class ScraperBrowserOps(Protocol):
    """Browser operations needed by the LinkedIn scraper.

    In production the orchestrator supplies an adapter that calls the
    Playwright MCP tools.  In tests a simple fake is injected instead.
    """

    def navigate(self, url: str) -> None: ...
    def click(self, ref: str) -> None: ...
    def type(self, ref: str, text: str) -> None: ...
    def snapshot(self) -> dict: ...
    def wait_for(self, *, time: float) -> None: ...
    def get_tabs(self) -> list[dict]: ...
    def select_tab(self, index: int) -> None: ...
    def close_tab(self) -> None: ...


# ── Snapshot helpers ───────────────────────────────────────────────────────


def _extract_job_id(node: dict) -> str | None:
    """Try to extract a LinkedIn job ID from a node or its children.

    Looks for ``/jobs/view/{id}/`` in the node's ``name`` field (link text
    often contains the URL) or in any child text.
    """
    name = node.get("name", "")
    match = _JOB_ID_PATTERN.search(name)
    if match:
        return match.group(1)

    # Check children recursively for a link containing the job URL
    for child in node.get("children", []):
        if isinstance(child, dict):
            result = _extract_job_id(child)
            if result:
                return result

    return None


def _collect_text(node: dict) -> str:
    """Recursively collect all text content from a snapshot subtree."""
    parts: list[str] = []
    name = node.get("name", "")
    if name:
        parts.append(name)
    for child in node.get("children", []):
        if isinstance(child, dict):
            parts.append(_collect_text(child))
        elif isinstance(child, str):
            parts.append(child)
    return " ".join(parts)


def _has_easy_apply_badge(node: dict) -> bool:
    """Return True if the subtree contains an Easy Apply badge."""
    text = _collect_text(node).lower()
    return "easy apply" in text


def _find_link_with_job_url(node: dict) -> dict | None:
    """Find the first link node whose name contains a /jobs/view/ URL."""
    role = node.get("role", "")
    name = node.get("name", "")
    if role == "link" and _JOB_ID_PATTERN.search(name):
        return node
    for child in node.get("children", []):
        if isinstance(child, dict):
            result = _find_link_with_job_url(child)
            if result:
                return result
    return None


def _extract_card_metadata(card_node: dict) -> dict[str, str]:
    """Extract title, company, and location from a job card subtree.

    LinkedIn accessibility snapshots typically structure job cards with:
    - A link containing the job title and URL
    - Text nodes for company name and location

    This function collects text segments from the card and uses heuristics
    to identify each field.
    """
    metadata: dict[str, str] = {
        "title": "",
        "company": "",
        "location": "",
    }

    # Find the primary job link — its text is the job title
    link_node = _find_link_with_job_url(card_node)
    if link_node:
        # The link name often looks like "Job Title\nhttps://..." or just
        # "Job Title https://www.linkedin.com/jobs/view/123/".
        # Strip the URL portion if present.
        raw_name = link_node.get("name", "")
        # Remove any https:// URL from the name
        title = re.sub(r"\s*https?://\S+", "", raw_name).strip()
        # Clean up trailing/leading whitespace and newlines
        title = title.split("\n")[0].strip()
        metadata["title"] = title

    # Collect all direct text segments from the card (excluding the link
    # we already processed).  In LinkedIn snapshots, company and location
    # are typically separate text nodes or list items after the title link.
    text_segments: list[str] = []
    _collect_text_segments(card_node, text_segments, skip_job_link=True)

    # Heuristic: first non-empty segment after title is company,
    # second is location.
    filtered = [s.strip() for s in text_segments if s.strip()]
    if len(filtered) >= 1 and not metadata["company"]:
        metadata["company"] = filtered[0]
    if len(filtered) >= 2 and not metadata["location"]:
        metadata["location"] = filtered[1]

    return metadata


def _collect_text_segments(
    node: dict,
    segments: list[str],
    *,
    skip_job_link: bool = False,
) -> None:
    """Collect leaf-level text segments from a snapshot subtree.

    When *skip_job_link* is True, skips link nodes that contain job URLs
    (already processed for the title).
    """
    role = node.get("role", "")
    name = node.get("name", "")

    if skip_job_link and role == "link" and _JOB_ID_PATTERN.search(name):
        return

    # Leaf node with text — record it
    children = node.get("children", [])
    if name and not children:
        segments.append(name)

    for child in children:
        if isinstance(child, dict):
            _collect_text_segments(child, segments, skip_job_link=skip_job_link)
        elif isinstance(child, str):
            segments.append(child)


def _find_job_card_nodes(snapshot: dict) -> list[dict]:
    """Find all job card nodes in the snapshot.

    LinkedIn search results are typically rendered as a list (role="list")
    containing list items (role="listitem").  Each list item represents a
    job card.  We look for list items that contain a link with a
    ``/jobs/view/`` URL.
    """
    cards: list[dict] = []
    _walk_for_cards(snapshot, cards)
    return cards


def _walk_for_cards(node: dict, cards: list[dict]) -> None:
    """Recursively walk the tree collecting job card nodes."""
    role = node.get("role", "")

    # A listitem containing a job link is a job card
    if role == "listitem":
        job_id = _extract_job_id(node)
        if job_id:
            cards.append(node)
            return  # Don't recurse into this card's children for more cards

    for child in node.get("children", []):
        if isinstance(child, dict):
            _walk_for_cards(child, cards)


# ── Public API ─────────────────────────────────────────────────────────────


def scrape_search_page(snapshot: dict) -> list[ScrapedJobCard]:
    """Extract job cards from a single LinkedIn search results page snapshot.

    Walks the accessibility tree looking for job card nodes (list items
    containing ``/jobs/view/{id}/`` links).  For each card, extracts the
    job ID, title, company, location, and classifies the apply type based
    on the presence of an "Easy Apply" badge.

    Cards missing a job ID are skipped with a warning.

    Parameters
    ----------
    snapshot : dict
        The accessibility tree returned by ``browser_snapshot``.

    Returns
    -------
    list[ScrapedJobCard]
        Extracted job cards with metadata and apply type classification.
    """
    card_nodes = _find_job_card_nodes(snapshot)

    if not card_nodes:
        logger.warning("No job card nodes found in snapshot")
        return []

    results: list[ScrapedJobCard] = []
    for card_node in card_nodes:
        job_id = _extract_job_id(card_node)
        if not job_id:
            logger.warning("Skipping job card with missing ID")
            continue

        metadata = _extract_card_metadata(card_node)
        apply_type = "easy_apply" if _has_easy_apply_badge(card_node) else "external"

        results.append(
            ScrapedJobCard(
                job_id=job_id,
                title=metadata["title"],
                company=metadata["company"],
                location=metadata["location"],
                apply_type=apply_type,
                linkedin_url=LINKEDIN_JOB_URL_TEMPLATE.format(job_id=job_id),
            )
        )

    logger.info("Extracted %d job cards from search page", len(results))
    return results


# ── Login wall detection ───────────────────────────────────────────────────

# Phrases that indicate a LinkedIn login wall / session expiry overlay.
_LOGIN_WALL_SIGNALS = [
    "sign in",
    "join now",
    "session has expired",
    "log in",
    "join linkedin",
]

# Phrases that indicate real job search results are present.
_JOB_RESULTS_SIGNALS = [
    "/jobs/view/",
    "jobs search results",
    "job results",
]


def _snapshot_text_lower(node: dict) -> str:
    """Return all text in a snapshot subtree, lowercased, for keyword search."""
    return _collect_text(node).lower()


def detect_login_wall(snapshot: dict) -> bool:
    """Return ``True`` if the snapshot shows a LinkedIn login wall instead of results.

    Detection logic:
    1. Look for login-wall indicators (sign-in form, "Join now", session expiry).
    2. Check for the *absence* of job search result elements.
    3. Return ``True`` only when login signals are present AND job result
       signals are absent.

    Parameters
    ----------
    snapshot : dict
        The accessibility tree returned by ``browser_snapshot``.

    Returns
    -------
    bool
        ``True`` if a login wall is detected, ``False`` otherwise.
    """
    text = _snapshot_text_lower(snapshot)

    has_login_signal = any(signal in text for signal in _LOGIN_WALL_SIGNALS)
    has_job_results = any(signal in text for signal in _JOB_RESULTS_SIGNALS)

    if has_login_signal and not has_job_results:
        logger.warning("LinkedIn login wall detected")
        return True

    return False


# ── Pagination helper ──────────────────────────────────────────────────────


def _find_node_by(node: dict, *, role: str, name_contains: str) -> dict | None:
    """Recursively find the first node matching *role* whose name contains *name_contains* (case-insensitive)."""
    node_role = node.get("role", "")
    node_name = node.get("name", "")

    if node_role == role and name_contains.lower() in node_name.lower():
        return node

    for child in node.get("children", []):
        if isinstance(child, dict):
            result = _find_node_by(child, role=role, name_contains=name_contains)
            if result:
                return result

    return None


def find_pagination_next(snapshot: dict) -> str | None:
    """Find the "Next" pagination button ref in the snapshot.

    Searches for a ``button`` or ``link`` whose accessible name contains
    "Next" (case-insensitive).  Returns the element's ``ref`` attribute so
    the caller can click it, or ``None`` if no such element exists (last
    page).

    Parameters
    ----------
    snapshot : dict
        The accessibility tree returned by ``browser_snapshot``.

    Returns
    -------
    str | None
        The ``ref`` of the Next button/link, or ``None`` if on the last page.
    """
    for target_role in ("button", "link"):
        node = _find_node_by(snapshot, role=target_role, name_contains="Next")
        if node:
            ref = node.get("ref")
            if ref:
                # Check if the button is disabled
                disabled = node.get("disabled", False)
                if disabled:
                    logger.info("Next button found but disabled — last page")
                    return None
                return ref

    logger.info("No Next pagination element found — assuming last page")
    return None


# ── Scroll helper ──────────────────────────────────────────────────────────

# Maximum number of scroll iterations to prevent infinite loops.
_MAX_SCROLL_ITERATIONS = 20


def scroll_job_panel(*, browser: ScraperBrowserOps) -> dict:
    """Scroll the job listing panel to load all cards, return the final snapshot.

    Strategy:
    1. Take a snapshot and count the current job card nodes.
    2. Send a ``Page_Down`` key press to scroll the listing panel.
    3. Wait briefly (with randomized delay) for new content to load.
    4. Take another snapshot and count again.
    5. Repeat until the count stabilises for **two consecutive** iterations
       (no new cards loaded twice in a row) or the maximum iteration limit
       is reached.

    The two-consecutive-stable requirement avoids premature termination
    when lazy-loaded cards arrive in bursts.

    Parameters
    ----------
    browser : ScraperBrowserOps
        Browser adapter providing snapshot, click, and keyboard operations.

    Returns
    -------
    dict
        The final accessibility snapshot after scrolling is complete.
    """
    snapshot = browser.snapshot()
    previous_count = len(_find_job_card_nodes(snapshot))
    stable_iterations = 0

    for iteration in range(_MAX_SCROLL_ITERATIONS):
        # Use keyboard scrolling — Page Down moves the focused panel
        browser.click("")  # Ensure focus is on the page (empty ref = page body)
        browser.type("", "PageDown")  # Send Page Down key
        browser.wait_for(time=scroll_delay())  # Human-like scroll pause

        snapshot = browser.snapshot()
        current_count = len(_find_job_card_nodes(snapshot))

        if current_count <= previous_count:
            stable_iterations += 1
            logger.debug(
                "Scroll iteration %d: count stable at %d (%d/%d consecutive)",
                iteration + 1,
                current_count,
                stable_iterations,
                2,
            )
            if stable_iterations >= 2:
                # Two consecutive stable counts — scrolling is complete
                logger.info(
                    "Scroll complete: %d job cards loaded after %d iterations",
                    current_count,
                    iteration + 1,
                )
                break
        else:
            stable_iterations = 0
            logger.debug(
                "Scroll iteration %d: count grew %d → %d",
                iteration + 1,
                previous_count,
                current_count,
            )

        previous_count = current_count
    else:
        logger.warning(
            "Reached max scroll iterations (%d) with %d cards",
            _MAX_SCROLL_ITERATIONS,
            previous_count,
        )

    return snapshot


# ── Orchestration ──────────────────────────────────────────────────────────


def scrape_linkedin_search(
    search_url: str,
    *,
    browser: ScraperBrowserOps,
    max_pages: int = 3,
) -> list[ScrapedJobCard]:
    """Full scrape: navigate → scroll → extract → paginate → deduplicate.

    Orchestrates the complete LinkedIn job search scraping flow:

    1. Navigate to *search_url*.
    2. Take a snapshot and check for a login wall (abort if detected).
    3. Scroll the job listing panel to load all cards on the page.
    4. Extract job cards from the snapshot.
    5. Paginate through up to *max_pages* pages, repeating steps 3–4.
    6. Deduplicate collected cards by ``job_id`` (first occurrence wins).

    Includes human-like pacing between pages and rate-limit awareness
    (extra pause every 10 navigations).

    Parameters
    ----------
    search_url : str
        The LinkedIn job search URL to scrape.
    browser : ScraperBrowserOps
        Browser adapter providing navigation, snapshot, and interaction ops.
    max_pages : int
        Maximum number of search result pages to scrape (default 3).

    Returns
    -------
    list[ScrapedJobCard]
        Deduplicated job cards collected across all pages.
    """
    nav_counter = 0

    def _track_navigation() -> None:
        """Increment navigation counter and add extra pause every 10 navigations."""
        nonlocal nav_counter
        nav_counter += 1
        if nav_counter % 10 == 0:
            logger.info(
                "Rate-limit pacing: %d navigations, adding extra delay",
                nav_counter,
            )
            browser.wait_for(time=between_jobs_delay())

    # Step 1: Navigate to the search URL
    logger.info("Navigating to search URL: %s", search_url)
    browser.navigate(search_url)
    _track_navigation()

    # Step 2: Take snapshot and detect login wall
    browser.wait_for(time=page_read_delay())
    snapshot = browser.snapshot()
    if detect_login_wall(snapshot):
        sys.exit(
            "LinkedIn login required — please log in via browser before running"
        )

    # Step 3–4: Scroll and extract cards from the first page
    all_cards: list[ScrapedJobCard] = []

    logger.info("Scraping page 1 of %d", max_pages)
    snapshot = scroll_job_panel(browser=browser)
    page_cards = scrape_search_page(snapshot)
    all_cards.extend(page_cards)
    logger.info("Page 1: extracted %d cards", len(page_cards))

    # Step 5: Paginate through remaining pages
    for page_num in range(2, max_pages + 1):
        next_ref = find_pagination_next(snapshot)
        if next_ref is None:
            logger.info("No more pages — stopping after page %d", page_num - 1)
            break

        logger.info("Navigating to page %d of %d", page_num, max_pages)
        browser.wait_for(time=between_pages_delay())
        browser.click(next_ref)
        _track_navigation()
        browser.wait_for(time=page_read_delay())

        snapshot = scroll_job_panel(browser=browser)
        page_cards = scrape_search_page(snapshot)
        all_cards.extend(page_cards)
        logger.info("Page %d: extracted %d cards", page_num, len(page_cards))

    # Step 6: Deduplicate by job_id (keep first occurrence)
    seen: set[str] = set()
    unique_cards: list[ScrapedJobCard] = []
    for card in all_cards:
        if card.job_id not in seen:
            seen.add(card.job_id)
            unique_cards.append(card)

    duplicates_removed = len(all_cards) - len(unique_cards)
    if duplicates_removed:
        logger.info(
            "Deduplicated: removed %d duplicate(s), %d unique cards remain",
            duplicates_removed,
            len(unique_cards),
        )
    else:
        logger.info("No duplicates found — %d unique cards total", len(unique_cards))

    return unique_cards


# ── External URL resolution ────────────────────────────────────────────────

# Patterns for the external Apply button's accessible name.
# LinkedIn uses aria-labels like "Apply to <title> on company website" or
# "Apply on company website".
_APPLY_BUTTON_PATTERNS = [
    "apply to",
    "apply on company website",
    "apply on",
    "on company websit",  # LinkedIn truncates aria-label
    "on company",         # Broader match for external apply
]


def _find_apply_button(snapshot: dict) -> str | None:
    """Find the external Apply button ref in a job detail snapshot.

    Searches for a ``button`` or ``link`` whose accessible name matches
    known Apply button patterns (e.g. "Apply to … on company website").
    Excludes Easy Apply buttons.

    Returns the element's ``ref`` or ``None`` if not found.
    """
    candidates: list[dict] = []
    _collect_apply_candidates(snapshot, candidates)

    for node in candidates:
        name_lower = node.get("name", "").lower()
        # Skip Easy Apply buttons
        if "easy apply" in name_lower:
            continue
        # Check for external apply patterns
        if any(pattern in name_lower for pattern in _APPLY_BUTTON_PATTERNS):
            ref = node.get("ref")
            if ref:
                return ref

    return None


def _collect_apply_candidates(node: dict, candidates: list[dict]) -> None:
    """Recursively collect button/link nodes that might be Apply buttons."""
    role = node.get("role", "")
    name_lower = node.get("name", "").lower()

    if role in ("button", "link") and "apply" in name_lower:
        candidates.append(node)

    for child in node.get("children", []):
        if isinstance(child, dict):
            _collect_apply_candidates(child, candidates)


def resolve_external_url(
    linkedin_url: str,
    *,
    browser: ScraperBrowserOps,
    timeout: int = 30000,
) -> str | None:
    """Navigate to a job detail page, click Apply, capture external URL from new tab.

    Flow:
    1. Navigate to *linkedin_url* (the LinkedIn job detail page).
    2. Take a snapshot and find the external Apply button.
    3. If no Apply button is found, return ``None``.
    4. Click the Apply button.
    5. Wait briefly for a new tab to open.
    6. Detect the new tab via ``browser.get_tabs()``.
    7. Select the new tab, capture its URL, close it, and return to the
       original tab.
    8. Return the captured external URL, or ``None`` on timeout/error.

    Parameters
    ----------
    linkedin_url : str
        The LinkedIn job detail page URL (e.g.
        ``https://www.linkedin.com/jobs/view/12345/``).
    browser : ScraperBrowserOps
        Browser adapter providing navigation, snapshot, and tab operations.
    timeout : int
        Maximum time in milliseconds to wait for the external tab to open
        (default 30 000 ms).

    Returns
    -------
    str | None
        The external application URL, or ``None`` if the Apply button was
        not found or the external page failed to open.
    """
    try:
        # Step 1: Navigate to the job detail page
        logger.info("Navigating to job detail page: %s", linkedin_url)
        browser.navigate(linkedin_url)

        # Step 2: Take snapshot and find the Apply button
        snapshot = browser.snapshot()
        apply_ref = _find_apply_button(snapshot)

        if apply_ref is None:
            logger.warning("No external Apply button found on %s", linkedin_url)
            return None

        # Step 3: Click the Apply button
        logger.info("Clicking external Apply button (ref=%s)", apply_ref)
        browser.click(apply_ref)

        # Step 4: Poll for new tab instead of fixed wait
        max_polls = int((timeout / 1000.0) / 0.5)
        tabs: list[dict] = []
        for _ in range(max_polls):
            browser.wait_for(time=0.5)
            tabs = browser.get_tabs()
            if len(tabs) >= 2:
                break

        # Step 5: Check if a new tab was detected
        if len(tabs) < 2:
            logger.warning(
                "No new tab detected after clicking Apply on %s", linkedin_url
            )
            return None

        # Step 6: Select the new tab (last tab is the newly opened one)
        new_tab_index = len(tabs) - 1
        browser.select_tab(new_tab_index)

        # Capture the URL from the new tab
        new_tab = tabs[new_tab_index]
        external_url = new_tab.get("url", "")

        if not external_url:
            logger.warning("New tab has no URL on %s", linkedin_url)
            browser.close_tab()
            browser.select_tab(0)
            return None

        logger.info("Captured external URL: %s", external_url)

        # Step 7: Close the external tab and return to the original
        browser.close_tab()
        browser.select_tab(0)

        return external_url

    except Exception:
        logger.exception(
            "Error resolving external URL for %s", linkedin_url
        )
        return None
