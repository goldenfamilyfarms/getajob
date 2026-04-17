"""Unit tests for pw_autofill/linkedin.py — analyze_gaps() and detect_account_gate()."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from pw_autofill.config import ApplicantConfig
from pw_autofill.linkedin import FieldInfo, analyze_gaps, detect_account_gate


def _make_config(**overrides) -> ApplicantConfig:
    """Minimal ApplicantConfig for testing."""
    defaults = dict(
        first_name="Jane",
        last_name="Doe",
        email="jane@example.com",
        phone="555-555-5555",
        resume_path="/tmp/resume.pdf",
        custom_answers={},
    )
    defaults.update(overrides)
    return ApplicantConfig(**defaults)


def _field(*, label="", aria_label="", placeholder="", name="", id_="") -> FieldInfo:
    """Shorthand FieldInfo builder."""
    return FieldInfo(tag="input", field_type="text", label=label,
                     aria_label=aria_label, placeholder=placeholder,
                     name=name, id=id_)


class TestAnalyzeGaps:
    """Tests for analyze_gaps()."""

    def test_known_fields_matched(self):
        """Fields matching _KNOWN_FIELD_PATTERNS land in matched list."""
        fields = [_field(label="First Name"), _field(label="Email Address")]
        config = _make_config()
        matched, unmatched, gaps = analyze_gaps(fields, config)
        assert matched == ["First Name", "Email Address"]
        assert unmatched == []
        assert gaps == {}

    def test_unknown_fields_unmatched(self):
        """Fields matching nothing land in unmatched list and gap dict."""
        fields = [_field(label="Favorite Color")]
        config = _make_config()
        matched, unmatched, gaps = analyze_gaps(fields, config)
        assert matched == []
        assert unmatched == ["Favorite Color"]
        assert gaps == {"Favorite Color": 1}

    def test_custom_answers_match(self):
        """Fields matching a custom_answers regex key count as matched."""
        fields = [_field(label="Years of experience with Python")]
        config = _make_config(custom_answers={r"years of experience": "5"})
        matched, unmatched, gaps = analyze_gaps(fields, config)
        assert matched == ["Years of experience with Python"]
        assert unmatched == []

    def test_label_priority_order(self):
        """Best label follows: label > aria_label > placeholder > name > id."""
        # aria_label used when label is empty
        f = _field(aria_label="Phone Number")
        config = _make_config()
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

    def test_empty_field_list(self):
        """Empty input produces empty outputs."""
        config = _make_config()
        matched, unmatched, gaps = analyze_gaps([], config)
        assert matched == []
        assert unmatched == []
        assert gaps == {}

    def test_unlabeled_field(self):
        """Field with no label info at all is unmatched as '<unlabeled>'."""
        fields = [_field()]
        config = _make_config()
        matched, unmatched, gaps = analyze_gaps(fields, config)
        assert unmatched == ["<unlabeled>"]
        assert gaps == {"<unlabeled>": 1}

    def test_gap_frequency_descending(self):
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

    def test_mixed_matched_and_unmatched(self):
        """Mix of known, custom, and unknown fields are partitioned correctly."""
        fields = [
            _field(label="First Name"),       # known
            _field(label="Salary expectation"),  # custom
            _field(label="Blood type"),        # unknown
        ]
        config = _make_config(custom_answers={r"salary": "100000"})
        matched, unmatched, gaps = analyze_gaps(fields, config)
        assert "First Name" in matched
        assert "Salary expectation" in matched
        assert "Blood type" in unmatched
        assert gaps == {"Blood type": 1}


# ---------------------------------------------------------------------------
# detect_account_gate() tests
# ---------------------------------------------------------------------------


class TestDetectAccountGate:
    """Tests for detect_account_gate()."""

    @pytest.mark.asyncio
    @patch("pw_autofill.linkedin.scan_page_fields", new_callable=AsyncMock)
    async def test_gate_detected_with_create_password(self, mock_scan):
        """Registration field 'Create Password' triggers gate detection."""
        mock_scan.return_value = [
            _field(label="Email"),
            _field(label="Create Password"),
        ]
        assert await detect_account_gate(AsyncMock()) is True

    @pytest.mark.asyncio
    @patch("pw_autofill.linkedin.scan_page_fields", new_callable=AsyncMock)
    async def test_gate_detected_with_confirm_password(self, mock_scan):
        """Registration field 'Confirm Password' triggers gate detection."""
        mock_scan.return_value = [
            _field(label="Email"),
            _field(label="Confirm password"),
        ]
        assert await detect_account_gate(AsyncMock()) is True

    @pytest.mark.asyncio
    @patch("pw_autofill.linkedin.scan_page_fields", new_callable=AsyncMock)
    async def test_gate_detected_with_sign_up(self, mock_scan):
        """'Sign Up' field triggers gate detection."""
        mock_scan.return_value = [_field(label="Sign Up")]
        assert await detect_account_gate(AsyncMock()) is True

    @pytest.mark.asyncio
    @patch("pw_autofill.linkedin.scan_page_fields", new_callable=AsyncMock)
    async def test_gate_detected_with_register(self, mock_scan):
        """'Register' field triggers gate detection."""
        mock_scan.return_value = [_field(label="Register")]
        assert await detect_account_gate(AsyncMock()) is True

    @pytest.mark.asyncio
    @patch("pw_autofill.linkedin.scan_page_fields", new_callable=AsyncMock)
    async def test_no_gate_on_application_form(self, mock_scan):
        """Typical application fields (resume, cover letter) → no gate."""
        mock_scan.return_value = [
            _field(label="First Name"),
            _field(label="Email"),
            _field(label="Upload Resume"),
        ]
        assert await detect_account_gate(AsyncMock()) is False

    @pytest.mark.asyncio
    @patch("pw_autofill.linkedin.scan_page_fields", new_callable=AsyncMock)
    async def test_no_gate_when_app_fields_present_with_gate_pattern(self, mock_scan):
        """Gate pattern + resume field → NOT a gate (it's an app form)."""
        mock_scan.return_value = [
            _field(label="Create Password"),
            _field(label="Upload Resume"),
        ]
        assert await detect_account_gate(AsyncMock()) is False

    @pytest.mark.asyncio
    @patch("pw_autofill.linkedin.scan_page_fields", new_callable=AsyncMock)
    async def test_no_gate_on_empty_page(self, mock_scan):
        """No fields at all → no gate."""
        mock_scan.return_value = []
        assert await detect_account_gate(AsyncMock()) is False

    @pytest.mark.asyncio
    @patch("pw_autofill.linkedin.scan_page_fields", new_callable=AsyncMock)
    async def test_no_gate_without_gate_patterns(self, mock_scan):
        """Regular fields without gate patterns → no gate."""
        mock_scan.return_value = [
            _field(label="First Name"),
            _field(label="Last Name"),
            _field(label="Email"),
        ]
        assert await detect_account_gate(AsyncMock()) is False

    @pytest.mark.asyncio
    @patch("pw_autofill.linkedin.scan_page_fields", new_callable=AsyncMock)
    async def test_gate_with_cover_letter_present(self, mock_scan):
        """Gate pattern + cover letter field → NOT a gate."""
        mock_scan.return_value = [
            _field(label="Create Account"),
            _field(label="Cover Letter"),
        ]
        assert await detect_account_gate(AsyncMock()) is False

    @pytest.mark.asyncio
    @patch("pw_autofill.linkedin.scan_page_fields", new_callable=AsyncMock)
    async def test_gate_uses_aria_label_fallback(self, mock_scan):
        """Gate detection works via aria_label when label is empty."""
        mock_scan.return_value = [
            _field(aria_label="Create Password"),
        ]
        assert await detect_account_gate(AsyncMock()) is True
