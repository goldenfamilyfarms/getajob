"""Unit tests for autofill_pw.scanner module.

Tests cover:
- classify_field: EEOC detection, standard keyword detection, custom fallback
- scan_form: snapshot traversal, field extraction, categorisation,
  empty snapshot handling, nested trees, file input detection
- FieldInventory construction
"""

from __future__ import annotations

import logging

import pytest

from autofill_pw.models import FieldDescriptor
from autofill_pw.scanner import (
    EEOC_PATTERNS,
    INTERACTIVE_ROLES,
    FieldInventory,
    classify_field,
    scan_form,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _node(
    role: str = "textbox",
    name: str = "",
    value: str | None = None,
    ref: str = "e1",
    children: list | None = None,
) -> dict:
    """Build a minimal accessibility snapshot node."""
    node: dict = {"role": role, "name": name, "ref": ref}
    if value is not None:
        node["value"] = value
    if children is not None:
        node["children"] = children
    return node


def _snapshot(*children: dict) -> dict:
    """Wrap child nodes in a root snapshot node."""
    return _node(role="document", name="", ref="root", children=list(children))


# ---------------------------------------------------------------------------
# classify_field
# ---------------------------------------------------------------------------

class TestClassifyField:
    """Tests for classify_field(name) -> str."""

    @pytest.mark.parametrize("pattern", EEOC_PATTERNS)
    def test_eeoc_patterns_detected(self, pattern: str):
        """Each EEOC keyword in the label triggers eeoc_field."""
        assert classify_field(f"Please select your {pattern}") == "eeoc_field"

    @pytest.mark.parametrize("pattern", EEOC_PATTERNS)
    def test_eeoc_case_insensitive(self, pattern: str):
        """EEOC detection is case-insensitive."""
        assert classify_field(pattern.upper()) == "eeoc_field"
        assert classify_field(pattern.capitalize()) == "eeoc_field"

    def test_eeoc_mixed_case_in_sentence(self):
        assert classify_field("What is your Gender Identity?") == "eeoc_field"

    @pytest.mark.parametrize(
        "label",
        [
            "First Name",
            "last name",
            "Email Address",
            "Phone Number",
            "City",
            "State",
            "Province",
            "Zip Code",
            "Postal Code",
            "Address Line 1",
            "Country",
            "LinkedIn Profile",
        ],
    )
    def test_standard_keywords_detected(self, label: str):
        """Standard field keywords produce standard_field."""
        assert classify_field(label) == "standard_field"

    def test_standard_case_insensitive(self):
        assert classify_field("FIRST NAME") == "standard_field"
        assert classify_field("email") == "standard_field"

    def test_custom_question_fallback(self):
        """Labels without EEOC or standard keywords are custom_question."""
        assert classify_field("How many years of experience?") == "custom_question"
        assert classify_field("Salary expectations") == "custom_question"

    def test_empty_label(self):
        """An empty label falls through to custom_question."""
        assert classify_field("") == "custom_question"

    def test_eeoc_takes_priority_over_standard(self):
        """If a label contains both EEOC and standard keywords, EEOC wins."""
        # "race" is EEOC, "country" is standard
        assert classify_field("Country of Race Origin") == "eeoc_field"

    def test_classify_never_returns_file_input(self):
        """classify_field never returns file_input (that's role-based)."""
        assert classify_field("Upload your resume file") != "file_input"


# ---------------------------------------------------------------------------
# scan_form — basic extraction
# ---------------------------------------------------------------------------

class TestScanFormExtraction:
    """Tests for scan_form extracting FieldDescriptors from snapshots."""

    def test_single_textbox(self):
        snap = _snapshot(_node(role="textbox", name="First Name", ref="e10"))
        inv = scan_form(snap)

        assert len(inv.standard_fields) == 1
        fd = inv.standard_fields[0]
        assert fd.role == "textbox"
        assert fd.name == "First Name"
        assert fd.ref == "e10"
        assert fd.field_type == "standard_field"

    def test_multiple_roles_extracted(self):
        snap = _snapshot(
            _node(role="textbox", name="First Name", ref="e1"),
            _node(role="combobox", name="Country", ref="e2"),
            _node(role="checkbox", name="I agree", ref="e3"),
            _node(role="radio", name="Yes", ref="e4"),
            _node(role="listbox", name="State", ref="e5"),
        )
        inv = scan_form(snap)
        total = (
            len(inv.standard_fields)
            + len(inv.custom_questions)
            + len(inv.eeoc_fields)
            + len(inv.file_inputs)
        )
        assert total == 5

    def test_value_captured(self):
        snap = _snapshot(
            _node(role="textbox", name="Email", value="a@b.com", ref="e1")
        )
        inv = scan_form(snap)
        assert inv.standard_fields[0].value == "a@b.com"

    def test_value_none_when_absent(self):
        snap = _snapshot(_node(role="textbox", name="Email", ref="e1"))
        inv = scan_form(snap)
        assert inv.standard_fields[0].value is None

    def test_non_interactive_roles_ignored(self):
        """Roles like 'heading', 'paragraph', 'link' are not extracted."""
        snap = _snapshot(
            _node(role="heading", name="Application Form", ref="h1"),
            _node(role="paragraph", name="Fill out below", ref="p1"),
            _node(role="link", name="Privacy Policy", ref="l1"),
            _node(role="textbox", name="First Name", ref="e1"),
        )
        inv = scan_form(snap)
        total = (
            len(inv.standard_fields)
            + len(inv.custom_questions)
            + len(inv.eeoc_fields)
            + len(inv.file_inputs)
        )
        assert total == 1


# ---------------------------------------------------------------------------
# scan_form — classification / categorisation
# ---------------------------------------------------------------------------

class TestScanFormClassification:
    """Tests for scan_form correctly categorising fields."""

    def test_eeoc_field_categorised(self):
        snap = _snapshot(
            _node(role="combobox", name="Gender Identity", ref="e1"),
            _node(role="combobox", name="Race / Ethnicity", ref="e2"),
        )
        inv = scan_form(snap)
        assert len(inv.eeoc_fields) == 2
        assert len(inv.standard_fields) == 0

    def test_standard_field_categorised(self):
        snap = _snapshot(
            _node(role="textbox", name="First Name", ref="e1"),
            _node(role="textbox", name="Email Address", ref="e2"),
        )
        inv = scan_form(snap)
        assert len(inv.standard_fields) == 2

    def test_custom_question_categorised(self):
        snap = _snapshot(
            _node(role="textbox", name="Years of experience with Python", ref="e1"),
        )
        inv = scan_form(snap)
        assert len(inv.custom_questions) == 1

    def test_file_input_categorised(self):
        snap = _snapshot(
            _node(role="file", name="Resume", ref="e1"),
        )
        inv = scan_form(snap)
        assert len(inv.file_inputs) == 1
        assert inv.file_inputs[0].field_type == "file_input"

    def test_mixed_form(self):
        """A realistic form with a mix of field types."""
        snap = _snapshot(
            _node(role="textbox", name="First Name", ref="e1"),
            _node(role="textbox", name="Last Name", ref="e2"),
            _node(role="textbox", name="Email", ref="e3"),
            _node(role="combobox", name="Gender", ref="e4"),
            _node(role="textbox", name="Why do you want this job?", ref="e5"),
            _node(role="file", name="Upload Resume", ref="e6"),
        )
        inv = scan_form(snap)
        assert len(inv.standard_fields) == 3  # first name, last name, email
        assert len(inv.eeoc_fields) == 1  # gender
        assert len(inv.custom_questions) == 1  # why do you want
        assert len(inv.file_inputs) == 1  # file upload


# ---------------------------------------------------------------------------
# scan_form — nested tree traversal
# ---------------------------------------------------------------------------

class TestScanFormNested:
    """Tests for scan_form traversing nested snapshot trees."""

    def test_deeply_nested_fields(self):
        snap = _node(
            role="document",
            name="",
            ref="root",
            children=[
                _node(
                    role="group",
                    name="Personal Info",
                    ref="g1",
                    children=[
                        _node(role="textbox", name="First Name", ref="e1"),
                        _node(
                            role="group",
                            name="Contact",
                            ref="g2",
                            children=[
                                _node(role="textbox", name="Email", ref="e2"),
                            ],
                        ),
                    ],
                ),
            ],
        )
        inv = scan_form(snap)
        assert len(inv.standard_fields) == 2

    def test_sibling_groups(self):
        snap = _node(
            role="document",
            name="",
            ref="root",
            children=[
                _node(
                    role="group",
                    name="Section A",
                    ref="g1",
                    children=[
                        _node(role="textbox", name="Phone", ref="e1"),
                    ],
                ),
                _node(
                    role="group",
                    name="Section B",
                    ref="g2",
                    children=[
                        _node(role="combobox", name="Veteran Status", ref="e2"),
                    ],
                ),
            ],
        )
        inv = scan_form(snap)
        assert len(inv.standard_fields) == 1  # phone
        assert len(inv.eeoc_fields) == 1  # veteran


# ---------------------------------------------------------------------------
# scan_form — empty / edge cases
# ---------------------------------------------------------------------------

class TestScanFormEdgeCases:
    """Tests for scan_form edge cases."""

    def test_empty_snapshot_returns_empty_inventory(self):
        inv = scan_form(_snapshot())
        assert inv.standard_fields == []
        assert inv.custom_questions == []
        assert inv.eeoc_fields == []
        assert inv.file_inputs == []

    def test_empty_snapshot_logs_warning(self, caplog):
        with caplog.at_level(logging.WARNING, logger="autofill_pw.scanner"):
            scan_form(_snapshot())
        assert "No interactive form elements found" in caplog.text

    def test_no_interactive_elements_logs_warning(self, caplog):
        snap = _snapshot(
            _node(role="heading", name="Title", ref="h1"),
            _node(role="paragraph", name="Description", ref="p1"),
        )
        with caplog.at_level(logging.WARNING, logger="autofill_pw.scanner"):
            scan_form(snap)
        assert "No interactive form elements found" in caplog.text

    def test_snapshot_with_no_children_key(self):
        """A root node without 'children' should not crash."""
        inv = scan_form({"role": "document", "name": "", "ref": "root"})
        assert inv.standard_fields == []

    def test_snapshot_with_empty_children(self):
        inv = scan_form(
            {"role": "document", "name": "", "ref": "root", "children": []}
        )
        assert inv.standard_fields == []


# ---------------------------------------------------------------------------
# scan_form — file input detection
# ---------------------------------------------------------------------------

class TestFileInputDetection:
    """Tests for file input detection via role-based heuristics."""

    def test_role_file(self):
        snap = _snapshot(_node(role="file", name="Resume", ref="e1"))
        inv = scan_form(snap)
        assert len(inv.file_inputs) == 1

    def test_role_fileinput(self):
        snap = _snapshot(_node(role="fileinput", name="Resume", ref="e1"))
        inv = scan_form(snap)
        assert len(inv.file_inputs) == 1

    def test_button_with_upload_name(self):
        snap = _snapshot(
            _node(role="button", name="Upload Resume", ref="e1")
        )
        inv = scan_form(snap)
        assert len(inv.file_inputs) == 1

    def test_button_with_attach_name(self):
        snap = _snapshot(
            _node(role="button", name="Attach File", ref="e1")
        )
        inv = scan_form(snap)
        assert len(inv.file_inputs) == 1

    def test_button_without_upload_name_not_file(self):
        """A regular button should not be classified as file input."""
        snap = _snapshot(
            _node(role="button", name="Submit Application", ref="e1")
        )
        inv = scan_form(snap)
        assert len(inv.file_inputs) == 0


# ---------------------------------------------------------------------------
# FieldInventory dataclass
# ---------------------------------------------------------------------------

class TestFieldInventory:
    """Tests for the FieldInventory dataclass."""

    def test_default_empty_lists(self):
        inv = FieldInventory()
        assert inv.standard_fields == []
        assert inv.custom_questions == []
        assert inv.eeoc_fields == []
        assert inv.file_inputs == []

    def test_populated_inventory(self):
        fd1 = FieldDescriptor(
            role="textbox", name="Name", value=None, ref="e1",
            field_type="standard_field",
        )
        fd2 = FieldDescriptor(
            role="combobox", name="Gender", value=None, ref="e2",
            field_type="eeoc_field",
        )
        inv = FieldInventory(
            standard_fields=[fd1],
            eeoc_fields=[fd2],
        )
        assert len(inv.standard_fields) == 1
        assert len(inv.eeoc_fields) == 1
