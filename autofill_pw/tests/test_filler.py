"""Unit tests for autofill_pw.filler module.

Tests cover:
- find_best_option: exact match, substring match, no match, case insensitivity
- fill_text_field: success path, error handling, clearing existing content
- fill_dropdown: select_option success, fallback click path, manual_attention
- fill_file_upload: success, missing file, upload verification failure
- fill_field: routing by role, retry on transient failure
- _extract_options_from_snapshot: option extraction from snapshot trees
"""

from __future__ import annotations

from dataclasses import dataclass, field
from unittest.mock import patch

import pytest

from autofill_pw.filler import (
    _extract_options_from_snapshot,
    _find_option_ref,
    fill_dropdown,
    fill_field,
    fill_file_upload,
    fill_text_field,
    find_best_option,
)
from autofill_pw.models import FieldDescriptor, FillResult


# ---------------------------------------------------------------------------
# Fake browser for testing
# ---------------------------------------------------------------------------

@dataclass
class FakeBrowser:
    """Lightweight fake implementing the BrowserOps protocol for tests."""

    click_calls: list[str] = field(default_factory=list)
    type_calls: list[tuple[str, str]] = field(default_factory=list)
    select_option_calls: list[tuple[str, str]] = field(default_factory=list)
    triple_click_calls: list[str] = field(default_factory=list)
    snapshot_return: dict = field(default_factory=dict)
    select_option_error: Exception | None = None
    click_error: Exception | None = None
    type_error: Exception | None = None

    def click(self, ref: str) -> None:
        self.click_calls.append(ref)
        if self.click_error:
            raise self.click_error

    def type(self, ref: str, text: str) -> None:
        self.type_calls.append((ref, text))
        if self.type_error:
            raise self.type_error

    def select_option(self, ref: str, value: str) -> None:
        self.select_option_calls.append((ref, value))
        if self.select_option_error:
            raise self.select_option_error

    def snapshot(self) -> dict:
        return self.snapshot_return

    def triple_click(self, ref: str) -> None:
        self.triple_click_calls.append(ref)


# ---------------------------------------------------------------------------
# find_best_option
# ---------------------------------------------------------------------------

class TestFindBestOption:
    """Tests for find_best_option(target, options)."""

    def test_exact_case_insensitive_match(self):
        assert find_best_option("United States", ["united states", "Canada"]) == "united states"

    def test_exact_match_preferred_over_substring(self):
        """Exact match wins even if a substring match exists earlier."""
        options = ["United States of America", "United States"]
        assert find_best_option("United States", options) == "United States"

    def test_substring_match_when_no_exact(self):
        options = ["United States of America", "Canada", "Mexico"]
        assert find_best_option("United States", options) == "United States of America"

    def test_first_substring_match_returned(self):
        options = ["I love Python programming", "Python is great", "No match"]
        assert find_best_option("Python", options) == "I love Python programming"

    def test_no_match_returns_none(self):
        assert find_best_option("Germany", ["France", "Spain", "Italy"]) is None

    def test_empty_options_returns_none(self):
        assert find_best_option("test", []) is None

    def test_empty_target_returns_none(self):
        assert find_best_option("", ["Option A", "Option B"]) is None

    def test_case_insensitive_substring(self):
        options = ["YES - I am authorized", "NO"]
        assert find_best_option("yes", options) == "YES - I am authorized"

    def test_exact_match_case_variations(self):
        options = ["Yes", "No", "Maybe"]
        assert find_best_option("YES", options) == "Yes"
        assert find_best_option("yes", options) == "Yes"
        assert find_best_option("Yes", options) == "Yes"


# ---------------------------------------------------------------------------
# fill_text_field
# ---------------------------------------------------------------------------

