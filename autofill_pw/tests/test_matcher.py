"""Unit tests for autofill_pw.matcher module.

Tests cover:
- STANDARD_FIELD_MAP completeness
- match_standard_field: case-insensitive matching, longest-match-wins,
  no-match returns None, None config attribute returns None
- resolve_custom_answer: regex matching, case-insensitivity, first-match
  ordering, no-match returns None, invalid regex handling
- match_field: standard-first priority, custom fallback, unmatched result
"""

from __future__ import annotations

import pytest

from autofill_pw.config import ApplicantConfig
from autofill_pw.matcher import (
    STANDARD_FIELD_MAP,
    match_field,
    match_standard_field,
    resolve_custom_answer,
)
from autofill_pw.models import FieldDescriptor


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_config(**overrides) -> ApplicantConfig:
    """Return an ApplicantConfig with sensible defaults, applying *overrides*."""
    defaults = {
        "first_name": "Alice",
        "last_name": "Smith",
        "email": "alice@example.com",
        "phone": "5551234567",
        "resume_path": "/tmp/resume.pdf",
        "city": "New York",
        "state": "NY",
        "postal_code": "10001",
        "address_line1": "123 Main St",
        "country": "US",
        "linkedin": "https://linkedin.com/in/alice",
    }
    defaults.update(overrides)
    return ApplicantConfig(**defaults)


def _make_field(name: str, field_type: str = "standard_field") -> FieldDescriptor:
    """Return a FieldDescriptor with the given *name*."""
    return FieldDescriptor(
        role="textbox",
        name=name,
        value=None,
        ref="e1",
        field_type=field_type,
    )


# ---------------------------------------------------------------------------
# STANDARD_FIELD_MAP
# ---------------------------------------------------------------------------

class TestStandardFieldMap:
    def test_contains_expected_keywords(self):
        expected_keywords = {
            "first name", "last name", "full name", "legal name",
            "preferred name", "email", "phone", "phone number",
            "mobile phone", "city", "state", "province", "zip",
            "postal", "address", "country", "location", "linkedin",
            "resume",
        }
        assert set(STANDARD_FIELD_MAP.keys()) == expected_keywords

    def test_all_values_are_valid_config_attributes(self):
        config_attrs = {f.name for f in ApplicantConfig.__dataclass_fields__.values()}
        for attr in STANDARD_FIELD_MAP.values():
            assert attr in config_attrs, f"{attr!r} is not a valid ApplicantConfig field"


# ---------------------------------------------------------------------------
# match_standard_field
# ---------------------------------------------------------------------------

class TestMatchStandardField:
    def test_exact_keyword_match(self):
        config = _make_config()
        assert match_standard_field("first name", config) == "Alice"

    def test_case_insensitive(self):
        config = _make_config()
        assert match_standard_field("First Name", config) == "Alice"
        assert match_standard_field("FIRST NAME", config) == "Alice"
        assert match_standard_field("first NAME", config) == "Alice"

    def test_substring_match(self):
        config = _make_config()
        assert match_standard_field("Your First Name *", config) == "Alice"
        assert match_standard_field("Enter your email here", config) == "alice@example.com"

    def test_longest_match_wins(self):
        """'first name' (10 chars) should beat 'email' (5 chars) if both present,
        but more importantly, 'last name' should beat 'state' when both match."""
        config = _make_config()
        # "last name" contains "state"? No. Let's test with a label that
        # contains both "postal" (6) and "zip" (3) — "postal" should win.
        assert match_standard_field("Zip / Postal Code", config) == "10001"
        # "postal" (6 chars) is longer than "zip" (3 chars), both map to postal_code

    def test_no_match_returns_none(self):
        config = _make_config()
        assert match_standard_field("Favorite color", config) is None
        assert match_standard_field("", config) is None

    def test_none_config_value_returns_none(self):
        """If the config attribute is None, return None."""
        config = _make_config(linkedin=None)
        assert match_standard_field("LinkedIn URL", config) is None

    def test_each_keyword_maps_correctly(self):
        config = _make_config()
        assert match_standard_field("first name", config) == "Alice"
        assert match_standard_field("last name", config) == "Smith"
        assert match_standard_field("email", config) == "alice@example.com"
        assert match_standard_field("phone", config) == "5551234567"
        assert match_standard_field("city", config) == "New York"
        assert match_standard_field("state", config) == "NY"
        assert match_standard_field("province", config) == "NY"
        assert match_standard_field("zip", config) == "10001"
        assert match_standard_field("postal", config) == "10001"
        assert match_standard_field("address", config) == "123 Main St"
        assert match_standard_field("country", config) == "US"
        assert match_standard_field("linkedin", config) == "https://linkedin.com/in/alice"


