"""Unit tests for autofill_pw.multipage module.

Tests cover:
- detect_navigation_button: finding next/continue/review/submit buttons,
  priority ordering, nested buttons, no-match cases
- is_same_page: identical vs different snapshots
- handle_multipage: single-page, multi-page, submit stop, loop detection,
  max_pages limit, navigation click failure
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from autofill_pw.models import FillResult
from autofill_pw.multipage import (
    detect_navigation_button,
    handle_multipage,
    is_same_page,
)


# ---------------------------------------------------------------------------
# Fake browser for testing
# ---------------------------------------------------------------------------


@dataclass
class FakeBrowser:
    """Lightweight fake implementing the BrowserOps protocol for tests."""

    snapshots: list[dict] = field(default_factory=list)
    click_calls: list[str] = field(default_factory=list)
    click_error: Exception | None = None
    _snapshot_index: int = 0

    def click(self, ref: str) -> None:
        self.click_calls.append(ref)
        if self.click_error:
            raise self.click_error

    def snapshot(self) -> dict:
        if self._snapshot_index < len(self.snapshots):
            snap = self.snapshots[self._snapshot_index]
            self._snapshot_index += 1
            return snap
        # Return last snapshot if we've run out
        if self.snapshots:
            return self.snapshots[-1]
        return {}


# ---------------------------------------------------------------------------
# detect_navigation_button
# ---------------------------------------------------------------------------


class TestDetectNavigationButton:
    """Tests for detect_navigation_button(snapshot)."""

    def test_finds_next_button(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Next", "ref": "b1"},
            ],
        }
        ref, btn_type = detect_navigation_button(snap)
        assert ref == "b1"
        assert btn_type == "next"

    def test_finds_continue_button(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Continue", "ref": "b2"},
            ],
        }
        ref, btn_type = detect_navigation_button(snap)
        assert ref == "b2"
        assert btn_type == "next"

    def test_finds_review_button(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Review Application", "ref": "b3"},
            ],
        }
        ref, btn_type = detect_navigation_button(snap)
        assert ref == "b3"
        assert btn_type == "review"

    def test_finds_submit_button(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Submit Application", "ref": "b4"},
            ],
        }
        ref, btn_type = detect_navigation_button(snap)
        assert ref == "b4"
        assert btn_type == "submit"

    def test_finds_plain_submit(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Submit", "ref": "b5"},
            ],
        }
        ref, btn_type = detect_navigation_button(snap)
        assert ref == "b5"
        assert btn_type == "submit"

    def test_submit_takes_priority_over_next(self):
        """When both Submit and Next are present, submit wins."""
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Next", "ref": "b1"},
                {"role": "button", "name": "Submit", "ref": "b2"},
            ],
        }
        ref, btn_type = detect_navigation_button(snap)
        assert ref == "b2"
        assert btn_type == "submit"

    def test_review_takes_priority_over_next(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Next", "ref": "b1"},
                {"role": "button", "name": "Review", "ref": "b2"},
            ],
        }
        ref, btn_type = detect_navigation_button(snap)
        assert ref == "b2"
        assert btn_type == "review"

    def test_submit_takes_priority_over_review(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Review", "ref": "b1"},
                {"role": "button", "name": "Submit", "ref": "b2"},
            ],
        }
        ref, btn_type = detect_navigation_button(snap)
        assert ref == "b2"
        assert btn_type == "submit"

    def test_case_insensitive_matching(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "NEXT STEP", "ref": "b1"},
            ],
        }
        ref, btn_type = detect_navigation_button(snap)
        assert ref == "b1"
        assert btn_type == "next"

    def test_nested_button(self):
        """Finds buttons nested deep in the tree."""
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {
                    "role": "group",
                    "name": "",
                    "ref": "g1",
                    "children": [
                        {
                            "role": "navigation",
                            "name": "",
                            "ref": "n1",
                            "children": [
                                {"role": "button", "name": "Continue", "ref": "b1"},
                            ],
                        },
                    ],
                },
            ],
        }
        ref, btn_type = detect_navigation_button(snap)
        assert ref == "b1"
        assert btn_type == "next"

    def test_link_role_also_detected(self):
        """Links with navigation text are also detected."""
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "link", "name": "Next", "ref": "l1"},
            ],
        }
        ref, btn_type = detect_navigation_button(snap)
        assert ref == "l1"
        assert btn_type == "next"

    def test_no_navigation_button_returns_none(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Save Draft", "ref": "b1"},
                {"role": "textbox", "name": "First Name", "ref": "t1"},
            ],
        }
        ref, btn_type = detect_navigation_button(snap)
        assert ref is None
        assert btn_type is None

    def test_empty_snapshot_returns_none(self):
        ref, btn_type = detect_navigation_button({})
        assert ref is None
        assert btn_type is None

    def test_button_without_ref_is_skipped(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Next", "ref": ""},
            ],
        }
        ref, btn_type = detect_navigation_button(snap)
        assert ref is None
        assert btn_type is None

    def test_button_without_name_is_skipped(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "", "ref": "b1"},
            ],
        }
        ref, btn_type = detect_navigation_button(snap)
        assert ref is None
        assert btn_type is None

    # -- Task 7.1: Additional verification tests --

    def test_save_and_continue_classified_as_next(self):
        """'Save and Continue' contains 'continue' keyword → type 'next'.

        Validates: Requirements 3.1, 3.6
        """
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Save and Continue", "ref": "b1"},
            ],
        }
        ref, btn_type = detect_navigation_button(snap)
        assert ref == "b1"
        assert btn_type == "next"

    def test_submit_priority_over_review_and_next(self):
        """When submit, review, and next are all present, submit wins.

        Validates: Requirements 3.6, 3.7
        """
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Next", "ref": "b1"},
                {"role": "button", "name": "Review", "ref": "b2"},
                {"role": "button", "name": "Submit Application", "ref": "b3"},
            ],
        }
        ref, btn_type = detect_navigation_button(snap)
        assert ref == "b3"
        assert btn_type == "submit"

    def test_save_and_continue_loses_to_submit(self):
        """Submit takes priority over 'Save and Continue' (next type).

        Validates: Requirements 3.6, 3.7
        """
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Save and Continue", "ref": "b1"},
                {"role": "button", "name": "Submit", "ref": "b2"},
            ],
        }
        ref, btn_type = detect_navigation_button(snap)
        assert ref == "b2"
        assert btn_type == "submit"


# ---------------------------------------------------------------------------
# is_same_page
# ---------------------------------------------------------------------------


class TestIsSamePage:
    """Tests for is_same_page(prev_snapshot, curr_snapshot)."""

    def test_identical_snapshots_return_true(self):
        snap = {
            "role": "document",
            "name": "Page 1",
            "ref": "root",
            "children": [
                {"role": "textbox", "name": "Name", "ref": "t1"},
            ],
        }
        assert is_same_page(snap, snap) is True

    def test_identical_content_different_objects_return_true(self):
        snap1 = {"role": "document", "name": "Page", "children": []}
        snap2 = {"role": "document", "name": "Page", "children": []}
        assert is_same_page(snap1, snap2) is True

    def test_different_snapshots_return_false(self):
        snap1 = {
            "role": "document",
            "name": "Page 1",
            "children": [
                {"role": "textbox", "name": "Name", "ref": "t1"},
            ],
        }
        snap2 = {
            "role": "document",
            "name": "Page 2",
            "children": [
                {"role": "textbox", "name": "Email", "ref": "t2"},
            ],
        }
        assert is_same_page(snap1, snap2) is False

    def test_different_children_return_false(self):
        snap1 = {"role": "document", "children": [{"role": "textbox", "ref": "t1"}]}
        snap2 = {"role": "document", "children": [{"role": "textbox", "ref": "t2"}]}
        assert is_same_page(snap1, snap2) is False

    def test_empty_snapshots_are_same(self):
        assert is_same_page({}, {}) is True

    def test_one_empty_one_not_are_different(self):
        assert is_same_page({}, {"role": "document"}) is False

    # -- Task 7.1: Additional verification tests --

    def test_structurally_identical_deep_snapshots_return_true(self):
        """Deeply nested but structurally identical snapshots are same.

        Validates: Requirements 6.5
        """
        snap1 = {
            "role": "document",
            "name": "Page",
            "ref": "root",
            "children": [
                {
                    "role": "group",
                    "name": "Section",
                    "ref": "g1",
                    "children": [
                        {"role": "textbox", "name": "First Name", "ref": "t1"},
                        {"role": "textbox", "name": "Last Name", "ref": "t2"},
                    ],
                },
                {"role": "button", "name": "Next", "ref": "b1"},
            ],
        }
        # Build an identical structure as a separate object
        snap2 = {
            "role": "document",
            "name": "Page",
            "ref": "root",
            "children": [
                {
                    "role": "group",
                    "name": "Section",
                    "ref": "g1",
                    "children": [
                        {"role": "textbox", "name": "First Name", "ref": "t1"},
                        {"role": "textbox", "name": "Last Name", "ref": "t2"},
                    ],
                },
                {"role": "button", "name": "Next", "ref": "b1"},
            ],
        }
        assert snap1 is not snap2  # different objects
        assert is_same_page(snap1, snap2) is True

    def test_same_structure_different_values_return_false(self):
        """Same shape but different field values → not same page.

        Validates: Requirements 6.5
        """
        snap1 = {
            "role": "document",
            "name": "Page 1",
            "ref": "root",
            "children": [
                {"role": "textbox", "name": "First Name", "ref": "t1", "value": ""},
            ],
        }
        snap2 = {
            "role": "document",
            "name": "Page 1",
            "ref": "root",
            "children": [
                {"role": "textbox", "name": "First Name", "ref": "t1", "value": "John"},
            ],
        }
        assert is_same_page(snap1, snap2) is False


# ---------------------------------------------------------------------------
# handle_multipage
# ---------------------------------------------------------------------------


class TestHandleMultipage:
    """Tests for handle_multipage orchestration."""

    def _make_page_snapshot(
        self,
        page_name: str,
        fields: list[dict] | None = None,
        nav_button: dict | None = None,
    ) -> dict:
        """Helper to build a snapshot dict for a page."""
        children = list(fields or [])
        if nav_button:
            children.append(nav_button)
        return {
            "role": "document",
            "name": page_name,
            "ref": "root",
            "children": children,
        }

    def test_single_page_no_nav_button(self):
        """Single page form with no navigation button."""
        page = self._make_page_snapshot("Page 1", fields=[
            {"role": "textbox", "name": "Name", "ref": "t1"},
        ])
        # snapshot() called twice: once at start of loop, once after fill
        browser = FakeBrowser(snapshots=[page, page])

        def fill_fn(snapshot: dict) -> list[FillResult]:
            return [
                FillResult(field_name="Name", status="success", value_intended="John"),
            ]

        results = handle_multipage(fill_fn, browser=browser)
        assert len(results) == 1
        assert results[0].status == "success"
        assert results[0].field_name == "Name"

    def test_two_page_form_with_next(self):
        """Two-page form: page 1 has Next, page 2 has no nav button."""
        page1 = self._make_page_snapshot(
            "Page 1",
            fields=[{"role": "textbox", "name": "Name", "ref": "t1"}],
            nav_button={"role": "button", "name": "Next", "ref": "b1"},
        )
        page2 = self._make_page_snapshot(
            "Page 2",
            fields=[{"role": "textbox", "name": "Email", "ref": "t2"}],
        )
        # Sequence: snap(page1), snap(page1 post-fill), snap(page2), snap(page2 post-fill)
        browser = FakeBrowser(snapshots=[page1, page1, page2, page2])

        call_count = {"n": 0}

        def fill_fn(snapshot: dict) -> list[FillResult]:
            call_count["n"] += 1
            name = snapshot.get("name", "")
            return [
                FillResult(
                    field_name=f"field_{call_count['n']}",
                    status="success",
                    value_intended=f"value_{call_count['n']}",
                ),
            ]

        results = handle_multipage(fill_fn, browser=browser)
        assert len(results) == 2
        assert results[0].field_name == "field_1"
        assert results[1].field_name == "field_2"
        # Next button should have been clicked
        assert "b1" in browser.click_calls

    def test_stops_on_submit_button(self):
        """Stops when a submit button is detected, adds manual_attention result."""
        page = self._make_page_snapshot(
            "Final Page",
            fields=[{"role": "textbox", "name": "Name", "ref": "t1"}],
            nav_button={"role": "button", "name": "Submit Application", "ref": "b1"},
        )
        browser = FakeBrowser(snapshots=[page, page])

        def fill_fn(snapshot: dict) -> list[FillResult]:
            return [
                FillResult(field_name="Name", status="success", value_intended="John"),
            ]

        results = handle_multipage(fill_fn, browser=browser)
        # Should have the fill result + the manual_attention submit marker
        assert len(results) == 2
        assert results[0].status == "success"
        assert results[1].status == "manual_attention"
        assert results[1].field_name == "__submit__"
        assert "submit button found" in results[1].error
        # Submit button should NOT have been clicked
        assert "b1" not in browser.click_calls

    def test_loop_detection(self):
        """Detects loop when consecutive pages have identical snapshots."""
        page = self._make_page_snapshot(
            "Page 1",
            fields=[{"role": "textbox", "name": "Name", "ref": "t1"}],
            nav_button={"role": "button", "name": "Next", "ref": "b1"},
        )
        # After clicking Next, the snapshot is identical → loop
        # Sequence: snap(page), snap(page post-fill), snap(page again = loop)
        browser = FakeBrowser(snapshots=[page, page, page])

        def fill_fn(snapshot: dict) -> list[FillResult]:
            return [
                FillResult(field_name="Name", status="success", value_intended="John"),
            ]

        results = handle_multipage(fill_fn, browser=browser)
        # Fill result from page 1 + loop detection failure
        assert len(results) == 2
        assert results[0].status == "success"
        assert results[1].status == "failed"
        assert "loop detected" in results[1].error

    def test_max_pages_limit(self):
        """Stops after max_pages and records a failure."""
        # Each page has a Next button and a different snapshot
        pages = []
        for i in range(5):
            # pre-fill snapshot
            pages.append(self._make_page_snapshot(
                f"Page {i + 1}",
                fields=[{"role": "textbox", "name": f"Field {i}", "ref": f"t{i}"}],
                nav_button={"role": "button", "name": "Next", "ref": f"b{i}"},
            ))
            # post-fill snapshot (same as pre-fill for simplicity)
            pages.append(self._make_page_snapshot(
                f"Page {i + 1}",
                fields=[{"role": "textbox", "name": f"Field {i}", "ref": f"t{i}"}],
                nav_button={"role": "button", "name": "Next", "ref": f"b{i}"},
            ))

        browser = FakeBrowser(snapshots=pages)

        def fill_fn(snapshot: dict) -> list[FillResult]:
            return [
                FillResult(field_name="field", status="success", value_intended="val"),
            ]

        results = handle_multipage(fill_fn, browser=browser, max_pages=3)
        # 3 fill results + 1 max_pages failure
        assert len(results) == 4
        assert results[-1].status == "failed"
        assert "max pages limit" in results[-1].error

    def test_navigation_click_failure(self):
        """Records failure when clicking the navigation button raises."""
        page = self._make_page_snapshot(
            "Page 1",
            fields=[{"role": "textbox", "name": "Name", "ref": "t1"}],
            nav_button={"role": "button", "name": "Next", "ref": "b1"},
        )
        browser = FakeBrowser(
            snapshots=[page, page],
            click_error=RuntimeError("element detached"),
        )

        def fill_fn(snapshot: dict) -> list[FillResult]:
            return [
                FillResult(field_name="Name", status="success", value_intended="John"),
            ]

        results = handle_multipage(fill_fn, browser=browser)
        assert len(results) == 2
        assert results[0].status == "success"
        assert results[1].status == "failed"
        assert "navigation click failed" in results[1].error

    def test_review_button_is_clicked(self):
        """Review buttons are clicked like Next buttons."""
        page1 = self._make_page_snapshot(
            "Page 1",
            fields=[{"role": "textbox", "name": "Name", "ref": "t1"}],
            nav_button={"role": "button", "name": "Review", "ref": "b1"},
        )
        page2 = self._make_page_snapshot(
            "Review Page",
            fields=[],
            nav_button={"role": "button", "name": "Submit", "ref": "b2"},
        )
        browser = FakeBrowser(snapshots=[page1, page1, page2, page2])

        call_count = {"n": 0}

        def fill_fn(snapshot: dict) -> list[FillResult]:
            call_count["n"] += 1
            return [
                FillResult(
                    field_name=f"field_{call_count['n']}",
                    status="success",
                    value_intended="val",
                ),
            ]

        results = handle_multipage(fill_fn, browser=browser)
        # Page 1 fill + page 2 fill + submit marker
        assert len(results) == 3
        assert results[-1].status == "manual_attention"
        assert "b1" in browser.click_calls  # Review was clicked

    def test_empty_fill_results(self):
        """Pages with no fields still work (fill_fn returns empty list)."""
        page = self._make_page_snapshot("Empty Page")
        browser = FakeBrowser(snapshots=[page, page])

        def fill_fn(snapshot: dict) -> list[FillResult]:
            return []

        results = handle_multipage(fill_fn, browser=browser)
        assert results == []

    def test_fill_fn_called_with_snapshot(self):
        """fill_page_fn receives the current page snapshot."""
        page = self._make_page_snapshot(
            "Test Page",
            fields=[{"role": "textbox", "name": "Name", "ref": "t1"}],
        )
        browser = FakeBrowser(snapshots=[page, page])

        received_snapshots: list[dict] = []

        def fill_fn(snapshot: dict) -> list[FillResult]:
            received_snapshots.append(snapshot)
            return []

        handle_multipage(fill_fn, browser=browser)
        assert len(received_snapshots) == 1
        assert received_snapshots[0]["name"] == "Test Page"

    # -- Task 7.1: Additional verification tests --

    def test_multipage_submit_returns_manual_attention(self):
        """Multi-step form ending with submit produces manual_attention.

        Simulates a 2-step flow where page 1 has 'Save and Continue' (next)
        and page 2 has 'Submit Application' (submit). The handler should
        navigate through page 1 and stop at page 2 with manual_attention.

        Validates: Requirements 3.1, 3.6, 3.7
        """
        page1 = self._make_page_snapshot(
            "Step 1 - My Information",
            fields=[{"role": "textbox", "name": "Name", "ref": "t1"}],
            nav_button={"role": "button", "name": "Save and Continue", "ref": "b1"},
        )
        page2 = self._make_page_snapshot(
            "Step 2 - Review",
            fields=[{"role": "textbox", "name": "Summary", "ref": "t2"}],
            nav_button={"role": "button", "name": "Submit Application", "ref": "b2"},
        )
        # Sequence: snap(page1), snap(page1 post-fill), snap(page2), snap(page2 post-fill)
        browser = FakeBrowser(snapshots=[page1, page1, page2, page2])

        call_count = {"n": 0}

        def fill_fn(snapshot: dict) -> list[FillResult]:
            call_count["n"] += 1
            return [
                FillResult(
                    field_name=f"field_{call_count['n']}",
                    status="success",
                    value_intended=f"val_{call_count['n']}",
                ),
            ]

        results = handle_multipage(fill_fn, browser=browser)

        # Page 1 fill + Page 2 fill + submit manual_attention marker
        assert len(results) == 3
        assert results[0].status == "success"
        assert results[1].status == "success"
        assert results[2].status == "manual_attention"
        assert results[2].field_name == "__submit__"
        assert "submit button found" in results[2].error

        # "Save and Continue" was clicked (navigated page 1)
        assert "b1" in browser.click_calls
        # "Submit Application" was NOT clicked (stopped for review)
        assert "b2" not in browser.click_calls

    def test_loop_detection_with_identical_post_navigation_snapshot(self):
        """Loop detection triggers when navigation doesn't change the page.

        Validates: Requirements 6.5
        """
        page = self._make_page_snapshot(
            "Stuck Page",
            fields=[
                {"role": "textbox", "name": "Name", "ref": "t1"},
                {"role": "textbox", "name": "Email", "ref": "t2"},
            ],
            nav_button={"role": "button", "name": "Next", "ref": "b1"},
        )
        # snap(page), snap(page post-fill), snap(page again = identical = loop)
        browser = FakeBrowser(snapshots=[page, page, page])

        def fill_fn(snapshot: dict) -> list[FillResult]:
            return [
                FillResult(field_name="Name", status="success", value_intended="John"),
            ]

        results = handle_multipage(fill_fn, browser=browser)

        # Fill result from page 1 + loop detection failure
        assert len(results) == 2
        assert results[0].status == "success"
        assert results[1].status == "failed"
        assert results[1].field_name == "__navigation__"
        assert "loop detected" in results[1].error
