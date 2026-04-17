"""Tests for gate_detector.py — detect_account_gate() logic.

Validates: Requirements 15.4
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from automation_platform.workflows.linkedin.gate_detector import (
    APPLICATION_FIELD_KEYS,
    GATE_FIELD_PATTERNS,
    detect_account_gate,
)
from automation_platform.workflows.linkedin.linkedin_pipeline import FieldInfo


def _field(**kwargs: str | bool | list[str]) -> FieldInfo:
    """Shortcut to build a FieldInfo with sensible defaults."""
    defaults: dict[str, str | bool | list[str]] = {
        "tag": "input",
        "field_type": "text",
        "label": "",
        "name": "",
        "id": "",
        "placeholder": "",
        "aria_label": "",
        "role": "",
        "required": False,
        "options": [],
    }
    defaults.update(kwargs)
    return FieldInfo(**defaults)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Constants sanity checks
# ---------------------------------------------------------------------------


class TestGateConstants:
    """Verify gate patterns and application field keys are defined."""

    def test_gate_patterns_not_empty(self) -> None:
        assert len(GATE_FIELD_PATTERNS) > 0

    def test_gate_patterns_match_expected_labels(self) -> None:
        expected = ["Create Password", "Confirm Password", "Sign Up", "Register"]
        for label in expected:
            assert any(
                pat.search(label) for pat in GATE_FIELD_PATTERNS
            ), f"No pattern matched {label!r}"

    def test_application_field_keys(self) -> None:
        assert "resume" in APPLICATION_FIELD_KEYS
        assert "cover_letter" in APPLICATION_FIELD_KEYS


# ---------------------------------------------------------------------------
# detect_account_gate() tests
# ---------------------------------------------------------------------------


class TestDetectAccountGate:
    """Tests for detect_account_gate()."""

    @patch(
        "automation_platform.workflows.linkedin.gate_detector.scan_page_fields",
        new_callable=AsyncMock,
    )
    async def test_gate_detected_with_create_password(self, mock_scan: AsyncMock) -> None:
        mock_scan.return_value = [
            _field(label="Email"),
            _field(label="Create Password"),
        ]
        assert await detect_account_gate(AsyncMock()) is True

    @patch(
        "automation_platform.workflows.linkedin.gate_detector.scan_page_fields",
        new_callable=AsyncMock,
    )
    async def test_gate_detected_with_confirm_password(self, mock_scan: AsyncMock) -> None:
        mock_scan.return_value = [
            _field(label="Email"),
            _field(label="Confirm password"),
        ]
        assert await detect_account_gate(AsyncMock()) is True

    @patch(
        "automation_platform.workflows.linkedin.gate_detector.scan_page_fields",
        new_callable=AsyncMock,
    )
    async def test_gate_detected_with_sign_up(self, mock_scan: AsyncMock) -> None:
        mock_scan.return_value = [_field(label="Sign Up")]
        assert await detect_account_gate(AsyncMock()) is True

    @patch(
        "automation_platform.workflows.linkedin.gate_detector.scan_page_fields",
        new_callable=AsyncMock,
    )
    async def test_gate_detected_with_register(self, mock_scan: AsyncMock) -> None:
        mock_scan.return_value = [_field(label="Register")]
        assert await detect_account_gate(AsyncMock()) is True

    @patch(
        "automation_platform.workflows.linkedin.gate_detector.scan_page_fields",
        new_callable=AsyncMock,
    )
    async def test_no_gate_on_application_form(self, mock_scan: AsyncMock) -> None:
        """Typical application fields (resume, cover letter) → no gate."""
        mock_scan.return_value = [
            _field(label="First Name"),
            _field(label="Email"),
            _field(label="Upload Resume"),
        ]
        assert await detect_account_gate(AsyncMock()) is False

    @patch(
        "automation_platform.workflows.linkedin.gate_detector.scan_page_fields",
        new_callable=AsyncMock,
    )
    async def test_no_gate_when_app_fields_present_with_gate_pattern(
        self, mock_scan: AsyncMock
    ) -> None:
        """Gate pattern + resume field → NOT a gate (it's an app form)."""
        mock_scan.return_value = [
            _field(label="Create Password"),
            _field(label="Upload Resume"),
        ]
        assert await detect_account_gate(AsyncMock()) is False

    @patch(
        "automation_platform.workflows.linkedin.gate_detector.scan_page_fields",
        new_callable=AsyncMock,
    )
    async def test_no_gate_on_empty_page(self, mock_scan: AsyncMock) -> None:
        mock_scan.return_value = []
        assert await detect_account_gate(AsyncMock()) is False

    @patch(
        "automation_platform.workflows.linkedin.gate_detector.scan_page_fields",
        new_callable=AsyncMock,
    )
    async def test_no_gate_without_gate_patterns(self, mock_scan: AsyncMock) -> None:
        """Regular fields without gate patterns → no gate."""
        mock_scan.return_value = [
            _field(label="First Name"),
            _field(label="Last Name"),
            _field(label="Email"),
        ]
        assert await detect_account_gate(AsyncMock()) is False

    @patch(
        "automation_platform.workflows.linkedin.gate_detector.scan_page_fields",
        new_callable=AsyncMock,
    )
    async def test_gate_with_cover_letter_present(self, mock_scan: AsyncMock) -> None:
        """Gate pattern + cover letter field → NOT a gate."""
        mock_scan.return_value = [
            _field(label="Create Account"),
            _field(label="Cover Letter"),
        ]
        assert await detect_account_gate(AsyncMock()) is False

    @patch(
        "automation_platform.workflows.linkedin.gate_detector.scan_page_fields",
        new_callable=AsyncMock,
    )
    async def test_gate_uses_aria_label_fallback(self, mock_scan: AsyncMock) -> None:
        """Gate detection works via aria_label when label is empty."""
        mock_scan.return_value = [
            _field(aria_label="Create Password"),
        ]
        assert await detect_account_gate(AsyncMock()) is True

    @patch(
        "automation_platform.workflows.linkedin.gate_detector.scan_page_fields",
        new_callable=AsyncMock,
    )
    async def test_gate_uses_placeholder_fallback(self, mock_scan: AsyncMock) -> None:
        """Gate detection works via placeholder when label and aria_label are empty."""
        mock_scan.return_value = [
            _field(placeholder="Confirm Password"),
        ]
        assert await detect_account_gate(AsyncMock()) is True

    @patch(
        "automation_platform.workflows.linkedin.gate_detector.scan_page_fields",
        new_callable=AsyncMock,
    )
    async def test_unlabeled_fields_ignored(self, mock_scan: AsyncMock) -> None:
        """Fields with no label/aria_label/placeholder/name/id are skipped."""
        mock_scan.return_value = [_field()]
        assert await detect_account_gate(AsyncMock()) is False
