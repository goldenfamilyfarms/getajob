"""Unit tests for autofill_pw.linkedin_scraper module.

Tests cover:
- detect_login_wall: login wall detection with/without job results
- find_pagination_next: finding Next button ref in pagination
- scroll_job_panel: scrolling job listing panel to load all cards
- resolve_external_url: resolving external application URLs from job detail pages
"""

from __future__ import annotations

import logging
from typing import Any

import pytest

from autofill_pw.linkedin_scraper import (
    detect_login_wall,
    find_pagination_next,
    scroll_job_panel,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _node(
    role: str = "generic",
    name: str = "",
    ref: str = "e1",
    children: list | None = None,
    **kwargs: Any,
) -> dict:
    """Build a minimal accessibility snapshot node."""
    node: dict = {"role": role, "name": name, "ref": ref}
    node.update(kwargs)
    if children is not None:
        node["children"] = children
    return node


def _snapshot(*children: dict) -> dict:
    """Wrap child nodes in a root snapshot node."""
    return _node(role="document", name="", ref="root", children=list(children))


def _job_card_node(job_id: str = "12345", ref: str = "card1") -> dict:
    """Build a minimal job card node with a /jobs/view/ link."""
    return _node(
        role="listitem",
        name="",
        ref=ref,
        children=[
            _node(
                role="link",
                name=f"Software Engineer https://www.linkedin.com/jobs/view/{job_id}/",
                ref=f"link-{ref}",
            ),
            _node(role="generic", name="Acme Corp", ref=f"company-{ref}"),
            _node(role="generic", name="Remote", ref=f"loc-{ref}"),
        ],
    )


class FakeBrowser:
    """Fake browser adapter for testing scroll_job_panel."""

    def __init__(self, snapshots: list[dict]) -> None:
        self._snapshots = list(snapshots)
        self._index = 0
        self.click_calls: list[str] = []
        self.type_calls: list[tuple[str, str]] = []
        self.wait_calls: list[float] = []

    def navigate(self, url: str) -> None:
        pass

    def click(self, ref: str) -> None:
        self.click_calls.append(ref)

    def type(self, ref: str, text: str) -> None:
        self.type_calls.append((ref, text))

    def snapshot(self) -> dict:
        if self._index < len(self._snapshots):
            snap = self._snapshots[self._index]
            self._index += 1
            return snap
        return self._snapshots[-1]

    def wait_for(self, *, time: float) -> None:
        self.wait_calls.append(time)

    def get_tabs(self) -> list[dict]:
        return []

    def select_tab(self, index: int) -> None:
        pass

    def close_tab(self) -> None:
        pass


# ---------------------------------------------------------------------------
# detect_login_wall
# ---------------------------------------------------------------------------


class TestDetectLoginWall:
    """Tests for detect_login_wall(snapshot)."""

    def test_login_wall_with_sign_in(self):
        """Snapshot with 'Sign in' and no job results → login wall."""
        snap = _snapshot(
            _node(role="heading", name="Sign in to LinkedIn"),
            _node(role="textbox", name="Email", ref="e1"),
            _node(role="textbox", name="Password", ref="e2"),
            _node(role="button", name="Sign in", ref="e3"),
        )
        assert detect_login_wall(snap) is True

    def test_login_wall_with_join_now(self):
        """Snapshot with 'Join now' and no job results → login wall."""
        snap = _snapshot(
            _node(role="heading", name="Join now to see what you're missing"),
            _node(role="button", name="Join now", ref="e1"),
        )
        assert detect_login_wall(snap) is True

    def test_login_wall_with_session_expired(self):
        """Snapshot with session expiry message → login wall."""
        snap = _snapshot(
            _node(role="heading", name="Your session has expired"),
            _node(role="button", name="Sign in", ref="e1"),
        )
        assert detect_login_wall(snap) is True

    def test_no_login_wall_with_job_results(self):
        """Snapshot with job results present → not a login wall."""
        snap = _snapshot(
            _node(role="heading", name="Jobs search results"),
            _node(
                role="list",
                name="",
                ref="list1",
                children=[_job_card_node("111"), _job_card_node("222")],
            ),
        )
        assert detect_login_wall(snap) is False

    def test_no_login_wall_when_both_signals_present(self):
        """If login signals AND job results are both present, not a wall.

        This handles the case where a page has a small sign-in prompt
        alongside actual search results.
        """
        snap = _snapshot(
            _node(role="heading", name="Sign in for more results"),
            _node(
                role="list",
                name="",
                ref="list1",
                children=[_job_card_node("333")],
            ),
            _node(
                role="link",
                name="View job https://www.linkedin.com/jobs/view/333/",
                ref="link1",
            ),
        )
        assert detect_login_wall(snap) is False

    def test_no_login_wall_empty_snapshot(self):
        """An empty snapshot has no login signals → not a login wall."""
        snap = _snapshot()
        assert detect_login_wall(snap) is False

    def test_login_wall_case_insensitive(self):
        """Login wall detection is case-insensitive."""
        snap = _snapshot(
            _node(role="heading", name="SIGN IN to continue"),
        )
        assert detect_login_wall(snap) is True

    def test_login_wall_logged(self, caplog):
        """Login wall detection logs a warning."""
        snap = _snapshot(
            _node(role="heading", name="Sign in"),
        )
        with caplog.at_level(logging.WARNING, logger="autofill_pw.linkedin_scraper"):
            detect_login_wall(snap)
        assert "login wall detected" in caplog.text.lower()


# ---------------------------------------------------------------------------
# find_pagination_next
# ---------------------------------------------------------------------------


class TestFindPaginationNext:
    """Tests for find_pagination_next(snapshot)."""

    def test_finds_next_button(self):
        """A button named 'Next' returns its ref."""
        snap = _snapshot(
            _node(role="button", name="Next", ref="next-btn"),
        )
        assert find_pagination_next(snap) == "next-btn"

    def test_finds_next_link(self):
        """A link named 'Next' returns its ref."""
        snap = _snapshot(
            _node(role="link", name="Next", ref="next-link"),
        )
        assert find_pagination_next(snap) == "next-link"

    def test_finds_next_with_extra_text(self):
        """A button whose name contains 'Next' (e.g., 'Next page') is found."""
        snap = _snapshot(
            _node(role="button", name="Next page", ref="next-btn"),
        )
        assert find_pagination_next(snap) == "next-btn"

    def test_returns_none_when_no_next(self):
        """No Next element → returns None."""
        snap = _snapshot(
            _node(role="button", name="Previous", ref="prev-btn"),
            _node(role="button", name="Page 3", ref="p3-btn"),
        )
        assert find_pagination_next(snap) is None

    def test_returns_none_for_disabled_next(self):
        """A disabled Next button → returns None (last page)."""
        snap = _snapshot(
            _node(role="button", name="Next", ref="next-btn", disabled=True),
        )
        assert find_pagination_next(snap) is None

    def test_returns_none_for_empty_snapshot(self):
        """Empty snapshot → returns None."""
        snap = _snapshot()
        assert find_pagination_next(snap) is None

    def test_finds_nested_next_button(self):
        """Next button nested inside a navigation region is found."""
        snap = _snapshot(
            _node(
                role="navigation",
                name="Pagination",
                ref="nav1",
                children=[
                    _node(role="button", name="Previous", ref="prev-btn"),
                    _node(role="button", name="1", ref="p1"),
                    _node(role="button", name="2", ref="p2"),
                    _node(role="button", name="Next", ref="next-btn"),
                ],
            ),
        )
        assert find_pagination_next(snap) == "next-btn"

    def test_case_insensitive_match(self):
        """Matching is case-insensitive."""
        snap = _snapshot(
            _node(role="button", name="NEXT", ref="next-btn"),
        )
        assert find_pagination_next(snap) == "next-btn"


# ---------------------------------------------------------------------------
# scroll_job_panel
# ---------------------------------------------------------------------------


class TestScrollJobPanel:
    """Tests for scroll_job_panel(browser)."""

    def test_returns_final_snapshot(self):
        """Returns the last snapshot after scrolling stabilises."""
        snap1 = _snapshot(
            _node(
                role="list",
                name="",
                ref="list1",
                children=[_job_card_node("1", "c1")],
            ),
        )
        snap2 = _snapshot(
            _node(
                role="list",
                name="",
                ref="list1",
                children=[
                    _job_card_node("1", "c1"),
                    _job_card_node("2", "c2"),
                ],
            ),
        )
        # Third and fourth snapshots same count as second → 2 consecutive stable → stops
        snap3 = _snapshot(
            _node(
                role="list",
                name="",
                ref="list1",
                children=[
                    _job_card_node("1", "c1"),
                    _job_card_node("2", "c2"),
                ],
            ),
        )
        snap4 = _snapshot(
            _node(
                role="list",
                name="",
                ref="list1",
                children=[
                    _job_card_node("1", "c1"),
                    _job_card_node("2", "c2"),
                ],
            ),
        )

        browser = FakeBrowser([snap1, snap2, snap3, snap4])
        result = scroll_job_panel(browser=browser)

        # Should return the snapshot where count stabilised
        assert result is not None
        assert result["role"] == "document"

    def test_stops_when_no_new_cards(self):
        """Stops scrolling when card count doesn't increase for 2 consecutive iterations."""
        snap = _snapshot(
            _node(
                role="list",
                name="",
                ref="list1",
                children=[_job_card_node("1", "c1")],
            ),
        )
        # Same snapshot every time → 2 consecutive stable → stops
        browser = FakeBrowser([snap, snap, snap])
        scroll_job_panel(browser=browser)

        # Should have sent at least one Page Down
        assert len(browser.type_calls) >= 1

    def test_scrolls_until_stable(self):
        """Scrolls multiple times as new cards appear."""
        snap1 = _snapshot(
            _node(
                role="list",
                name="",
                ref="list1",
                children=[_job_card_node("1", "c1")],
            ),
        )
        snap2 = _snapshot(
            _node(
                role="list",
                name="",
                ref="list1",
                children=[
                    _job_card_node("1", "c1"),
                    _job_card_node("2", "c2"),
                ],
            ),
        )
        snap3 = _snapshot(
            _node(
                role="list",
                name="",
                ref="list1",
                children=[
                    _job_card_node("1", "c1"),
                    _job_card_node("2", "c2"),
                    _job_card_node("3", "c3"),
                ],
            ),
        )
        # Fourth and fifth snapshots same as third → 2 consecutive stable → stops
        snap4 = snap3
        snap5 = snap3

        browser = FakeBrowser([snap1, snap2, snap3, snap4, snap5])
        result = scroll_job_panel(browser=browser)

        # Should have scrolled at least 3 times (snap1 initial, then scroll iterations)
        assert len(browser.wait_calls) >= 2
        assert result is not None

    def test_empty_page_returns_immediately(self):
        """A page with no job cards returns the snapshot after 2 stable iterations."""
        snap = _snapshot(
            _node(role="heading", name="No results found"),
        )
        # Three snapshots: initial + 2 consecutive stable (0 cards each)
        browser = FakeBrowser([snap, snap, snap])
        result = scroll_job_panel(browser=browser)

        assert result is not None


# ---------------------------------------------------------------------------
# scrape_linkedin_search
# ---------------------------------------------------------------------------

from autofill_pw.linkedin_scraper import scrape_linkedin_search


def _easy_apply_card_node(job_id: str = "12345", ref: str = "card1") -> dict:
    """Build a job card node with an Easy Apply badge."""
    return _node(
        role="listitem",
        name="",
        ref=ref,
        children=[
            _node(
                role="link",
                name=f"Data Analyst https://www.linkedin.com/jobs/view/{job_id}/",
                ref=f"link-{ref}",
            ),
            _node(role="generic", name="BigCo", ref=f"company-{ref}"),
            _node(role="generic", name="New York, NY", ref=f"loc-{ref}"),
            _node(role="generic", name="Easy Apply", ref=f"easy-{ref}"),
        ],
    )


class TestScrapeLinkedinSearch:
    """Tests for scrape_linkedin_search orchestration function."""

    def test_single_page_returns_cards(self):
        """Single page with cards and no Next button returns all cards."""
        page_snap = _snapshot(
            _node(
                role="list",
                name="",
                ref="list1",
                children=[
                    _job_card_node("111", "c1"),
                    _job_card_node("222", "c2"),
                ],
            ),
        )
        # Snapshots: login wall check, scroll initial,
        # scroll stable iteration 1, scroll stable iteration 2, then no Next button
        browser = FakeBrowser([page_snap, page_snap, page_snap, page_snap])
        result = scrape_linkedin_search(
            "https://www.linkedin.com/jobs/search/?keywords=python",
            browser=browser,
            max_pages=3,
        )
        assert len(result) == 2
        assert {c.job_id for c in result} == {"111", "222"}

    def test_login_wall_aborts(self):
        """Login wall detected → sys.exit is called."""
        login_snap = _snapshot(
            _node(role="heading", name="Sign in to LinkedIn"),
            _node(role="button", name="Sign in", ref="e1"),
        )
        browser = FakeBrowser([login_snap])
        with pytest.raises(SystemExit):
            scrape_linkedin_search(
                "https://www.linkedin.com/jobs/search/?keywords=python",
                browser=browser,
            )

    def test_deduplicates_across_pages(self):
        """Cards with the same job_id across pages are deduplicated."""
        page1_snap = _snapshot(
            _node(
                role="list",
                name="",
                ref="list1",
                children=[
                    _job_card_node("111", "c1"),
                    _job_card_node("222", "c2"),
                ],
            ),
            _node(role="button", name="Next", ref="next-btn"),
        )
        page2_snap = _snapshot(
            _node(
                role="list",
                name="",
                ref="list1",
                children=[
                    _job_card_node("222", "c3"),  # duplicate
                    _job_card_node("333", "c4"),
                ],
            ),
        )
        # Sequence: login check, scroll p1 initial, scroll p1 stable x2,
        # after click Next + wait, scroll p2 initial, scroll p2 stable x2
        browser = FakeBrowser([
            page1_snap,  # login wall check
            page1_snap,  # scroll_job_panel initial snapshot
            page1_snap,  # scroll_job_panel stable (count 1)
            page1_snap,  # scroll_job_panel stable (count 2) → stops
            page2_snap,  # scroll_job_panel after pagination (initial)
            page2_snap,  # scroll_job_panel stable (count 1)
            page2_snap,  # scroll_job_panel stable (count 2) → stops
        ])
        result = scrape_linkedin_search(
            "https://www.linkedin.com/jobs/search/?keywords=python",
            browser=browser,
            max_pages=3,
        )
        assert len(result) == 3
        assert [c.job_id for c in result] == ["111", "222", "333"]

    def test_respects_max_pages(self):
        """Stops after max_pages even if Next button is available."""
        page_snap = _snapshot(
            _node(
                role="list",
                name="",
                ref="list1",
                children=[_job_card_node("111", "c1")],
            ),
            _node(role="button", name="Next", ref="next-btn"),
        )
        # With max_pages=1, should only scrape one page
        # login check, scroll initial, scroll stable x2
        browser = FakeBrowser([page_snap, page_snap, page_snap, page_snap])
        result = scrape_linkedin_search(
            "https://www.linkedin.com/jobs/search/?keywords=python",
            browser=browser,
            max_pages=1,
        )
        assert len(result) == 1
        assert result[0].job_id == "111"

    def test_stops_when_no_next_button(self):
        """Stops pagination when no Next button is found."""
        page_snap = _snapshot(
            _node(
                role="list",
                name="",
                ref="list1",
                children=[_job_card_node("111", "c1")],
            ),
            # No Next button
        )
        # login check, scroll initial, scroll stable x2
        browser = FakeBrowser([page_snap, page_snap, page_snap, page_snap])
        result = scrape_linkedin_search(
            "https://www.linkedin.com/jobs/search/?keywords=python",
            browser=browser,
            max_pages=5,
        )
        assert len(result) == 1

    def test_preserves_first_occurrence_on_dedup(self):
        """Deduplication keeps the first occurrence of a duplicate job_id."""
        page1_snap = _snapshot(
            _node(
                role="list",
                name="",
                ref="list1",
                children=[_job_card_node("111", "c1")],
            ),
            _node(role="button", name="Next", ref="next-btn"),
        )
        # Page 2 has same job_id but different card ref
        page2_snap = _snapshot(
            _node(
                role="list",
                name="",
                ref="list1",
                children=[_job_card_node("111", "c2")],
            ),
        )
        browser = FakeBrowser([
            page1_snap,  # login check
            page1_snap,  # scroll initial
            page1_snap,  # scroll stable (count 1)
            page1_snap,  # scroll stable (count 2) → stops
            page2_snap,  # scroll p2 initial
            page2_snap,  # scroll p2 stable (count 1)
            page2_snap,  # scroll p2 stable (count 2) → stops
        ])
        result = scrape_linkedin_search(
            "https://www.linkedin.com/jobs/search/?keywords=python",
            browser=browser,
            max_pages=2,
        )
        assert len(result) == 1
        assert result[0].job_id == "111"

    def test_empty_search_results(self):
        """Empty search results page returns empty list."""
        empty_snap = _snapshot(
            _node(role="heading", name="No results found"),
        )
        # login check, scroll initial, scroll stable x2
        browser = FakeBrowser([empty_snap, empty_snap, empty_snap, empty_snap])
        result = scrape_linkedin_search(
            "https://www.linkedin.com/jobs/search/?keywords=nonexistent",
            browser=browser,
        )
        assert result == []

    def test_navigates_to_search_url(self):
        """Verifies the browser navigates to the provided search URL."""
        page_snap = _snapshot(
            _node(
                role="list",
                name="",
                ref="list1",
                children=[_job_card_node("111", "c1")],
            ),
        )
        # login check, scroll initial, scroll stable x2
        browser = FakeBrowser([page_snap, page_snap, page_snap, page_snap])
        # Track navigate calls
        navigate_calls: list[str] = []
        original_navigate = browser.navigate

        def tracking_navigate(url: str) -> None:
            navigate_calls.append(url)
            return original_navigate(url)

        browser.navigate = tracking_navigate  # type: ignore[assignment]

        scrape_linkedin_search(
            "https://www.linkedin.com/jobs/search/?keywords=python",
            browser=browser,
        )
        assert navigate_calls[0] == "https://www.linkedin.com/jobs/search/?keywords=python"


# ---------------------------------------------------------------------------
# resolve_external_url
# ---------------------------------------------------------------------------

from autofill_pw.linkedin_scraper import resolve_external_url


class FakeBrowserWithTabs:
    """Fake browser adapter with tab support for testing resolve_external_url."""

    def __init__(
        self,
        snapshots: list[dict],
        tabs_after_click: list[dict] | None = None,
        raise_on_click: Exception | None = None,
    ) -> None:
        self._snapshots = list(snapshots)
        self._snap_index = 0
        self._tabs_after_click = tabs_after_click or []
        self._raise_on_click = raise_on_click
        self.navigate_calls: list[str] = []
        self.click_calls: list[str] = []
        self.wait_calls: list[float] = []
        self.select_tab_calls: list[int] = []
        self.close_tab_calls: int = 0

    def navigate(self, url: str) -> None:
        self.navigate_calls.append(url)

    def click(self, ref: str) -> None:
        if self._raise_on_click is not None:
            raise self._raise_on_click
        self.click_calls.append(ref)

    def type(self, ref: str, text: str) -> None:
        pass

    def snapshot(self) -> dict:
        if self._snap_index < len(self._snapshots):
            snap = self._snapshots[self._snap_index]
            self._snap_index += 1
            return snap
        return self._snapshots[-1]

    def wait_for(self, *, time: float) -> None:
        self.wait_calls.append(time)

    def get_tabs(self) -> list[dict]:
        return self._tabs_after_click

    def select_tab(self, index: int) -> None:
        self.select_tab_calls.append(index)

    def close_tab(self) -> None:
        self.close_tab_calls += 1


def _job_detail_snapshot_with_apply(
    apply_label: str = "Apply to Software Engineer on company website",
    apply_ref: str = "apply-btn",
) -> dict:
    """Build a job detail page snapshot with an external Apply button."""
    return _snapshot(
        _node(role="heading", name="Software Engineer", ref="h1"),
        _node(role="generic", name="Acme Corp", ref="company"),
        _node(role="button", name=apply_label, ref=apply_ref),
    )


def _job_detail_snapshot_no_apply() -> dict:
    """Build a job detail page snapshot without an Apply button."""
    return _snapshot(
        _node(role="heading", name="Software Engineer", ref="h1"),
        _node(role="generic", name="Acme Corp", ref="company"),
        _node(role="button", name="Save", ref="save-btn"),
    )


def _job_detail_snapshot_easy_apply() -> dict:
    """Build a job detail page snapshot with only an Easy Apply button."""
    return _snapshot(
        _node(role="heading", name="Software Engineer", ref="h1"),
        _node(role="generic", name="Acme Corp", ref="company"),
        _node(role="button", name="Easy Apply to Software Engineer", ref="easy-btn"),
    )


class TestResolveExternalUrl:
    """Tests for resolve_external_url(linkedin_url, browser, timeout)."""

    def test_captures_external_url_from_new_tab(self):
        """Clicks Apply, detects new tab, captures URL, closes tab."""
        snap = _job_detail_snapshot_with_apply()
        tabs = [
            {"url": "https://www.linkedin.com/jobs/view/12345/"},
            {"url": "https://acme.wd5.myworkdayjobs.com/apply/12345"},
        ]
        browser = FakeBrowserWithTabs(snapshots=[snap], tabs_after_click=tabs)

        result = resolve_external_url(
            "https://www.linkedin.com/jobs/view/12345/",
            browser=browser,
            timeout=5000,
        )

        assert result == "https://acme.wd5.myworkdayjobs.com/apply/12345"
        assert browser.navigate_calls == ["https://www.linkedin.com/jobs/view/12345/"]
        assert "apply-btn" in browser.click_calls
        assert browser.close_tab_calls == 1
        # Should select new tab (index 1) then return to original (index 0)
        assert 1 in browser.select_tab_calls
        assert 0 in browser.select_tab_calls

    def test_returns_none_when_no_apply_button(self):
        """No Apply button on the page → returns None."""
        snap = _job_detail_snapshot_no_apply()
        browser = FakeBrowserWithTabs(snapshots=[snap])

        result = resolve_external_url(
            "https://www.linkedin.com/jobs/view/12345/",
            browser=browser,
        )

        assert result is None

    def test_returns_none_when_only_easy_apply(self):
        """Only Easy Apply button present → returns None (skips Easy Apply)."""
        snap = _job_detail_snapshot_easy_apply()
        browser = FakeBrowserWithTabs(snapshots=[snap])

        result = resolve_external_url(
            "https://www.linkedin.com/jobs/view/12345/",
            browser=browser,
        )

        assert result is None

    def test_returns_none_when_no_new_tab(self):
        """Apply button clicked but no new tab opens → returns None."""
        snap = _job_detail_snapshot_with_apply()
        # Only one tab (original) — no new tab opened
        tabs = [{"url": "https://www.linkedin.com/jobs/view/12345/"}]
        browser = FakeBrowserWithTabs(snapshots=[snap], tabs_after_click=tabs)

        result = resolve_external_url(
            "https://www.linkedin.com/jobs/view/12345/",
            browser=browser,
        )

        assert result is None

    def test_returns_none_when_new_tab_has_no_url(self):
        """New tab detected but has no URL → returns None."""
        snap = _job_detail_snapshot_with_apply()
        tabs = [
            {"url": "https://www.linkedin.com/jobs/view/12345/"},
            {"url": ""},
        ]
        browser = FakeBrowserWithTabs(snapshots=[snap], tabs_after_click=tabs)

        result = resolve_external_url(
            "https://www.linkedin.com/jobs/view/12345/",
            browser=browser,
        )

        assert result is None
        # Should still close the tab and return to original
        assert browser.close_tab_calls == 1
        assert 0 in browser.select_tab_calls

    def test_returns_none_on_exception(self):
        """Browser exception during click → returns None."""
        snap = _job_detail_snapshot_with_apply()
        browser = FakeBrowserWithTabs(
            snapshots=[snap],
            raise_on_click=TimeoutError("Browser timeout"),
        )

        result = resolve_external_url(
            "https://www.linkedin.com/jobs/view/12345/",
            browser=browser,
        )

        assert result is None

    def test_apply_on_company_website_link(self):
        """Finds Apply button with 'Apply on company website' label."""
        snap = _job_detail_snapshot_with_apply(
            apply_label="Apply on company website",
            apply_ref="apply-link",
        )
        tabs = [
            {"url": "https://www.linkedin.com/jobs/view/99999/"},
            {"url": "https://careers.example.com/job/99999"},
        ]
        browser = FakeBrowserWithTabs(snapshots=[snap], tabs_after_click=tabs)

        result = resolve_external_url(
            "https://www.linkedin.com/jobs/view/99999/",
            browser=browser,
        )

        assert result == "https://careers.example.com/job/99999"

    def test_apply_button_as_link_role(self):
        """Finds Apply button when it has role='link' instead of 'button'."""
        snap = _snapshot(
            _node(role="heading", name="Data Analyst", ref="h1"),
            _node(
                role="link",
                name="Apply to Data Analyst on company website",
                ref="apply-link",
            ),
        )
        tabs = [
            {"url": "https://www.linkedin.com/jobs/view/55555/"},
            {"url": "https://jobs.lever.co/example/55555"},
        ]
        browser = FakeBrowserWithTabs(snapshots=[snap], tabs_after_click=tabs)

        result = resolve_external_url(
            "https://www.linkedin.com/jobs/view/55555/",
            browser=browser,
        )

        assert result == "https://jobs.lever.co/example/55555"

    def test_on_company_truncated_label(self):
        """Finds Apply button with truncated 'on company' aria-label from LinkedIn."""
        snap = _snapshot(
            _node(role="heading", name="Sales Director", ref="h1"),
            _node(
                role="button",
                name="Apply on company",
                ref="apply-ext",
            ),
        )
        tabs = [
            {"url": "https://www.linkedin.com/jobs/view/77777/"},
            {"url": "https://acme.wd5.myworkdayjobs.com/apply/77777"},
        ]
        browser = FakeBrowserWithTabs(snapshots=[snap], tabs_after_click=tabs)

        result = resolve_external_url(
            "https://www.linkedin.com/jobs/view/77777/",
            browser=browser,
        )

        assert result == "https://acme.wd5.myworkdayjobs.com/apply/77777"
        assert "apply-ext" in browser.click_calls

    def test_waits_with_correct_timeout(self):
        """Timeout parameter controls polling — polls at 0.5s intervals."""
        snap = _job_detail_snapshot_with_apply()
        tabs = [
            {"url": "https://www.linkedin.com/jobs/view/12345/"},
            {"url": "https://example.com/apply"},
        ]
        browser = FakeBrowserWithTabs(snapshots=[snap], tabs_after_click=tabs)

        resolve_external_url(
            "https://www.linkedin.com/jobs/view/12345/",
            browser=browser,
            timeout=10000,
        )

        # timeout=10000ms → max_polls = 20, polls at 0.5s intervals
        # Should have at least one 0.5s wait call (tab found on first poll)
        assert any(w == 0.5 for w in browser.wait_calls)


# ---------------------------------------------------------------------------
# resolve_external_url — polling loop verification (Task 12.1)
# Requirements: 8.1, 8.2, 8.3, 8.4, 8.5
# ---------------------------------------------------------------------------


class FakeBrowserDelayedTabs:
    """Fake browser that simulates a new tab appearing after N polls.

    ``get_tabs`` returns a single-tab list for the first *delay_polls*
    calls, then returns a two-tab list (simulating the external tab
    opening after a delay).
    """

    def __init__(
        self,
        snapshots: list[dict],
        external_url: str = "https://example.com/apply",
        delay_polls: int = 0,
        raise_during_poll: Exception | None = None,
    ) -> None:
        self._snapshots = list(snapshots)
        self._snap_index = 0
        self._external_url = external_url
        self._delay_polls = delay_polls
        self._raise_during_poll = raise_during_poll
        self._get_tabs_calls = 0
        self.navigate_calls: list[str] = []
        self.click_calls: list[str] = []
        self.wait_calls: list[float] = []
        self.select_tab_calls: list[int] = []
        self.close_tab_calls: int = 0

    def navigate(self, url: str) -> None:
        self.navigate_calls.append(url)

    def click(self, ref: str) -> None:
        self.click_calls.append(ref)

    def type(self, ref: str, text: str) -> None:
        pass

    def snapshot(self) -> dict:
        if self._snap_index < len(self._snapshots):
            snap = self._snapshots[self._snap_index]
            self._snap_index += 1
            return snap
        return self._snapshots[-1]

    def wait_for(self, *, time: float) -> None:
        self.wait_calls.append(time)

    def get_tabs(self) -> list[dict]:
        self._get_tabs_calls += 1
        if self._raise_during_poll is not None:
            raise self._raise_during_poll
        if self._get_tabs_calls <= self._delay_polls:
            return [{"url": "https://www.linkedin.com/jobs/view/12345/"}]
        return [
            {"url": "https://www.linkedin.com/jobs/view/12345/"},
            {"url": self._external_url},
        ]

    def select_tab(self, index: int) -> None:
        self.select_tab_calls.append(index)

    def close_tab(self) -> None:
        self.close_tab_calls += 1


class TestResolveExternalUrlPolling:
    """Tests verifying the resolve_external_url polling loop behaviour.

    Validates: Requirements 8.1, 8.2, 8.3, 8.4, 8.5
    """

    def test_all_poll_waits_are_half_second(self):
        """Req 8.1: Every poll iteration waits exactly 0.5 seconds."""
        snap = _job_detail_snapshot_with_apply()
        # Tab appears after 3 polls
        browser = FakeBrowserDelayedTabs(
            snapshots=[snap],
            external_url="https://example.com/apply",
            delay_polls=3,
        )

        result = resolve_external_url(
            "https://www.linkedin.com/jobs/view/12345/",
            browser=browser,
            timeout=10000,
        )

        assert result == "https://example.com/apply"
        # All wait_for calls in the polling loop should be 0.5s
        poll_waits = browser.wait_calls
        assert len(poll_waits) >= 4  # 3 failed polls + 1 successful poll
        assert all(w == 0.5 for w in poll_waits)

    def test_max_polls_matches_timeout(self):
        """Req 8.1: Number of polls = timeout_seconds / 0.5."""
        snap = _job_detail_snapshot_with_apply()
        # No tab ever appears — browser always returns 1 tab
        browser = FakeBrowserDelayedTabs(
            snapshots=[snap],
            delay_polls=999,  # never opens
        )

        result = resolve_external_url(
            "https://www.linkedin.com/jobs/view/12345/",
            browser=browser,
            timeout=5000,  # 5 seconds → 10 polls
        )

        assert result is None
        # Should have polled exactly 10 times (5000ms / 1000 / 0.5)
        assert len(browser.wait_calls) == 10

    def test_new_tab_detection_url_capture_close_return(self):
        """Req 8.2: Detects new tab, captures URL, closes tab, returns to tab 0."""
        snap = _job_detail_snapshot_with_apply()
        browser = FakeBrowserDelayedTabs(
            snapshots=[snap],
            external_url="https://careers.acme.com/job/42",
            delay_polls=1,  # tab appears on second poll
        )

        result = resolve_external_url(
            "https://www.linkedin.com/jobs/view/12345/",
            browser=browser,
            timeout=10000,
        )

        # URL captured correctly
        assert result == "https://careers.acme.com/job/42"
        # Selected the new tab (index 1), then returned to original (index 0)
        assert browser.select_tab_calls == [1, 0]
        # Closed the external tab
        assert browser.close_tab_calls == 1

    def test_timeout_returns_none_with_warning(self, caplog):
        """Req 8.3: Timeout returns None and logs a warning."""
        snap = _job_detail_snapshot_with_apply()
        browser = FakeBrowserDelayedTabs(
            snapshots=[snap],
            delay_polls=999,  # never opens
        )

        with caplog.at_level(logging.WARNING, logger="autofill_pw.linkedin_scraper"):
            result = resolve_external_url(
                "https://www.linkedin.com/jobs/view/12345/",
                browser=browser,
                timeout=2000,  # 2 seconds → 4 polls, all fail
            )

        assert result is None
        assert "no new tab detected" in caplog.text.lower()

    def test_returns_nonempty_string_on_success(self):
        """Req 8.4: Successful resolution returns a non-empty string."""
        snap = _job_detail_snapshot_with_apply()
        browser = FakeBrowserDelayedTabs(
            snapshots=[snap],
            external_url="https://workday.example.com/apply/123",
        )

        result = resolve_external_url(
            "https://www.linkedin.com/jobs/view/12345/",
            browser=browser,
        )

        assert isinstance(result, str)
        assert len(result) > 0

    def test_exception_during_polling_returns_none(self, caplog):
        """Req 8.5: Exception in polling loop is caught, returns None."""
        snap = _job_detail_snapshot_with_apply()
        browser = FakeBrowserDelayedTabs(
            snapshots=[snap],
            raise_during_poll=RuntimeError("Network error"),
        )

        with caplog.at_level(logging.ERROR, logger="autofill_pw.linkedin_scraper"):
            result = resolve_external_url(
                "https://www.linkedin.com/jobs/view/12345/",
                browser=browser,
            )

        assert result is None
        assert "error resolving external url" in caplog.text.lower()

    def test_delayed_tab_opening_still_captured(self):
        """Tab opens after several polls — still captured correctly."""
        snap = _job_detail_snapshot_with_apply()
        browser = FakeBrowserDelayedTabs(
            snapshots=[snap],
            external_url="https://slow-ats.example.com/apply",
            delay_polls=5,  # tab appears on 6th poll
        )

        result = resolve_external_url(
            "https://www.linkedin.com/jobs/view/12345/",
            browser=browser,
            timeout=30000,
        )

        assert result == "https://slow-ats.example.com/apply"
        # Should have waited 6 times (5 failed + 1 successful)
        assert len(browser.wait_calls) == 6