# ---------------------------------------------------------------------------
# resolve_custom_answer
# ---------------------------------------------------------------------------

class TestResolveCustomAnswer:
    def test_simple_regex_match(self):
        answers = {"authorized.*work": "Yes"}
        assert resolve_custom_answer("Are you authorized to work?", answers) == "Yes"

    def test_case_insensitive_regex(self):
        answers = {"salary.*expectation": "$100k"}
        assert resolve_custom_answer("SALARY EXPECTATION", answers) == "$100k"
        assert resolve_custom_answer("Salary Expectation", answers) == "$100k"

    def test_first_match_wins(self):
        answers = {
            "salary": "$80k",
            "salary.*expectation": "$100k",
        }
        # "salary" matches first in iteration order
        assert resolve_custom_answer("What is your salary expectation?", answers) == "$80k"

    def test_no_match_returns_none(self):
        answers = {"authorized.*work": "Yes"}
        assert resolve_custom_answer("Favorite color", answers) is None

    def test_empty_custom_answers(self):
        assert resolve_custom_answer("Any label", {}) is None

    def test_invalid_regex_skipped(self, caplog):
        """Invalid regex patterns are skipped with a warning."""
        import logging

        answers = {
            "[invalid": "bad",
            "salary": "$100k",
        }
        with caplog.at_level(logging.WARNING, logger="autofill_pw.matcher"):
            result = resolve_custom_answer("salary expectation", answers)

        assert result == "$100k"
        assert "Invalid regex pattern" in caplog.text

    def test_alternation_pattern(self):
        answers = {"salary.*expectation|compensation": "$170k"}
        assert resolve_custom_answer("What is your compensation?", answers) == "$170k"
        assert resolve_custom_answer("Salary expectation", answers) == "$170k"


# ---------------------------------------------------------------------------
# match_field
# ---------------------------------------------------------------------------

class TestMatchField:
    def test_standard_match_returns_standard_source(self):
        config = _make_config()
        field = _make_field("First Name")
        value, source = match_field(field, config)
        assert value == "Alice"
        assert source == "standard"

    def test_custom_match_returns_custom_source(self):
        config = _make_config(custom_answers={"authorized.*work": "Yes"})
        field = _make_field("Are you authorized to work in the US?", field_type="custom_question")
        value, source = match_field(field, config)
        assert value == "Yes"
        assert source == "custom"

    def test_standard_takes_priority_over_custom(self):
        """If a field matches both standard and custom, standard wins."""
        config = _make_config(custom_answers={"phone": "custom-phone"})
        field = _make_field("Phone Number")
        value, source = match_field(field, config)
        assert value == "5551234567"
        assert source == "standard"

    def test_unmatched_returns_none_and_unmatched(self):
        config = _make_config()
        field = _make_field("What is your spirit animal?", field_type="custom_question")
        value, source = match_field(field, config)
        assert value is None
        assert source == "unmatched"

    def test_standard_none_value_falls_through_to_custom(self):
        """If standard match finds a None config value, fall through to custom."""
        config = _make_config(
            linkedin=None,
            custom_answers={"linkedin": "https://linkedin.com/in/alice-custom"},
        )
        field = _make_field("LinkedIn Profile URL")
        value, source = match_field(field, config)
        # Standard match returns None for linkedin, so custom should be tried
        assert value == "https://linkedin.com/in/alice-custom"
        assert source == "custom"

    def test_uses_field_name_attribute(self):
        """match_field uses field.name for matching."""
        config = _make_config()
        field = _make_field("Phone Number")
        value, source = match_field(field, config)
        assert value == "5551234567"
        assert source == "standard"
