"""Tests for applicant.py — ApplicantConfig, ApplicantProfile, registry, and loading."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from automation_platform.core.safety import SafetyController
from automation_platform.workflows.linkedin.applicant import (
    APPLICANT_REGISTRY,
    ApplicantConfig,
    ApplicantProfile,
    get_applicant,
    load_config,
    parse_resume_md,
)


# ---------------------------------------------------------------------------
# ApplicantConfig (Pydantic model)
# ---------------------------------------------------------------------------


class TestApplicantConfig:
    def test_required_fields(self) -> None:
        cfg = ApplicantConfig(
            first_name="Jane",
            last_name="Doe",
            email="jane@example.com",
            phone="555-123-4567",
            resume_path="/tmp/resume.pdf",
        )
        assert cfg.first_name == "Jane"
        assert cfg.last_name == "Doe"
        assert cfg.email == "jane@example.com"
        assert cfg.phone == "555-123-4567"
        assert cfg.resume_path == "/tmp/resume.pdf"

    def test_defaults(self) -> None:
        cfg = ApplicantConfig(
            first_name="A",
            last_name="B",
            email="a@b.com",
            phone="000",
            resume_path="r.pdf",
        )
        assert cfg.location == ""
        assert cfg.country == ""
        assert cfg.linkedin == ""
        assert cfg.github == ""
        assert cfg.current_company == ""
        assert cfg.current_title == ""
        assert cfg.gate_email == ""
        assert cfg.gate_password == ""
        assert cfg.dropdown_answers == {}
        assert cfg.extra_answers == {}
        assert cfg.custom_answers == {}
        assert cfg.retry_max == 3
        assert cfg.retry_delay == 2.0
        assert cfg.timeout == 30000

    def test_model_dump_round_trip(self) -> None:
        cfg = ApplicantConfig(
            first_name="Jane",
            last_name="Doe",
            email="jane@example.com",
            phone="555-123-4567",
            resume_path="/tmp/resume.pdf",
            dropdown_answers={"q1": "a1"},
        )
        dumped = cfg.model_dump()
        restored = ApplicantConfig(**dumped)
        assert restored == cfg


# ---------------------------------------------------------------------------
# ApplicantProfile (frozen Pydantic model)
# ---------------------------------------------------------------------------


class TestApplicantProfile:
    def test_frozen(self) -> None:
        profile = ApplicantProfile(
            name="test",
            config_path="c.json",
            resume_pdf_path="r.pdf",
            profile_dir=".profile",
        )
        with pytest.raises(Exception):
            profile.name = "changed"  # type: ignore[misc]

    def test_exclude_companies_default(self) -> None:
        profile = ApplicantProfile(
            name="test",
            config_path="c.json",
            resume_pdf_path="r.pdf",
            profile_dir=".profile",
        )
        assert profile.exclude_companies == frozenset()


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------


class TestRegistry:
    def test_known_applicants(self) -> None:
        assert "derrick" in APPLICANT_REGISTRY
        assert "andre" in APPLICANT_REGISTRY

    def test_get_applicant_case_insensitive(self) -> None:
        profile = get_applicant("Derrick")
        assert profile.name == "derrick"

    def test_get_applicant_strips_whitespace(self) -> None:
        profile = get_applicant("  andre  ")
        assert profile.name == "andre"

    def test_get_applicant_unknown_raises(self) -> None:
        with pytest.raises(KeyError, match="Unknown applicant"):
            get_applicant("nobody")


# ---------------------------------------------------------------------------
# parse_resume_md
# ---------------------------------------------------------------------------


class TestParseResumeMd:
    def test_extracts_name(self, tmp_path: Path) -> None:
        resume = tmp_path / "resume.md"
        resume.write_text("JOHN DOE\nSome other content\n", encoding="utf-8")
        data = parse_resume_md(resume)
        assert data["first_name"] == "John"
        assert data["last_name"] == "Doe"

    def test_extracts_phone(self, tmp_path: Path) -> None:
        resume = tmp_path / "resume.md"
        resume.write_text("NAME HERE\n737-357-4987\n", encoding="utf-8")
        data = parse_resume_md(resume)
        assert data["phone"] == "737-357-4987"

    def test_extracts_email(self, tmp_path: Path) -> None:
        resume = tmp_path / "resume.md"
        resume.write_text("NAME HERE\n7373574987jane@example.com\n", encoding="utf-8")
        data = parse_resume_md(resume)
        assert data["email"] == "jane@example.com"

    def test_extracts_linkedin(self, tmp_path: Path) -> None:
        resume = tmp_path / "resume.md"
        resume.write_text("NAME HERE\nlinkedin.com/in/john-doe\n", encoding="utf-8")
        data = parse_resume_md(resume)
        assert data["linkedin"] == "https://linkedin.com/in/john-doe"


# ---------------------------------------------------------------------------
# load_config
# ---------------------------------------------------------------------------


class TestLoadConfig:
    def test_basic_load(self, tmp_path: Path) -> None:
        resume = tmp_path / "resume.md"
        resume.write_text("JANE DOE\n555-123-4567\njane@test.com\n", encoding="utf-8")
        cfg = load_config(resume)
        assert cfg.first_name == "Jane"
        assert cfg.last_name == "Doe"
        assert cfg.phone == "555-123-4567"

    def test_json_overrides(self, tmp_path: Path) -> None:
        resume = tmp_path / "resume.md"
        resume.write_text("JANE DOE\n", encoding="utf-8")
        overrides = tmp_path / "overrides.json"
        overrides.write_text(
            json.dumps({"country": "US", "github": "https://github.com/jdoe"}),
            encoding="utf-8",
        )
        cfg = load_config(resume, overrides)
        assert cfg.country == "US"
        assert cfg.github == "https://github.com/jdoe"

    def test_json_overrides_take_priority(self, tmp_path: Path) -> None:
        resume = tmp_path / "resume.md"
        resume.write_text("JANE DOE\n", encoding="utf-8")
        overrides = tmp_path / "overrides.json"
        overrides.write_text(
            json.dumps({"first_name": "Janet"}),
            encoding="utf-8",
        )
        cfg = load_config(resume, overrides)
        assert cfg.first_name == "Janet"

    def test_gate_password_encrypted_with_safety(self, tmp_path: Path) -> None:
        resume = tmp_path / "resume.md"
        resume.write_text("JANE DOE\n", encoding="utf-8")
        overrides = tmp_path / "overrides.json"
        overrides.write_text(
            json.dumps({"gate_password": "s3cret"}),
            encoding="utf-8",
        )
        safety = SafetyController(confirm_bypass=True)
        cfg = load_config(resume, overrides, safety=safety)
        # Password should be encrypted (not plaintext)
        assert cfg.gate_password != "s3cret"
        assert cfg.gate_password != ""
        # Should be decryptable back to original
        assert safety.decrypt_sensitive(cfg.gate_password) == "s3cret"

    def test_gate_password_plaintext_without_safety(self, tmp_path: Path) -> None:
        resume = tmp_path / "resume.md"
        resume.write_text("JANE DOE\n", encoding="utf-8")
        overrides = tmp_path / "overrides.json"
        overrides.write_text(
            json.dumps({"gate_password": "s3cret"}),
            encoding="utf-8",
        )
        cfg = load_config(resume, overrides)
        # Without safety controller, password stays plaintext
        assert cfg.gate_password == "s3cret"

    def test_empty_gate_password_not_encrypted(self, tmp_path: Path) -> None:
        resume = tmp_path / "resume.md"
        resume.write_text("JANE DOE\n", encoding="utf-8")
        safety = SafetyController(confirm_bypass=True)
        cfg = load_config(resume, safety=safety)
        # Empty password should stay empty, not be encrypted
        assert cfg.gate_password == ""
