"""Tests for the status mapper module.

Covers all 8 known mappings and the default fallback.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from automation_platform.core.status_mapper import STATUS_TO_STAGE, map_status_to_stage


class TestKnownMappings:
    """Test each known status-to-stage mapping."""

    @pytest.mark.parametrize("status,expected_stage", [
        ("direct_apply_completed", "applied"),
        ("direct_apply_failed", "saved"),
        ("sign_in_required", "saved"),
        ("account_creation_required", "saved"),
        ("no_apply_button", "saved"),
        ("timeout", "saved"),
        ("pending", "saved"),
        ("unknown", "saved"),
    ])
    def test_known_status_maps_correctly(self, status, expected_stage):
        assert map_status_to_stage(status) == expected_stage


class TestDefaultFallback:
    """Test unrecognized statuses default to 'saved'."""

    @given(st.text().filter(lambda s: s not in STATUS_TO_STAGE))
    @settings(max_examples=100)
    def test_unrecognized_status_defaults_to_saved(self, status):
        assert map_status_to_stage(status) == "saved"

    def test_empty_string_defaults_to_saved(self):
        assert map_status_to_stage("") == "saved"

    def test_random_string_defaults_to_saved(self):
        assert map_status_to_stage("completely_made_up_status") == "saved"
