"""Tests for the shared models layer.

Covers ApplicantConfig, FillResult, FillReport, and config loader.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from automation_platform.core.shared_models import (
    ApplicantConfig,
    FillReport,
    FillResult,
    REQUIRED_FIELDS,
    VALID_STATUSES,
    deserialize_config,
    load_config,
    serialize_config,
)


class TestApplicantConfigRoundTrip:
    """Test serialization round-trip for ApplicantConfig."""

    @given(
        first_name=st.text(min_size=1, max_size=50),
        last_name=st.text(min_size=1, max_size=50),
        email=st.text(min_size=1, max_size=100),
        phone=st.text(min_size=1, max_size=20),
        resume_path=st.text(min_size=1, max_size=100),
    )
    @settings(max_examples=100)
    def test_round_trip_preserves_required_fields(self, first_name, last_name, email, phone, resume_path):
        config = ApplicantConfig(
            first_name=first_name,
            last_name=last_name,
            email=email,
            phone=phone,
            resume_path=resume_path,
        )
        restored = deserialize_config(serialize_config(config))
        assert restored.first_name == config.first_name
        assert restored.last_name == config.last_name
        assert restored.email == config.email
        assert restored.phone == config.phone
        assert restored.resume_path == config.resume_path


class TestFillReportPartitioning:
    """Test FillReport computed properties partition results correctly."""

    @given(st.lists(
        st.builds(
            FillResult,
            field_name=st.text(min_size=1, max_size=30),
            status=st.sampled_from(VALID_STATUSES),
            value_intended=st.text(max_size=50),
        ),
        min_size=0,
        max_size=20,
    ))
    @settings(max_examples=100)
    def test_partitions_cover_all_results(self, results):
        report = FillReport(
            job_url="https://example.com",
            job_title="Test Job",
            timestamp="2026-01-01T00:00:00Z",
            config_path="/tmp/config.json",
            results=results,
        )

        all_partitioned = (
            report.succeeded + report.failed + report.manual_attention
            + report.skipped + report.unmatched + report.learned
        )
        assert len(all_partitioned) == len(results)


class TestConfigLoader:
    """Test config loading from JSON files."""

    def test_load_valid_config(self, sample_config_path):
        config = load_config(sample_config_path)
        assert config.first_name == "Test"
        assert config.last_name == "User"
        assert config.email == "test@example.com"

    def test_load_config_ignores_unknown_keys(self, tmp_path):
        data = {
            "first_name": "A", "last_name": "B", "email": "c@d.com",
            "phone": "123", "resume_path": "./r.pdf",
            "totally_unknown_key": "should be ignored",
        }
        p = tmp_path / "cfg.json"
        p.write_text(json.dumps(data))
        (tmp_path / "r.pdf").write_bytes(b"%PDF")
        config = load_config(p)
        assert not hasattr(config, "totally_unknown_key")

    def test_load_config_missing_field_exits(self, tmp_path):
        data = {"first_name": "A"}  # Missing required fields
        p = tmp_path / "cfg.json"
        p.write_text(json.dumps(data))
        with pytest.raises(SystemExit):
            load_config(p)

    def test_load_config_resolves_relative_resume(self, tmp_path):
        data = {
            "first_name": "A", "last_name": "B", "email": "c@d.com",
            "phone": "123", "resume_path": "./resume.pdf",
        }
        p = tmp_path / "cfg.json"
        p.write_text(json.dumps(data))
        (tmp_path / "resume.pdf").write_bytes(b"%PDF")
        config = load_config(p)
        assert Path(config.resume_path).is_absolute()
