"""Tests for linkedin_pipeline.py — analyze_gaps() logic.

Migrated from tests/test_linkedin_unit.py with updated imports for the
automation_platform package structure.

Validates: Requirements 41.6
"""

from __future__ import annotations

from automation_platform.workflows.linkedin.applicant import ApplicantConfig
from automation_platform.workflows.linkedin.linkedin_pipeline import (
    FieldInfo,
    analyze_gaps,
)


def _make_config(**overrides: object) -> ApplicantConfig:
    """Minimal ApplicantConfig for testing."""
    defaults: dict[str, object] = dict(
        first_name="Jane",
        last_name="Doe",
        email="jane@example.com",
        phone="555-555-5555",
        resume_path="/tmp/resume.pdf",
        custom_answers={},
    )
    defaults.update(overrides)
    return ApplicantConfig(**defaults)  # type: ignore[arg-type]


def _field(
    *,
    label: str = "",
    aria_label: str = "",
    placeholder: str = "",
    name: str = "",
    id_: str = "",
) -> FieldInfo:
    """Shorthand FieldInfo builder.

    Uses ``id_`` to avoid shadowing the builtin, mapped to the dataclass
    ``id`` field.
    """
    return FieldInfo(
        tag="input",
        field_type="text",
        label=label,
        aria_label=aria_label,
        placeholder=placeholder,
        name=name,
        id=id_,
    )


class TestAnalyzeGaps:
    """Tests for analyze_gaps()."""

    def test_known_fields_matched(self) -> None:
        """Fields matching _KNOWN_FIELD_PATTERNS land in matched list."""
        fields = [_field(label="First Name"), _field(label="Email Address")]
        config = _make_config()
        matched, unmatched, gaps = analyze_gaps(fields, config)
        assert matched == ["First Name", "Email Address"]
        assert unmatched == []
        assert gaps == {}

    def test_unknown_fields_unmatched(self) -> None:
        """Fields matching nothing land in unmatched list and gap dict."""
        fields = [_field(label="Favorite Color")]
        config = _make_config()
        matched, unmatched, gaps = analyze_gaps(fields, config)
        assert matched == []
        assert unmatched == ["Favorite Color"]
        assert gaps == {"Favorite Color": 1}

    def test_custom_answers_match(self) -> None:
        """Fields matching a custom_answers regex key count as matched."""
        fields = [_field(label="Years of experience with Python")]
        config = _make_config(custom_answers={r"years of experience": "5"})
        matched, unmatched, gaps = analyze_gaps(fields, config)
        assert matched == ["Years of experience with Python"]
        assert unmatched == []

    def test_label_priority_order(self) -> None:
        """Best label follows: label > aria_label > placeholder > name > id."""
        config = _make_config()

        # aria_label used when label is empty
        f = _field(aria_label="Phone Number")
        matched, _, _ = analyze_gaps([f], config)
        assert matched == ["Phone Number"]

        # placeholder used when label and aria_label are empty
        f2 = _field(placeholder="Enter your email")
        matched2, _, _ = analyze_gaps([f2], config)
        assert matched2 == ["Enter your email"]

        # name used when label, aria_label, placeholder are empty
        f3 = _field(name="first_name")
        matched3, _, _ = analyze_gaps([f3], config)
        assert matched3 == ["first_name"]

        # id used as last resort
        f4 = _field(id_="email")
        matched4, _, _ = analyze_gaps([f4], config)
        assert matched4 == ["email"]

    def test_empty_field_list(self) -> None:
        """Empty input produces empty outputs."""
        config = _make_config()
        matched, unmatched, gaps = analyze_gaps([], config)
        assert matched == []
        assert unmatched == []
        assert gaps == {}

    def test_unlabeled_field(self) -> None:
        """Field with no label info at all is unmatched as '<unlabeled>'."""
        fields = [_field()]
        config = _make_config()
        matched, unmatched, gaps = analyze_gaps(fields, config)
        assert unmatched == ["<unlabeled>"]
        assert gaps == {"<unlabeled>": 1}

    def test_gap_frequency_descending(self) -> None:
        """Gap dict is sorted by frequency descending."""
        fields = [
            _field(label="Favorite Color"),
            _field(label="Favorite Color"),
            _field(label="Favorite Color"),
            _field(label="Zodiac Sign"),
        ]
        config = _make_config()
        _, _, gaps = analyze_gaps(fields, config)
        keys = list(gaps.keys())
        assert keys == ["Favorite Color", "Zodiac Sign"]
        assert gaps["Favorite Color"] == 3
        assert gaps["Zodiac Sign"] == 1

    def test_mixed_matched_and_unmatched(self) -> None:
        """Mix of known, custom, and unknown fields are partitioned correctly."""
        fields = [
            _field(label="First Name"),        # known
            _field(label="Salary expectation"),  # custom
            _field(label="Blood type"),         # unknown
        ]
        config = _make_config(custom_answers={r"salary": "100000"})
        matched, unmatched, gaps = analyze_gaps(fields, config)
        assert "First Name" in matched
        assert "Salary expectation" in matched
        assert "Blood type" in unmatched
        assert gaps == {"Blood type": 1}
