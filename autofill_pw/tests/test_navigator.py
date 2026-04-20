"""Unit tests for autofill_pw.navigator module.

Tests cover:
- navigate_to_job: success path, timeout handling, general error handling
- find_and_click_apply_button: Easy Apply button, plain Apply button,
  no button found, priority (Easy Apply preferred over Apply),
  nested buttons, non-button elements ignored, external apply indicators
- _find_apply_button: internal helper for button discovery
- detect_apply_type: classification of apply button types
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import pytest

from autofill_pw.models import FillResult
from autofill_pw.navigator import (
    _find_apply_button,
    detect_apply_type,
    find_and_click_apply_button,
    navigate_to_job,
)


# ---------------------------------------------------------------------------
# Fake browser for testing
# ---------------------------------------------------------------------------

@dataclass
class FakeNavigatorBrowser:
    """Lightweight fake implementing the NavigatorBrowserOps protocol."""

    navigate_calls: list[str] = field(default_factory=list)
    click_calls: list[str] = field(default_factory=list)
    snapshot_return: dict = field(default_factory=dict)
    navigate_error: Exception | None = None
    click_error: Exception | None = None
    # Support returning different snapshots on successive calls
    snapshot_sequence: list[dict] | None = None
    _snapshot_index: int = 0

    def navigate(self, url: str) -> None:
        self.navigate_calls.append(url)
        if self.navigate_error:
            raise self.navigate_error

    def click(self, ref: str) -> None:
        self.click_calls.append(ref)
        if self.click_error:
            raise self.click_error

    def snapshot(self) -> dict:
        if self.snapshot_sequence:
            idx = min(self._snapshot_index, len(self.snapshot_sequence) - 1)
            self._snapshot_index += 1
            return self.snapshot_sequence[idx]
        return self.snapshot_return


# ---------------------------------------------------------------------------
# navigate_to_job
# ---------------------------------------------------------------------------

class TestNavigateToJob:
    """Tests for navigate_to_job."""

    def test_success_returns_snapshot(self):
        snap = {"role": "document", "name": "Job Page", "ref": "root"}
        browser = FakeNavigatorBrowser(snapshot_return=snap)

        result = navigate_to_job(
            "https://www.linkedin.com/jobs/view/123/",
            browser=browser,
        )

        assert result == snap
        assert "https://www.linkedin.com/jobs/view/123/" in browser.navigate_calls

    def test_calls_navigate_then_snapshot(self):
        operations: list[str] = []

        class OrderTracker:
            def navigate(self, url: str) -> None:
                operations.append("navigate")
            def click(self, ref: str) -> None:
                pass
            def snapshot(self) -> dict:
                operations.append("snapshot")
                return {}

        navigate_to_job("https://example.com/job/1", browser=OrderTracker())
        assert operations == ["navigate", "snapshot"]

    def test_timeout_returns_failed_fill_result(self):
        browser = FakeNavigatorBrowser(
            navigate_error=TimeoutError("page load exceeded 30s"),
        )

        result = navigate_to_job(
            "https://www.linkedin.com/jobs/view/456/",
            browser=browser,
        )

        assert isinstance(result, FillResult)
        assert result.status == "failed"
        assert result.error == "page load timeout"
        assert result.field_name == "__navigation__"
        assert result.value_intended == "https://www.linkedin.com/jobs/view/456/"

    def test_general_error_returns_failed_fill_result(self):
        browser = FakeNavigatorBrowser(
            navigate_error=RuntimeError("connection refused"),
        )

        result = navigate_to_job(
            "https://www.linkedin.com/jobs/view/789/",
            browser=browser,
        )

        assert isinstance(result, FillResult)
        assert result.status == "failed"
        assert "connection refused" in result.error

    def test_snapshot_error_returns_failed_fill_result(self):
        """If navigate succeeds but snapshot fails, still returns failed."""

        class SnapshotFails:
            def navigate(self, url: str) -> None:
                pass
            def click(self, ref: str) -> None:
                pass
            def snapshot(self) -> dict:
                raise RuntimeError("snapshot failed")

        result = navigate_to_job("https://example.com/job/1", browser=SnapshotFails())

        assert isinstance(result, FillResult)
        assert result.status == "failed"
        assert "snapshot failed" in result.error


# ---------------------------------------------------------------------------
# _find_apply_button (internal helper)
# ---------------------------------------------------------------------------

class TestFindApplyButton:
    """Tests for _find_apply_button."""

    def test_finds_easy_apply_button(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Easy Apply", "ref": "b1"},
            ],
        }
        ref, name = _find_apply_button(snap)
        assert ref == "b1"
        assert name == "Easy Apply"

    def test_finds_plain_apply_button(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Apply", "ref": "b2"},
            ],
        }
        ref, name = _find_apply_button(snap)
        assert ref == "b2"
        assert name == "Apply"

    def test_easy_apply_preferred_over_apply(self):
        """When both Easy Apply and Apply exist, Easy Apply wins."""
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Apply", "ref": "b1"},
                {"role": "button", "name": "Easy Apply", "ref": "b2"},
            ],
        }
        ref, name = _find_apply_button(snap)
        assert ref == "b2"
        assert name == "Easy Apply"

    def test_case_insensitive_matching(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "EASY APPLY", "ref": "b1"},
            ],
        }
        ref, name = _find_apply_button(snap)
        assert ref == "b1"

    def test_no_apply_button_returns_none(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Save", "ref": "b1"},
                {"role": "button", "name": "Share", "ref": "b2"},
            ],
        }
        ref, name = _find_apply_button(snap)
        assert ref is None
        assert name is None

    def test_empty_snapshot_returns_none(self):
        ref, name = _find_apply_button({})
        assert ref is None
        assert name is None

    def test_finds_nested_apply_button(self):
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
                            "role": "region",
                            "name": "",
                            "ref": "r1",
                            "children": [
                                {"role": "button", "name": "Easy Apply", "ref": "b3"},
                            ],
                        },
                    ],
                },
            ],
        }
        ref, name = _find_apply_button(snap)
        assert ref == "b3"

    def test_link_role_also_matched(self):
        """Apply buttons can also have role 'link'."""
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "link", "name": "Apply", "ref": "l1"},
            ],
        }
        ref, name = _find_apply_button(snap)
        assert ref == "l1"

    def test_ignores_non_button_roles(self):
        """Elements with 'apply' in name but non-button roles are ignored."""
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "textbox", "name": "Apply here", "ref": "t1"},
                {"role": "heading", "name": "Apply Now", "ref": "h1"},
            ],
        }
        ref, name = _find_apply_button(snap)
        assert ref is None

    def test_button_without_ref_ignored(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Easy Apply", "ref": ""},
            ],
        }
        ref, name = _find_apply_button(snap)
        assert ref is None

    def test_button_without_name_ignored(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "", "ref": "b1"},
            ],
        }
        ref, name = _find_apply_button(snap)
        assert ref is None

    def test_apply_now_variant(self):
        """'Apply Now' contains 'apply' and should match."""
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Apply Now", "ref": "b1"},
            ],
        }
        ref, name = _find_apply_button(snap)
        assert ref == "b1"
        assert name == "Apply Now"


# ---------------------------------------------------------------------------
# find_and_click_apply_button
# ---------------------------------------------------------------------------

class TestFindAndClickApplyButton:
    """Tests for find_and_click_apply_button."""

    def test_clicks_apply_button_and_returns_new_snapshot(self):
        initial_snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Easy Apply", "ref": "b1"},
            ],
        }
        form_snap = {
            "role": "dialog",
            "name": "Application Form",
            "ref": "form1",
            "children": [
                {"role": "textbox", "name": "First Name", "ref": "t1"},
            ],
        }
        browser = FakeNavigatorBrowser(snapshot_return=form_snap)

        result = find_and_click_apply_button(initial_snap, browser=browser)

        assert result == form_snap
        assert "b1" in browser.click_calls

    def test_returns_none_when_no_apply_button(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Save", "ref": "b1"},
            ],
        }
        browser = FakeNavigatorBrowser()

        result = find_and_click_apply_button(snap, browser=browser)

        assert result is None
        assert len(browser.click_calls) == 0

    def test_returns_none_for_empty_snapshot(self):
        browser = FakeNavigatorBrowser()
        result = find_and_click_apply_button({}, browser=browser)
        assert result is None

    def test_prefers_easy_apply_over_apply(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Apply", "ref": "b1"},
                {"role": "button", "name": "Easy Apply", "ref": "b2"},
            ],
        }
        form_snap = {"role": "dialog", "name": "Form", "ref": "f1"}
        browser = FakeNavigatorBrowser(snapshot_return=form_snap)

        find_and_click_apply_button(snap, browser=browser)

        # Should click Easy Apply (b2), not plain Apply (b1)
        assert "b2" in browser.click_calls
        assert "b1" not in browser.click_calls

    def test_click_then_snapshot_order(self):
        """After finding the button, clicks it then takes a snapshot."""
        operations: list[str] = []

        class OrderTracker:
            def navigate(self, url: str) -> None:
                pass
            def click(self, ref: str) -> None:
                operations.append(f"click:{ref}")
            def snapshot(self) -> dict:
                operations.append("snapshot")
                return {}

        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Apply", "ref": "b1"},
            ],
        }
        find_and_click_apply_button(snap, browser=OrderTracker())
        assert operations == ["click:b1", "snapshot"]

    def test_handles_deeply_nested_button(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {
                    "role": "main",
                    "name": "",
                    "ref": "m1",
                    "children": [
                        {
                            "role": "section",
                            "name": "",
                            "ref": "s1",
                            "children": [
                                {"role": "button", "name": "Easy Apply", "ref": "deep_b"},
                            ],
                        },
                    ],
                },
            ],
        }
        form_snap = {"role": "dialog", "name": "Form", "ref": "f1"}
        browser = FakeNavigatorBrowser(snapshot_return=form_snap)

        result = find_and_click_apply_button(snap, browser=browser)

        assert result == form_snap
        assert "deep_b" in browser.click_calls


# ---------------------------------------------------------------------------
# External apply indicator detection (Requirement 9.1)
# ---------------------------------------------------------------------------

class TestExternalApplyDetection:
    """Tests for external apply indicator detection in _find_apply_button."""

    def test_detects_external_apply_on_company_website(self):
        """External button with 'on company website' (no 'apply') is detected."""
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "link", "name": "Continue on company website", "ref": "ext1"},
            ],
        }
        ref, name = _find_apply_button(snap)
        assert ref == "ext1"
        assert name == "Continue on company website"

    def test_detects_external_apply_on_company_link(self):
        """Link with 'on company' indicator is detected."""
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "link", "name": "View on company site", "ref": "ext2"},
            ],
        }
        ref, name = _find_apply_button(snap)
        assert ref == "ext2"

    def test_apply_on_company_website_matches_apply_keyword(self):
        """'Apply on company website' contains 'apply' so matches apply keyword."""
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Apply on company website", "ref": "b1"},
            ],
        }
        ref, name = _find_apply_button(snap)
        assert ref == "b1"
        assert name == "Apply on company website"


# ---------------------------------------------------------------------------
# Priority ordering: Easy Apply > Apply > external (Requirement 9.2)
# ---------------------------------------------------------------------------

class TestApplyButtonPriority:
    """Tests for apply button priority ordering."""

    def test_easy_apply_over_external(self):
        """Easy Apply has higher priority than external apply."""
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "link", "name": "Continue on company website", "ref": "ext1"},
                {"role": "button", "name": "Easy Apply", "ref": "ea1"},
            ],
        }
        ref, name = _find_apply_button(snap)
        assert ref == "ea1"
        assert name == "Easy Apply"

    def test_apply_over_external(self):
        """Plain Apply has higher priority than external apply."""
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "link", "name": "Continue on company website", "ref": "ext1"},
                {"role": "button", "name": "Apply", "ref": "a1"},
            ],
        }
        ref, name = _find_apply_button(snap)
        assert ref == "a1"
        assert name == "Apply"

    def test_easy_apply_over_apply_over_external(self):
        """All three types present: Easy Apply > Apply > external."""
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "link", "name": "Continue on company website", "ref": "ext1"},
                {"role": "button", "name": "Apply", "ref": "a1"},
                {"role": "button", "name": "Easy Apply", "ref": "ea1"},
            ],
        }
        ref, name = _find_apply_button(snap)
        assert ref == "ea1"
        assert name == "Easy Apply"

    def test_external_selected_when_only_option(self):
        """External apply is selected when it's the only option."""
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Save", "ref": "s1"},
                {"role": "link", "name": "Continue on company website", "ref": "ext1"},
            ],
        }
        ref, name = _find_apply_button(snap)
        assert ref == "ext1"


