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
    _is_workday_dropdown,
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
        assert classify_field("What programming language do you prefer?") == "custom_question"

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


# ---------------------------------------------------------------------------
# Helpers — Workday-specific node builders
# ---------------------------------------------------------------------------

def _workday_button(
    name: str = "Country",
    ref: str = "wb1",
    haspopup: str = "listbox",
    automation_id: str | None = None,
    children: list | None = None,
) -> dict:
    """Build a Workday-style button dropdown node with attributes."""
    node: dict = {"role": "button", "name": name, "ref": ref}
    attrs: dict = {}
    if haspopup:
        attrs["aria-haspopup"] = haspopup
    if automation_id:
        attrs["data-automation-id"] = automation_id
    if attrs:
        node["attributes"] = attrs
    if children is not None:
        node["children"] = children
    return node


def _beecatcher_node(ref: str = "bee1") -> dict:
    """Build a Workday honeypot (beecatcher) button node."""
    return _workday_button(
        name="",
        ref=ref,
        haspopup="listbox",
        automation_id="beecatcher",
    )


# ---------------------------------------------------------------------------
# _is_workday_dropdown — unit tests
# ---------------------------------------------------------------------------

class TestIsWorkdayDropdown:
    """Tests for _is_workday_dropdown detection logic."""

    def test_button_with_haspopup_listbox_detected(self):
        """A button with aria-haspopup='listbox' is a Workday dropdown."""
        node = _workday_button(name="Country", haspopup="listbox")
        assert _is_workday_dropdown(node) is True

    def test_button_without_haspopup_not_detected(self):
        """A plain button without aria-haspopup is not a Workday dropdown."""
        node = {"role": "button", "name": "Submit", "ref": "b1"}
        assert _is_workday_dropdown(node) is False

    def test_non_button_role_not_detected(self):
        """Nodes with non-button roles are never Workday dropdowns."""
        node = {"role": "textbox", "name": "Name", "ref": "t1",
                "attributes": {"aria-haspopup": "listbox"}}
        assert _is_workday_dropdown(node) is False

    def test_beecatcher_excluded(self):
        """The beecatcher honeypot button is not a Workday dropdown."""
        node = _beecatcher_node()
        assert _is_workday_dropdown(node) is False

    def test_button_with_automation_id_detected(self):
        """A button with a data-automation-id (non-beecatcher) is detected."""
        node = _workday_button(
            name="State",
            haspopup="",
            automation_id="stateDropdown",
        )
        assert _is_workday_dropdown(node) is True

    def test_button_with_click_filter_automation_id_not_detected(self):
        """click_filter automation-id buttons are not Workday dropdowns."""
        node = _workday_button(
            name="",
            haspopup="",
            automation_id="click_filter",
        )
        assert _is_workday_dropdown(node) is False

    def test_haspopup_dialog_not_detected(self):
        """aria-haspopup='dialog' is not a listbox dropdown."""
        node = _workday_button(name="Help", haspopup="dialog")
        # haspopup is not "listbox", and no automation_id, so not detected
        assert _is_workday_dropdown(node) is False

    def test_haspopup_as_top_level_key(self):
        """Some snapshots put haspopup as a top-level key instead of in attributes."""
        node = {"role": "button", "name": "Country", "ref": "b1",
                "haspopup": "listbox"}
        assert _is_workday_dropdown(node) is True


# ---------------------------------------------------------------------------
# scan_form — Workday button dropdown integration
# ---------------------------------------------------------------------------

