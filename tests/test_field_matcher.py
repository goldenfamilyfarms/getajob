"""Tests for the shared field matcher module."""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from automation_platform.core.field_matcher import (
    STANDARD_FIELD_MAP,
    match_field,
    match_standard_field,
    resolve_custom_answer,
)
from automation_platform.core.shared_models import ApplicantConfig, FieldDescriptor


class TestStandardFieldMatching:
    """Test standard keyword-based field matching."""

    def test_first_name_match(self):
        config = ApplicantConfig(first_name="John", last_name="Doe", email="j@d.com", phone="123", resume_path="r.pdf")
        assert match_standard_field("First Name", config) == "John"

    def test_case_insensitive(self):
        config = ApplicantConfig(first_name="John", last_name="Doe", email="j@d.com", phone="123", resume_path="r.pdf")
        assert match_standard_field("FIRST NAME", config) == "John"

    def test_longest_match_wins(self):
        config = ApplicantConfig(first_name="John", last_name="Doe", email="j@d.com", phone="123", resume_path="r.pdf")
        # "first name" (10 chars) should win over shorter matches
        result = match_standard_field("Enter your first name here", config)
        assert result == "John"

    def test_no_match_returns_none(self):
        config = ApplicantConfig(first_name="John", last_name="Doe", email="j@d.com", phone="123", resume_path="r.pdf")
        assert match_standard_field("favorite color", config) is None


class TestCustomAnswerResolution:
    """Test regex-based custom answer matching."""

    def test_regex_match(self):
        answers = {"authorized.*work": "Yes", "visa.*sponsor": "No"}
        assert resolve_custom_answer("Are you authorized to work?", answers) == "Yes"

    def test_no_match_returns_none(self):
        answers = {"authorized.*work": "Yes"}
        assert resolve_custom_answer("What is your name?", answers) is None

    def test_case_insensitive_regex(self):
        answers = {"AUTHORIZED.*WORK": "Yes"}
        assert resolve_custom_answer("authorized to work", answers) == "Yes"


class TestMatchFieldFallback:
    """Test the full match_field fallback chain."""

    def test_standard_match_returns_standard_source(self):
        config = ApplicantConfig(first_name="John", last_name="Doe", email="j@d.com", phone="123", resume_path="r.pdf")
        field = FieldDescriptor(role="textbox", name="First Name", value=None, ref="ref1", field_type="standard_field")
        value, source = match_field(field, config)
        assert value == "John"
        assert source == "standard"

    def test_custom_match_returns_custom_source(self):
        config = ApplicantConfig(
            first_name="John", last_name="Doe", email="j@d.com", phone="123", resume_path="r.pdf",
            custom_answers={"salary": "$100k"},
        )
        field = FieldDescriptor(role="textbox", name="Expected salary", value=None, ref="ref2", field_type="custom_question")
        value, source = match_field(field, config)
        assert value == "$100k"
        assert source == "custom"

    def test_no_match_returns_unmatched(self):
        config = ApplicantConfig(first_name="John", last_name="Doe", email="j@d.com", phone="123", resume_path="r.pdf")
        field = FieldDescriptor(role="textbox", name="Favorite dinosaur", value=None, ref="ref3", field_type="custom_question")
        value, source = match_field(field, config)
        assert value is None
        assert source == "unmatched"