class TestFillTextField:
    """Tests for fill_text_field."""

    def test_success_path(self):
        browser = FakeBrowser()
        result = fill_text_field("e10", "John", browser=browser, field_name="First Name")

        assert result.status == "success"
        assert result.value_intended == "John"
        assert result.value_actual == "John"
        assert result.ref_used == "e10"
        assert result.field_name == "First Name"

    def test_clicks_to_focus(self):
        browser = FakeBrowser()
        fill_text_field("e10", "John", browser=browser)
        assert "e10" in browser.click_calls

    def test_triple_clicks_to_clear(self):
        browser = FakeBrowser()
        fill_text_field("e10", "John", browser=browser)
        assert "e10" in browser.triple_click_calls

    def test_types_value(self):
        browser = FakeBrowser()
        fill_text_field("e10", "John", browser=browser)
        assert ("e10", "John") in browser.type_calls

    def test_operation_order(self):
        """Click → triple_click → type."""
        operations: list[str] = []

        class OrderTracker:
            def click(self, ref: str) -> None:
                operations.append("click")
            def triple_click(self, ref: str) -> None:
                operations.append("triple_click")
            def type(self, ref: str, text: str) -> None:
                operations.append("type")
            def select_option(self, ref: str, value: str) -> None:
                pass
            def snapshot(self) -> dict:
                return {}

        fill_text_field("e1", "test", browser=OrderTracker())
        assert operations == ["click", "triple_click", "type"]

    def test_error_returns_failed_result(self):
        browser = FakeBrowser(type_error=RuntimeError("element detached"))
        result = fill_text_field("e10", "John", browser=browser, field_name="Name")

        assert result.status == "failed"
        assert result.error == "element detached"
        assert result.value_intended == "John"
        assert result.ref_used == "e10"

    def test_click_error_returns_failed(self):
        browser = FakeBrowser(click_error=TimeoutError("timed out"))
        result = fill_text_field("e10", "John", browser=browser)
        assert result.status == "failed"
        assert "timed out" in result.error


# ---------------------------------------------------------------------------
# _extract_options_from_snapshot
# ---------------------------------------------------------------------------

class TestExtractOptionsFromSnapshot:
    """Tests for _extract_options_from_snapshot."""

    def test_extracts_option_roles(self):
        snap = {
            "role": "listbox",
            "name": "Country",
            "ref": "e1",
            "children": [
                {"role": "option", "name": "United States", "ref": "o1"},
                {"role": "option", "name": "Canada", "ref": "o2"},
                {"role": "option", "name": "Mexico", "ref": "o3"},
            ],
        }
        options = _extract_options_from_snapshot(snap)
        assert options == ["United States", "Canada", "Mexico"]

    def test_extracts_menuitem_roles(self):
        snap = {
            "role": "menu",
            "name": "",
            "ref": "m1",
            "children": [
                {"role": "menuitem", "name": "Option A", "ref": "mi1"},
                {"role": "menuitem", "name": "Option B", "ref": "mi2"},
            ],
        }
        options = _extract_options_from_snapshot(snap)
        assert options == ["Option A", "Option B"]

    def test_skips_empty_names(self):
        snap = {
            "role": "listbox",
            "name": "",
            "ref": "e1",
            "children": [
                {"role": "option", "name": "", "ref": "o1"},
                {"role": "option", "name": "Valid", "ref": "o2"},
            ],
        }
        options = _extract_options_from_snapshot(snap)
        assert options == ["Valid"]

    def test_nested_options(self):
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
                        {"role": "option", "name": "Deep", "ref": "o1"},
                    ],
                },
            ],
        }
        options = _extract_options_from_snapshot(snap)
        assert options == ["Deep"]

    def test_empty_snapshot(self):
        assert _extract_options_from_snapshot({}) == []


# ---------------------------------------------------------------------------
# _find_option_ref
# ---------------------------------------------------------------------------

class TestFindOptionRef:
    """Tests for _find_option_ref."""

    def test_finds_matching_option(self):
        snap = {
            "role": "listbox",
            "name": "",
            "ref": "lb1",
            "children": [
                {"role": "option", "name": "Yes", "ref": "o1"},
                {"role": "option", "name": "No", "ref": "o2"},
            ],
        }
        assert _find_option_ref(snap, "Yes") == "o1"
        assert _find_option_ref(snap, "No") == "o2"

    def test_returns_none_when_not_found(self):
        snap = {
            "role": "listbox",
            "name": "",
            "ref": "lb1",
            "children": [
                {"role": "option", "name": "Yes", "ref": "o1"},
            ],
        }
        assert _find_option_ref(snap, "Maybe") is None


# ---------------------------------------------------------------------------
# fill_dropdown
# ---------------------------------------------------------------------------

