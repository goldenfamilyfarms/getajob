"""Unit tests for autofill_pw.config module.

Tests cover:
- ApplicantConfig dataclass construction
- load_config: happy path, missing file, invalid JSON, missing required fields,
  resume_path resolution
- serialize_config / deserialize_config round-trip
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from autofill_pw.config import (
    REQUIRED_FIELDS,
    ApplicantConfig,
    deserialize_config,
    load_config,
    serialize_config,
    update_config_custom_answer,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _minimal_config_data() -> dict:
    """Return a minimal valid config dict with all required fields."""
    return {
        "first_name": "Alice",
        "last_name": "Smith",
        "email": "alice@example.com",
        "phone": "5551234567",
        "resume_path": "resume.pdf",
    }


def _write_config(tmp_path: Path, data: dict, filename: str = "config.json") -> Path:
    """Write *data* as JSON to *tmp_path/filename* and return the path."""
    p = tmp_path / filename
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


# ---------------------------------------------------------------------------
# ApplicantConfig dataclass
# ---------------------------------------------------------------------------

class TestApplicantConfigDataclass:
    def test_required_fields_only(self):
        cfg = ApplicantConfig(
            first_name="A",
            last_name="B",
            email="a@b.com",
            phone="123",
            resume_path="/tmp/r.pdf",
        )
        assert cfg.first_name == "A"
        assert cfg.custom_answers == {}
        assert cfg.retry_max == 5

    def test_all_fields(self):
        cfg = ApplicantConfig(
            first_name="A",
            last_name="B",
            email="a@b.com",
            phone="123",
            resume_path="/tmp/r.pdf",
            location="NYC",
            address_line1="123 Main St",
            city="New York",
            state="NY",
            postal_code="10001",
            country="US",
            linkedin="https://linkedin.com/in/a",
            current_company="Acme",
            current_title="Engineer",
            how_did_you_hear="LinkedIn",
            custom_answers={"auth.*work": "Yes"},
            retry_max=3,
            retry_backoff=1.5,
            timeout=30000,
            log_level="DEBUG",
            report_path="./report.json",
        )
        assert cfg.city == "New York"
        assert cfg.custom_answers == {"auth.*work": "Yes"}


# ---------------------------------------------------------------------------
# load_config
# ---------------------------------------------------------------------------

class TestLoadConfig:
    def test_happy_path(self, tmp_path: Path):
        """load_config returns a valid ApplicantConfig with resolved resume_path."""
        data = _minimal_config_data()
        # Create the resume file so it can be resolved
        (tmp_path / "resume.pdf").touch()
        cfg_path = _write_config(tmp_path, data)

        cfg = load_config(cfg_path)

        assert cfg.first_name == "Alice"
        assert cfg.last_name == "Smith"
        assert cfg.email == "alice@example.com"
        assert cfg.phone == "5551234567"
        # resume_path should be resolved to absolute
        assert Path(cfg.resume_path).is_absolute()
        assert cfg.resume_path == str((tmp_path / "resume.pdf").resolve())

    def test_custom_answers_preserved(self, tmp_path: Path):
        data = _minimal_config_data()
        data["custom_answers"] = {"auth.*work": "Yes", "salary": "$100k"}
        (tmp_path / "resume.pdf").touch()
        cfg_path = _write_config(tmp_path, data)

        cfg = load_config(cfg_path)

        assert cfg.custom_answers == {"auth.*work": "Yes", "salary": "$100k"}

    def test_unknown_keys_ignored(self, tmp_path: Path):
        data = _minimal_config_data()
        data["unknown_field"] = "should be ignored"
        (tmp_path / "resume.pdf").touch()
        cfg_path = _write_config(tmp_path, data)

        cfg = load_config(cfg_path)
        assert not hasattr(cfg, "unknown_field")

    def test_missing_file_exits(self, tmp_path: Path):
        with pytest.raises(SystemExit):
            load_config(tmp_path / "nonexistent.json")

    def test_invalid_json_exits(self, tmp_path: Path):
        p = tmp_path / "bad.json"
        p.write_text("{not valid json", encoding="utf-8")
        with pytest.raises(SystemExit):
            load_config(p)

    def test_missing_required_field_exits(self, tmp_path: Path):
        data = _minimal_config_data()
        del data["email"]
        cfg_path = _write_config(tmp_path, data)
        with pytest.raises(SystemExit):
            load_config(cfg_path)

    def test_empty_required_field_exits(self, tmp_path: Path):
        data = _minimal_config_data()
        data["first_name"] = ""
        cfg_path = _write_config(tmp_path, data)
        with pytest.raises(SystemExit):
            load_config(cfg_path)

    def test_resume_path_resolved_relative(self, tmp_path: Path):
        """resume_path is resolved relative to config file directory."""
        subdir = tmp_path / "configs"
        subdir.mkdir()
        data = _minimal_config_data()
        data["resume_path"] = "../resume.pdf"
        (tmp_path / "resume.pdf").touch()
        cfg_path = _write_config(subdir, data)

        cfg = load_config(cfg_path)
        assert cfg.resume_path == str((tmp_path / "resume.pdf").resolve())

    def test_resume_path_absolute_unchanged(self, tmp_path: Path):
        """An absolute resume_path stays absolute."""
        resume = tmp_path / "resume.pdf"
        resume.touch()
        data = _minimal_config_data()
        data["resume_path"] = str(resume)
        cfg_path = _write_config(tmp_path, data)

        cfg = load_config(cfg_path)
        assert cfg.resume_path == str(resume.resolve())


# ---------------------------------------------------------------------------
# serialize / deserialize round-trip
# ---------------------------------------------------------------------------

class TestSerializeDeserialize:
    def test_round_trip_minimal(self):
        cfg = ApplicantConfig(
            first_name="A",
            last_name="B",
            email="a@b.com",
            phone="123",
            resume_path="/tmp/r.pdf",
        )
        restored = deserialize_config(serialize_config(cfg))
        assert restored == cfg

    def test_round_trip_with_custom_answers(self):
        cfg = ApplicantConfig(
            first_name="A",
            last_name="B",
            email="a@b.com",
            phone="123",
            resume_path="/tmp/r.pdf",
            custom_answers={"auth.*work": "Yes", "salary": "$100k"},
        )
        restored = deserialize_config(serialize_config(cfg))
        assert restored == cfg
        assert restored.custom_answers == cfg.custom_answers

    def test_round_trip_all_fields(self):
        cfg = ApplicantConfig(
            first_name="A",
            last_name="B",
            email="a@b.com",
            phone="123",
            resume_path="/tmp/r.pdf",
            location="NYC",
            address_line1="123 Main",
            city="NY",
            state="NY",
            postal_code="10001",
            country="US",
            linkedin="https://li.com",
            current_company="Acme",
            current_title="Eng",
            how_did_you_hear="LinkedIn",
            custom_answers={"k": "v"},
            retry_max=10,
            retry_backoff=3.0,
            timeout=5000,
            log_level="DEBUG",
            report_path="./r.json",
        )
        restored = deserialize_config(serialize_config(cfg))
        assert restored == cfg


# ---------------------------------------------------------------------------
# update_config_custom_answer
# ---------------------------------------------------------------------------

class TestUpdateConfigCustomAnswer:
    def test_adds_new_custom_answer(self, tmp_path: Path):
        """New pattern→answer is added to custom_answers and persisted."""
        data = _minimal_config_data()
        data["custom_answers"] = {"existing.*pattern": "old answer"}
        cfg_path = _write_config(tmp_path, data)

        update_config_custom_answer(cfg_path, "salary.*expectation", "$100k")

        result = json.loads(cfg_path.read_text(encoding="utf-8"))
        assert result["custom_answers"]["existing.*pattern"] == "old answer"
        assert result["custom_answers"]["salary.*expectation"] == "$100k"

    def test_preserves_all_existing_data(self, tmp_path: Path):
        """All existing config fields are preserved after update."""
        data = _minimal_config_data()
        data["location"] = "NYC"
        data["retry_max"] = 10
        data["custom_answers"] = {}
        cfg_path = _write_config(tmp_path, data)

        update_config_custom_answer(cfg_path, "auth.*work", "Yes")

        result = json.loads(cfg_path.read_text(encoding="utf-8"))
        assert result["first_name"] == "Alice"
        assert result["last_name"] == "Smith"
        assert result["email"] == "alice@example.com"
        assert result["phone"] == "5551234567"
        assert result["resume_path"] == "resume.pdf"
        assert result["location"] == "NYC"
        assert result["retry_max"] == 10
        assert result["custom_answers"]["auth.*work"] == "Yes"

    def test_creates_custom_answers_if_missing(self, tmp_path: Path):
        """If config has no custom_answers key, one is created."""
        data = _minimal_config_data()
        # No custom_answers key at all
        cfg_path = _write_config(tmp_path, data)

        update_config_custom_answer(cfg_path, "visa.*sponsor", "No")

        result = json.loads(cfg_path.read_text(encoding="utf-8"))
        assert result["custom_answers"] == {"visa.*sponsor": "No"}

    def test_overwrites_existing_pattern(self, tmp_path: Path):
        """Writing the same pattern key overwrites the previous value."""
        data = _minimal_config_data()
        data["custom_answers"] = {"salary.*": "$80k"}
        cfg_path = _write_config(tmp_path, data)

        update_config_custom_answer(cfg_path, "salary.*", "$120k")

        result = json.loads(cfg_path.read_text(encoding="utf-8"))
        assert result["custom_answers"]["salary.*"] == "$120k"

    def test_read_failure_logs_warning(self, tmp_path: Path, caplog):
        """Missing file logs a warning and does not raise."""
        missing = tmp_path / "nonexistent.json"

        import logging
        with caplog.at_level(logging.WARNING, logger="autofill_pw.config"):
            update_config_custom_answer(missing, "pat", "ans")

        assert "Could not read config" in caplog.text

    def test_write_failure_logs_warning(self, tmp_path: Path, caplog):
        """Permission error on write logs a warning and does not raise."""
        data = _minimal_config_data()
        cfg_path = _write_config(tmp_path, data)

        # Make the file read-only to trigger a write failure
        cfg_path.chmod(0o444)

        import logging
        with caplog.at_level(logging.WARNING, logger="autofill_pw.config"):
            update_config_custom_answer(cfg_path, "pat", "ans")

        # Restore permissions for cleanup
        cfg_path.chmod(0o644)

        assert "Failed to write updated config" in caplog.text

    def test_invalid_json_logs_warning(self, tmp_path: Path, caplog):
        """Invalid JSON in config file logs a warning and does not raise."""
        p = tmp_path / "bad.json"
        p.write_text("{not valid json", encoding="utf-8")

        import logging
        with caplog.at_level(logging.WARNING, logger="autofill_pw.config"):
            update_config_custom_answer(p, "pat", "ans")

        assert "Could not read config" in caplog.text

    def test_preserves_unknown_keys(self, tmp_path: Path):
        """Keys not in ApplicantConfig are preserved in the JSON file."""
        data = _minimal_config_data()
        data["some_extra_field"] = "should survive"
        cfg_path = _write_config(tmp_path, data)

        update_config_custom_answer(cfg_path, "q.*", "a")

        result = json.loads(cfg_path.read_text(encoding="utf-8"))
        assert result["some_extra_field"] == "should survive"
        assert result["custom_answers"]["q.*"] == "a"