# ---------------------------------------------------------------------------
# detect_apply_type (Requirement 9.3)
# ---------------------------------------------------------------------------

class TestDetectApplyType:
    """Tests for detect_apply_type classification."""

    def test_returns_easy_apply_for_easy_apply_button(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Easy Apply", "ref": "b1"},
            ],
        }
        assert detect_apply_type(snap) == "easy_apply"

    def test_returns_external_for_apply_on_company_website(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Apply on company website", "ref": "b1"},
            ],
        }
        assert detect_apply_type(snap) == "external"

    def test_returns_none_when_no_apply_button(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Save", "ref": "b1"},
                {"role": "button", "name": "Share", "ref": "b2"},
            ],
        }
        assert detect_apply_type(snap) == "none"

    def test_returns_none_for_empty_snapshot(self):
        assert detect_apply_type({}) == "none"

    def test_easy_apply_takes_precedence_over_external(self):
        """When both Easy Apply and external are present, easy_apply wins."""
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Apply on company website", "ref": "b1"},
                {"role": "button", "name": "Easy Apply", "ref": "b2"},
            ],
        }
        assert detect_apply_type(snap) == "easy_apply"

    def test_case_insensitive_easy_apply(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "EASY APPLY", "ref": "b1"},
            ],
        }
        assert detect_apply_type(snap) == "easy_apply"

    def test_returns_exactly_one_of_three_values(self):
        """detect_apply_type always returns one of the three valid values."""
        valid_values = {"easy_apply", "external", "none"}
        snapshots = [
            {"role": "document", "name": "", "ref": "root", "children": [
                {"role": "button", "name": "Easy Apply", "ref": "b1"},
            ]},
            {"role": "document", "name": "", "ref": "root", "children": [
                {"role": "button", "name": "Apply on company website", "ref": "b1"},
            ]},
            {"role": "document", "name": "", "ref": "root", "children": [
                {"role": "button", "name": "Save", "ref": "b1"},
            ]},
            {},
        ]
        for snap in snapshots:
            result = detect_apply_type(snap)
            assert result in valid_values, f"Got unexpected value: {result}"

    def test_nested_easy_apply_detected(self):
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {
                    "role": "main",
                    "name": "",
                    "ref": "m1",
                    "children": [
                        {"role": "button", "name": "Easy Apply", "ref": "b1"},
                    ],
                },
            ],
        }
        assert detect_apply_type(snap) == "easy_apply"

    def test_ignores_non_button_roles(self):
        """Non-button/link roles with apply text are ignored."""
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "heading", "name": "Easy Apply", "ref": "h1"},
                {"role": "textbox", "name": "Apply", "ref": "t1"},
            ],
        }
        assert detect_apply_type(snap) == "none"

    def test_link_role_detected(self):
        """Links with apply text are detected."""
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "link", "name": "Apply on company website", "ref": "l1"},
            ],
        }
        assert detect_apply_type(snap) == "external"