class TestFillDropdown:
    """Tests for fill_dropdown."""

    def test_select_option_success(self):
        browser = FakeBrowser()
        result = fill_dropdown(
            "e5", "United States", {},
            browser=browser, field_name="Country",
        )
        assert result.status == "success"
        assert result.value_intended == "United States"
        assert ("e5", "United States") in browser.select_option_calls

    def test_fallback_to_click_on_select_option_failure(self):
        """When select_option fails, falls back to click-snapshot-click."""
        opened_snapshot = {
            "role": "listbox",
            "name": "Country",
            "ref": "e5",
            "children": [
                {"role": "option", "name": "United States", "ref": "o1"},
                {"role": "option", "name": "Canada", "ref": "o2"},
            ],
        }
        browser = FakeBrowser(
            select_option_error=RuntimeError("not supported"),
            snapshot_return=opened_snapshot,
        )
        result = fill_dropdown(
            "e5", "United States", {},
            browser=browser, field_name="Country",
        )
        assert result.status == "success"
        assert result.value_actual == "United States"
        # Should have clicked the dropdown to open, then clicked the option
        assert "e5" in browser.click_calls
        assert "o1" in browser.click_calls

    def test_fallback_substring_match(self):
        """Fallback uses substring matching when exact match unavailable."""
        opened_snapshot = {
            "role": "listbox",
            "name": "",
            "ref": "e5",
            "children": [
                {"role": "option", "name": "United States of America", "ref": "o1"},
                {"role": "option", "name": "Canada", "ref": "o2"},
            ],
        }
        browser = FakeBrowser(
            select_option_error=RuntimeError("not supported"),
            snapshot_return=opened_snapshot,
        )
        result = fill_dropdown(
            "e5", "United States", {},
            browser=browser, field_name="Country",
        )
        assert result.status == "success"
        assert result.value_actual == "United States of America"

    def test_manual_attention_when_no_match(self):
        """Returns manual_attention when no option matches."""
        opened_snapshot = {
            "role": "listbox",
            "name": "",
            "ref": "e5",
            "children": [
                {"role": "option", "name": "France", "ref": "o1"},
                {"role": "option", "name": "Germany", "ref": "o2"},
            ],
        }
        browser = FakeBrowser(
            select_option_error=RuntimeError("not supported"),
            snapshot_return=opened_snapshot,
        )
        result = fill_dropdown(
            "e5", "United States", {},
            browser=browser, field_name="Country",
        )
        assert result.status == "manual_attention"
        assert "No matching option found" in result.error
        assert "France" in result.error
        assert "Germany" in result.error

    def test_fallback_error_returns_failed(self):
        """If the fallback click path also fails, returns failed."""
        browser = FakeBrowser(
            select_option_error=RuntimeError("not supported"),
            click_error=TimeoutError("element gone"),
        )
        result = fill_dropdown(
            "e5", "Yes", {},
            browser=browser, field_name="Dropdown",
        )
        assert result.status == "failed"
        assert result.error is not None


# ---------------------------------------------------------------------------
# fill_file_upload
# ---------------------------------------------------------------------------

class TestFillFileUpload:
    """Tests for fill_file_upload."""

    def test_missing_file_returns_failed(self, tmp_path):
        browser = FakeBrowser()
        missing = str(tmp_path / "nonexistent.pdf")
        result = fill_file_upload(
            "e20", missing,
            browser=browser, field_name="Resume",
        )
        assert result.status == "failed"
        assert "resume file not found" in result.error
        assert missing in result.error

    def test_successful_upload(self, tmp_path):
        """File exists, upload succeeds, verification finds filename in snapshot."""
        resume = tmp_path / "resume.pdf"
        resume.write_text("fake pdf content")

        browser = FakeBrowser(
            snapshot_return={
                "role": "document",
                "name": "",
                "ref": "root",
                "children": [
                    {"role": "text", "name": "resume.pdf", "ref": "t1"},
                ],
            }
        )
        result = fill_file_upload(
            "e20", str(resume),
            browser=browser, field_name="Resume",
        )
        assert result.status == "success"
        assert result.value_actual == str(resume)

    def test_upload_verification_failure(self, tmp_path):
        """File exists but filename not found in post-upload snapshot."""
        resume = tmp_path / "resume.pdf"
        resume.write_text("fake pdf content")

        browser = FakeBrowser(
            snapshot_return={
                "role": "document",
                "name": "",
                "ref": "root",
                "children": [],
            }
        )
        result = fill_file_upload(
            "e20", str(resume),
            browser=browser, field_name="Resume",
        )
        assert result.status == "manual_attention"
        assert "manual intervention" in result.error

    def test_upload_exception_returns_failed(self, tmp_path):
        """Exception during upload returns failed."""
        resume = tmp_path / "resume.pdf"
        resume.write_text("fake pdf content")

        browser = FakeBrowser(click_error=RuntimeError("click failed"))
        result = fill_file_upload(
            "e20", str(resume),
            browser=browser, field_name="Resume",
        )
        assert result.status == "failed"
        assert "click failed" in result.error


# ---------------------------------------------------------------------------
# fill_field — routing
# ---------------------------------------------------------------------------

