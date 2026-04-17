"""Unit tests for autofill_pw.prompt module.

Tests cover:
- prompt_for_field: prompt format, non-empty input returns string,
  empty input returns None
- build_regex_pattern: escapes special regex characters, replaces
  whitespace with '.*', resulting pattern matches the original label
"""

from __future__ import annotations

import re
from unittest.mock import patch

import pytest

from autofill_pw.models import FieldDescriptor
from autofill_pw.prompt import build_regex_pattern, prompt_for_field


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_field(
    name: str,
    field_type: str = "custom_question",
    role: str = "textbox",
) -> FieldDescriptor:
    """Return a FieldDescriptor with the given *name* and *field_type*."""
    return FieldDescriptor(
        role=role,
        name=name,
        value=None,
        ref="e1",
        field_type=field_type,
    )


# ---------------------------------------------------------------------------
# prompt_for_field
# ---------------------------------------------------------------------------

class TestPromptForField:
    def test_displays_correct_format(self):
        """The prompt string should follow [job_title] (field_type) label: """
        field = _make_field("Years of experience", field_type="custom_question")
        with patch("builtins.input", return_value="5") as mock_input:
            prompt_for_field(field, "Software Engineer")
            mock_input.assert_called_once_with(
                "[Software Engineer] (custom_question) Years of experience: "
            )

    def test_returns_user_input(self):
        """Non-empty input is returned as-is."""
        field = _make_field("Salary expectation")
        with patch("builtins.input", return_value="$150,000"):
            result = prompt_for_field(field, "Data Analyst")
        assert result == "$150,000"

    def test_empty_input_returns_none(self):
        """Pressing Enter without typing returns None (skip)."""
        field = _make_field("Preferred pronouns")
        with patch("builtins.input", return_value=""):
            result = prompt_for_field(field, "PM Role")
        assert result is None

    def test_whitespace_only_input_is_not_none(self):
        """Input with only whitespace is still a non-empty string."""
        field = _make_field("Notes")
        with patch("builtins.input", return_value="  "):
            result = prompt_for_field(field, "Any Job")
        assert result == "  "

    def test_uses_field_name_attribute(self):
        """The prompt uses field.name for the label text."""
        field = _make_field("How did you hear about us?", field_type="standard_field")
        with patch("builtins.input", return_value="LinkedIn") as mock_input:
            prompt_for_field(field, "Tester")
            mock_input.assert_called_once_with(
                "[Tester] (standard_field) How did you hear about us?: "
            )

    def test_uses_field_type_attribute(self):
        """The prompt includes the field_type in parentheses."""
        field = _make_field("Resume", field_type="file_input")
        with patch("builtins.input", return_value="skip") as mock_input:
            prompt_for_field(field, "Engineer")
            mock_input.assert_called_once_with(
                "[Engineer] (file_input) Resume: "
            )


# ---------------------------------------------------------------------------
# build_regex_pattern
# ---------------------------------------------------------------------------

class TestBuildRegexPattern:
    def test_simple_label(self):
        """A simple label with spaces becomes a pattern with '.*' separators."""
        pattern = build_regex_pattern("First Name")
        assert ".*" in pattern
        assert re.search(pattern, "First Name", re.IGNORECASE)

    def test_matches_original_label(self):
        """The pattern must match the original label."""
        label = "Are you authorized to work?"
        pattern = build_regex_pattern(label)
        assert re.search(pattern, label, re.IGNORECASE)

    def test_escapes_special_regex_characters(self):
        """Special regex chars like ?, (, ), . are escaped."""
        label = "Salary (USD)?"
        pattern = build_regex_pattern(label)
        # The pattern should match the original label
        assert re.search(pattern, label, re.IGNORECASE)
        # The raw parens and question mark should be escaped
        assert "(" not in pattern.replace("\\(", "")
        assert ")" not in pattern.replace("\\)", "")

    def test_whitespace_replaced_with_dotstar(self):
        """Whitespace sequences become '.*' in the pattern."""
        label = "Years of   experience"
        pattern = build_regex_pattern(label)
        assert ".*" in pattern
        # Should still match the original
        assert re.search(pattern, label, re.IGNORECASE)

    def test_no_whitespace_label(self):
        """A label with no whitespace should still work."""
        label = "Email"
        pattern = build_regex_pattern(label)
        assert re.search(pattern, label, re.IGNORECASE)

    def test_case_insensitive_match(self):
        """The pattern should match case-insensitively."""
        label = "Work Authorization"
        pattern = build_regex_pattern(label)
        assert re.search(pattern, "work authorization", re.IGNORECASE)
        assert re.search(pattern, "WORK AUTHORIZATION", re.IGNORECASE)

    def test_special_chars_dot(self):
        """Dots in the label should be escaped so they don't match any char."""
        label = "e.g. salary"
        pattern = build_regex_pattern(label)
        assert re.search(pattern, label, re.IGNORECASE)
        # The escaped dot should NOT match an arbitrary character
        assert not re.search(pattern, "exg salary", re.IGNORECASE) or \
            re.search(pattern, "exg salary", re.IGNORECASE) is None

    def test_label_with_multiple_spaces(self):
        """Multiple consecutive spaces should collapse into a single '.*'."""
        label = "First    Name"
        pattern = build_regex_pattern(label)
        assert re.search(pattern, "First    Name", re.IGNORECASE)
        assert re.search(pattern, "First Name", re.IGNORECASE)

    def test_label_with_tabs(self):
        """Tab characters should also be replaced with '.*'."""
        label = "First\tName"
        pattern = build_regex_pattern(label)
        assert re.search(pattern, "First\tName", re.IGNORECASE)
        assert re.search(pattern, "First Name", re.IGNORECASE)

    def test_pattern_is_valid_regex(self):
        """The output should always be a valid regex pattern."""
        labels = [
            "What is your salary expectation?",
            "Do you have a visa (H1B)?",
            "Rate: $50/hr",
            "Name [First, Last]",
            "Experience (years): 5+",
        ]
        for label in labels:
            pattern = build_regex_pattern(label)
            # Should not raise
            compiled = re.compile(pattern, re.IGNORECASE)
            assert compiled.search(label)