class TestScanFormWorkdayDropdowns:
    """Tests for scan_form handling Workday button dropdowns."""

    def test_workday_dropdown_appears_as_combobox(self):
        """Workday button dropdowns are classified as combobox fields."""
        snap = _snapshot(
            _workday_button(name="Country", ref="wb1"),
        )
        inv = scan_form(snap)
        total = (
            len(inv.standard_fields)
            + len(inv.custom_questions)
            + len(inv.eeoc_fields)
            + len(inv.file_inputs)
        )
        assert total == 1
        # Country is a standard field keyword
        assert len(inv.standard_fields) == 1
        fd = inv.standard_fields[0]
        assert fd.role == "combobox"
        assert fd.name == "Country"

    def test_beecatcher_excluded_from_inventory(self):
        """Honeypot beecatcher nodes are excluded from the FieldInventory."""
        snap = _snapshot(
            _workday_button(name="Country", ref="wb1"),
            _beecatcher_node(ref="bee1"),
        )
        inv = scan_form(snap)
        total = (
            len(inv.standard_fields)
            + len(inv.custom_questions)
            + len(inv.eeoc_fields)
            + len(inv.file_inputs)
        )
        # Only the Country dropdown should appear, not the beecatcher
        assert total == 1
        assert inv.standard_fields[0].name == "Country"

    def test_multiple_workday_dropdowns(self):
        """Multiple Workday dropdowns are all detected."""
        snap = _snapshot(
            _workday_button(name="Country", ref="wb1"),
            _workday_button(name="State", ref="wb2"),
            _workday_button(name="Gender", ref="wb3"),
        )
        inv = scan_form(snap)
        total = (
            len(inv.standard_fields)
            + len(inv.custom_questions)
            + len(inv.eeoc_fields)
            + len(inv.file_inputs)
        )
        assert total == 3
        # Country and State are standard, Gender is EEOC
        assert len(inv.standard_fields) == 2
        assert len(inv.eeoc_fields) == 1

    def test_workday_dropdown_mixed_with_native_fields(self):
        """Workday dropdowns coexist with native interactive fields."""
        snap = _snapshot(
            _node(role="textbox", name="First Name", ref="e1"),
            _workday_button(name="Country", ref="wb1"),
            _node(role="textbox", name="Email", ref="e2"),
            _beecatcher_node(ref="bee1"),
        )
        inv = scan_form(snap)
        total = (
            len(inv.standard_fields)
            + len(inv.custom_questions)
            + len(inv.eeoc_fields)
            + len(inv.file_inputs)
        )
        # First Name, Email, Country — beecatcher excluded
        assert total == 3
        assert len(inv.standard_fields) == 3

    def test_beecatcher_only_snapshot(self):
        """A snapshot with only a beecatcher produces an empty inventory."""
        snap = _snapshot(_beecatcher_node())
        inv = scan_form(snap)
        total = (
            len(inv.standard_fields)
            + len(inv.custom_questions)
            + len(inv.eeoc_fields)
            + len(inv.file_inputs)
        )
        assert total == 0

    def test_nested_workday_dropdown(self):
        """Workday dropdowns nested inside groups are detected."""
        snap = _node(
            role="document",
            name="",
            ref="root",
            children=[
                _node(
                    role="group",
                    name="Location",
                    ref="g1",
                    children=[
                        _workday_button(name="Country", ref="wb1"),
                        _workday_button(name="State", ref="wb2"),
                    ],
                ),
            ],
        )
        inv = scan_form(snap)
        assert len(inv.standard_fields) == 2


# ---------------------------------------------------------------------------
# Workday Step 4–6 Snapshot Tests
# ---------------------------------------------------------------------------

# Realistic Workday step snapshots for steps 4 (Voluntary Disclosures),
# 5 (Self Identify), and 6 (Review).