class TestFillFieldRouting:
    """Tests for fill_field routing to the correct fill method."""

    def _make_field(self, role: str, field_type: str = "standard_field") -> FieldDescriptor:
        return FieldDescriptor(
            role=role, name="Test Field", value=None, ref="e1",
            field_type=field_type,
        )

    def test_routes_textbox_to_text_filler(self):
        browser = FakeBrowser()
        field = self._make_field("textbox")
        result = fill_field(field, "hello", browser=browser)
        assert result.status == "success"
        assert ("e1", "hello") in browser.type_calls

    def test_routes_combobox_to_dropdown_filler(self):
        browser = FakeBrowser()
        field = self._make_field("combobox")
        result = fill_field(field, "Option A", browser=browser)
        assert result.status == "success"
        assert ("e1", "Option A") in browser.select_option_calls

    def test_routes_listbox_to_dropdown_filler(self):
        browser = FakeBrowser()
        field = self._make_field("listbox")
        result = fill_field(field, "Option B", browser=browser)
        assert result.status == "success"
        assert ("e1", "Option B") in browser.select_option_calls

    def test_routes_file_role_to_upload_filler(self, tmp_path):
        resume = tmp_path / "resume.pdf"
        resume.write_text("content")
        browser = FakeBrowser(
            snapshot_return={
                "role": "document",
                "name": "resume.pdf",
                "ref": "root",
            }
        )
        field = self._make_field("file", field_type="file_input")
        result = fill_field(field, str(resume), browser=browser)
        assert result.status == "success"

    def test_routes_file_input_field_type_to_upload(self, tmp_path):
        """Even with a non-file role, field_type='file_input' routes to upload."""
        resume = tmp_path / "resume.pdf"
        resume.write_text("content")
        browser = FakeBrowser(
            snapshot_return={
                "role": "document",
                "name": "resume.pdf",
                "ref": "root",
            }
        )
        field = self._make_field("button", field_type="file_input")
        result = fill_field(field, str(resume), browser=browser)
        assert result.status == "success"

    def test_routes_checkbox_to_text_filler(self):
        """Checkbox/radio fall through to text filler (click + type)."""
        browser = FakeBrowser()
        field = self._make_field("checkbox")
        result = fill_field(field, "true", browser=browser)
        assert result.status == "success"


# ---------------------------------------------------------------------------
# fill_field — retry behavior
# ---------------------------------------------------------------------------

class TestFillFieldRetry:
    """Tests for fill_field retry wrapper."""

    def test_retries_on_transient_failure(self):
        """fill_field retries when the underlying fill returns a failed result."""
        call_count = {"n": 0}

        class RetryBrowser:
            def click(self, ref: str) -> None:
                pass
            def triple_click(self, ref: str) -> None:
                pass
            def type(self, ref: str, text: str) -> None:
                call_count["n"] += 1
                if call_count["n"] < 2:
                    raise TimeoutError("transient")
            def select_option(self, ref: str, value: str) -> None:
                pass
            def snapshot(self) -> dict:
                return {}

        field = FieldDescriptor(
            role="textbox", name="Name", value=None, ref="e1",
            field_type="standard_field",
        )
        with patch("autofill_pw.retry.time.sleep"):
            result = fill_field(
                field, "John",
                browser=RetryBrowser(),
                retry_max=3, retry_backoff=0.01,
            )
        assert result.status == "success"

    def test_returns_failed_after_all_retries_exhausted(self):
        """All retries fail — returns a failed FillResult."""
        class AlwaysFailBrowser:
            def click(self, ref: str) -> None:
                pass
            def triple_click(self, ref: str) -> None:
                pass
            def type(self, ref: str, text: str) -> None:
                raise TimeoutError("always fails")
            def select_option(self, ref: str, value: str) -> None:
                pass
            def snapshot(self) -> dict:
                return {}

        field = FieldDescriptor(
            role="textbox", name="Name", value=None, ref="e1",
            field_type="standard_field",
        )
        with patch("autofill_pw.retry.time.sleep"):
            result = fill_field(
                field, "John",
                browser=AlwaysFailBrowser(),
                retry_max=3, retry_backoff=0.01,
            )
        assert result.status == "failed"
        assert result.attempts == 3

    def test_no_retry_on_non_failed_status(self):
        """manual_attention results are not retried."""
        browser = FakeBrowser(
            select_option_error=RuntimeError("not supported"),
            snapshot_return={
                "role": "listbox",
                "name": "",
                "ref": "e1",
                "children": [
                    {"role": "option", "name": "Only Option", "ref": "o1"},
                ],
            },
        )
        field = FieldDescriptor(
            role="combobox", name="Dropdown", value=None, ref="e1",
            field_type="standard_field",
        )
        # "No Match" won't match "Only Option" exactly but will substring match
        # Use something that truly won't match
        result = fill_field(
            field, "ZZZZZ_NO_MATCH",
            browser=browser,
            retry_max=3, retry_backoff=0.01,
        )
        assert result.status == "manual_attention"
