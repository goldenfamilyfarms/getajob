"""Unit tests for autofill_pw.navigator module.

Tests cover:
- navigate_to_job: success path, timeout handling, general error handling
- find_and_click_apply_button: Easy Apply button, plain Apply button,
  no button found, priority (Easy Apply preferred over Apply),
  nested buttons, non-button elements ignored
- _find_apply_button: internal helper for button discovery
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from autofill_pw.models import FillResult
from autofill_pw.navigator import (
    _find_apply_button,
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