def _workday_step4_snapshot() -> dict:
    """Workday Step 4: Voluntary Disclosures.

    Typical EEOC fields: veteran status, disability status.
    """
    return _node(
        role="document",
        name="Voluntary Disclosures",
        ref="root",
        children=[
            _node(role="heading", name="Voluntary Disclosures", ref="h1"),
            _node(
                role="group",
                name="Veteran Status",
                ref="g1",
                children=[
                    _workday_button(
                        name="Are you a veteran?",
                        ref="wd_vet",
                        automation_id="veteranStatus",
                    ),
                ],
            ),
            _node(
                role="group",
                name="Disability Status",
                ref="g2",
                children=[
                    _workday_button(
                        name="Do you have a disability?",
                        ref="wd_dis",
                        automation_id="disabilityStatus",
                    ),
                ],
            ),
            # Honeypot field that should be excluded
            _beecatcher_node(ref="bee_step4"),
            _node(role="button", name="Save and Continue", ref="nav_next"),
        ],
    )


def _workday_step5_snapshot() -> dict:
    """Workday Step 5: Self Identify.

    Typical fields: gender, ethnicity, veteran self-identification.
    """
    return _node(
        role="document",
        name="Self Identify",
        ref="root",
        children=[
            _node(role="heading", name="Self Identify", ref="h1"),
            _node(
                role="group",
                name="Gender",
                ref="g1",
                children=[
                    _workday_button(
                        name="Gender",
                        ref="wd_gender",
                        automation_id="genderDropdown",
                    ),
                ],
            ),
            _node(
                role="group",
                name="Ethnicity",
                ref="g2",
                children=[
                    _workday_button(
                        name="Ethnicity",
                        ref="wd_eth",
                        automation_id="ethnicityDropdown",
                    ),
                ],
            ),
            _node(
                role="group",
                name="Veteran Self-Identification",
                ref="g3",
                children=[
                    _workday_button(
                        name="Veteran Status",
                        ref="wd_vet_self",
                        automation_id="veteranSelfId",
                    ),
                ],
            ),
            # Honeypot
            _beecatcher_node(ref="bee_step5"),
            _node(role="button", name="Save and Continue", ref="nav_next"),
        ],
    )


def _workday_step6_snapshot() -> dict:
    """Workday Step 6: Review.

    Typically has a submit button and summary/review text.
    May have a few editable fields or confirmation checkboxes.
    """
    return _node(
        role="document",
        name="Review",
        ref="root",
        children=[
            _node(role="heading", name="Review and Submit", ref="h1"),
            _node(role="paragraph", name="Please review your application", ref="p1"),
            _node(
                role="group",
                name="Certification",
                ref="g1",
                children=[
                    _node(
                        role="checkbox",
                        name="I certify that the information provided is accurate",
                        ref="wd_cert",
                    ),
                ],
            ),
            # Honeypot
            _beecatcher_node(ref="bee_step6"),
            _node(role="button", name="Submit", ref="nav_submit"),
        ],
    )


class TestWorkdayStep4VoluntaryDisclosures:
    """Tests for Workday Step 4 (Voluntary Disclosures) field scanning."""

    def test_step4_extracts_eeoc_fields(self):
        """Step 4 veteran and disability dropdowns are classified as EEOC."""
        snap = _workday_step4_snapshot()
        inv = scan_form(snap)
        assert len(inv.eeoc_fields) == 2
        names = {fd.name for fd in inv.eeoc_fields}
        assert "Are you a veteran?" in names
        assert "Do you have a disability?" in names

    def test_step4_dropdowns_are_combobox(self):
        """Step 4 Workday dropdowns appear with role='combobox'."""
        snap = _workday_step4_snapshot()
        inv = scan_form(snap)
        for fd in inv.eeoc_fields:
            assert fd.role == "combobox"

    def test_step4_beecatcher_excluded(self):
        """Step 4 honeypot is excluded from inventory."""
        snap = _workday_step4_snapshot()
        inv = scan_form(snap)
        all_refs = [
            fd.ref
            for fd in (
                inv.standard_fields
                + inv.custom_questions
                + inv.eeoc_fields
                + inv.file_inputs
            )
        ]
        assert "bee_step4" not in all_refs

    def test_step4_total_field_count(self):
        """Step 4 has exactly 2 interactive fields (excluding nav buttons and honeypot)."""
        snap = _workday_step4_snapshot()
        inv = scan_form(snap)
        total = (
            len(inv.standard_fields)
            + len(inv.custom_questions)
            + len(inv.eeoc_fields)
            + len(inv.file_inputs)
        )
        assert total == 2