# ---------------------------------------------------------------------------
# Unrecognized button patterns return None with warning (Requirement 9.4)
# ---------------------------------------------------------------------------

class TestUnrecognizedButtonPatterns:
    """Tests for unrecognized button patterns returning None with warning."""

    def test_unrecognized_buttons_return_none(self):
        """Buttons without apply-related names return None."""
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Submit Interest", "ref": "b1"},
                {"role": "button", "name": "Request Info", "ref": "b2"},
                {"role": "link", "name": "Learn More", "ref": "l1"},
            ],
        }
        browser = FakeNavigatorBrowser()
        result = find_and_click_apply_button(snap, browser=browser)
        assert result is None

    def test_warning_logged_when_no_apply_button(self, caplog):
        """A warning is logged when no apply button is found."""
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Submit Interest", "ref": "b1"},
            ],
        }
        browser = FakeNavigatorBrowser()

        with caplog.at_level(logging.WARNING, logger="autofill_pw.navigator"):
            result = find_and_click_apply_button(snap, browser=browser)

        assert result is None
        assert any(
            "No apply button found" in record.message
            for record in caplog.records
        ), "Expected warning about no apply button found"

    def test_warning_logged_for_empty_snapshot(self, caplog):
        """A warning is logged for an empty snapshot with no buttons."""
        browser = FakeNavigatorBrowser()

        with caplog.at_level(logging.WARNING, logger="autofill_pw.navigator"):
            result = find_and_click_apply_button({}, browser=browser)

        assert result is None
        assert any(
            "No apply button found" in record.message
            for record in caplog.records
        )

    def test_no_warning_when_apply_button_found(self, caplog):
        """No warning is logged when an apply button is successfully found."""
        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Easy Apply", "ref": "b1"},
            ],
        }
        browser = FakeNavigatorBrowser(snapshot_return={"role": "dialog"})

        with caplog.at_level(logging.WARNING, logger="autofill_pw.navigator"):
            result = find_and_click_apply_button(snap, browser=browser)

        assert result is not None
        warning_records = [
            r for r in caplog.records
            if r.levelno >= logging.WARNING and "No apply button" in r.message
        ]
        assert len(warning_records) == 0