class TestWorkdayStep5SelfIdentify:
    """Tests for Workday Step 5 (Self Identify) field scanning."""

    def test_step5_extracts_eeoc_fields(self):
        """Step 5 gender, ethnicity, and veteran fields are EEOC."""
        snap = _workday_step5_snapshot()
        inv = scan_form(snap)
        assert len(inv.eeoc_fields) == 3
        names = {fd.name for fd in inv.eeoc_fields}
        assert "Gender" in names
        assert "Ethnicity" in names
        assert "Veteran Status" in names

    def test_step5_dropdowns_are_combobox(self):
        """Step 5 Workday dropdowns appear with role='combobox'."""
        snap = _workday_step5_snapshot()
        inv = scan_form(snap)
        for fd in inv.eeoc_fields:
            assert fd.role == "combobox"

    def test_step5_beecatcher_excluded(self):
        """Step 5 honeypot is excluded from inventory."""
        snap = _workday_step5_snapshot()
        inv = scan_form(snap)
        all_refs = [
            fd.ref
            for fd in (
                inv.standard_fields
                + inv.custom_questions
                + inv.eeoc_fields
                + inv.file_inputs
            )
        ]
        assert "bee_step5" not in all_refs

    def test_step5_total_field_count(self):
        """Step 5 has exactly 3 interactive fields."""
        snap = _workday_step5_snapshot()
        inv = scan_form(snap)
        total = (
            len(inv.standard_fields)
            + len(inv.custom_questions)
            + len(inv.eeoc_fields)
            + len(inv.file_inputs)
        )
        assert total == 3


class TestWorkdayStep6Review:
    """Tests for Workday Step 6 (Review) field scanning."""

    def test_step6_extracts_certification_checkbox(self):
        """Step 6 has a certification checkbox as a custom question."""
        snap = _workday_step6_snapshot()
        inv = scan_form(snap)
        # The checkbox label doesn't match EEOC or standard keywords
        assert len(inv.custom_questions) == 1
        assert "certify" in inv.custom_questions[0].name.lower()

    def test_step6_checkbox_role_preserved(self):
        """Step 6 certification checkbox retains its checkbox role."""
        snap = _workday_step6_snapshot()
        inv = scan_form(snap)
        assert inv.custom_questions[0].role == "checkbox"

    def test_step6_beecatcher_excluded(self):
        """Step 6 honeypot is excluded from inventory."""
        snap = _workday_step6_snapshot()
        inv = scan_form(snap)
        all_refs = [
            fd.ref
            for fd in (
                inv.standard_fields
                + inv.custom_questions
                + inv.eeoc_fields
                + inv.file_inputs
            )
        ]
        assert "bee_step6" not in all_refs

    def test_step6_total_field_count(self):
        """Step 6 has exactly 1 interactive field (the certification checkbox)."""
        snap = _workday_step6_snapshot()
        inv = scan_form(snap)
        total = (
            len(inv.standard_fields)
            + len(inv.custom_questions)
            + len(inv.eeoc_fields)
            + len(inv.file_inputs)
        )
        assert total == 1

    def test_step6_non_interactive_elements_excluded(self):
        """Step 6 heading, paragraph, and submit button are not in inventory."""
        snap = _workday_step6_snapshot()
        inv = scan_form(snap)
        all_names = [
            fd.name
            for fd in (
                inv.standard_fields
                + inv.custom_questions
                + inv.eeoc_fields
                + inv.file_inputs
            )
        ]
        assert "Review and Submit" not in all_names
        assert "Please review your application" not in all_names
        # Submit button is not in INTERACTIVE_ROLES and not a Workday dropdown
        assert "Submit" not in all_names
