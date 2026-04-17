"""Unit tests for automation_platform.core.config."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from automation_platform.core.config import (
    ConfigError,
    ConfigManager,
    LinkedInConfig,
    PlatformConfig,
    WorkflowConfig,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def config_dir(tmp_path: Path) -> Path:
    """Create a minimal config directory with platform.toml."""
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "profiles").mkdir()

    platform_toml = cfg / "platform.toml"
    platform_toml.write_text(
        """\
[platform]
db_path = "data/test.db"
log_level = "DEBUG"
log_dir = "logs"
data_dir = "data"
reports_dir = "reports"
config_dir = "config"

[platform.smtp]
host = "smtp.example.com"
port = 465
user = "admin"

[workflows.linkedin]
enabled = true
max_pages = 5
max_scan = 30
max_apply = 10
max_submit = 8
submit_delay = 3.0
headless = true
us_only = true
retry_max = 5
retry_backoff = 1.5
"""
    )
    return cfg


@pytest.fixture()
def profile_dir(config_dir: Path) -> Path:
    """Add a user profile TOML to the config directory."""
    profile = config_dir / "profiles" / "andre.toml"
    profile.write_text(
        """\
[platform]
log_level = "WARNING"

[workflows.linkedin]
max_pages = 10
headless = false
"""
    )
    return config_dir


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove AUTOPLATFORM_* env vars so tests are isolated."""
    for key in list(os.environ):
        if key.startswith("AUTOPLATFORM_"):
            monkeypatch.delenv(key, raising=False)


# ---------------------------------------------------------------------------
# PlatformConfig model tests
# ---------------------------------------------------------------------------


class TestPlatformConfig:
    """Direct model construction tests."""

    def test_defaults(self) -> None:
        cfg = PlatformConfig()
        assert cfg.db_path == Path("data/platform.db")
        assert cfg.log_level == "INFO"
        assert cfg.smtp_port == 587
        assert cfg.notion_api_key == ""

    def test_env_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("AUTOPLATFORM_LOG_LEVEL", "ERROR")
        monkeypatch.setenv("AUTOPLATFORM_SMTP_PORT", "2525")
        cfg = PlatformConfig()
        assert cfg.log_level == "ERROR"
        assert cfg.smtp_port == 2525

    def test_round_trip(self) -> None:
        """Serialize → reconstruct produces equivalent object."""
        original = PlatformConfig(log_level="DEBUG", smtp_port=465)
        dumped = original.model_dump()
        restored = PlatformConfig(**dumped)
        assert restored == original


# ---------------------------------------------------------------------------
# WorkflowConfig model tests
# ---------------------------------------------------------------------------


class TestWorkflowConfig:
    def test_defaults(self) -> None:
        cfg = WorkflowConfig()
        assert cfg.enabled is True
        assert cfg.log_level is None
        assert cfg.retry_max == 3
        assert cfg.retry_backoff == 2.0

    def test_round_trip(self) -> None:
        original = WorkflowConfig(enabled=False, retry_max=5)
        restored = WorkflowConfig(**original.model_dump())
        assert restored == original


# ---------------------------------------------------------------------------
# LinkedInConfig model tests
# ---------------------------------------------------------------------------


class TestLinkedInConfig:
    def test_defaults(self) -> None:
        cfg = LinkedInConfig()
        assert cfg.max_pages == 3
        assert cfg.max_scan == 20
        assert cfg.max_apply == 5
        assert cfg.max_submit == 5
        assert cfg.submit_delay == 5.0
        assert cfg.headless is False
        assert cfg.us_only is False

    def test_inherits_workflow_fields(self) -> None:
        cfg = LinkedInConfig(retry_max=10)
        assert cfg.retry_max == 10
        assert cfg.enabled is True

    def test_round_trip(self) -> None:
        original = LinkedInConfig(max_pages=7, headless=True, us_only=True)
        restored = LinkedInConfig(**original.model_dump())
        assert restored == original


# ---------------------------------------------------------------------------
# ConfigManager.load() tests
# ---------------------------------------------------------------------------


class TestConfigManagerLoad:
    def test_load_from_static_defaults(self, config_dir: Path) -> None:
        mgr = ConfigManager(config_dir=config_dir)
        cfg = mgr.load()
        assert cfg.db_path == Path("data/test.db")
        assert cfg.log_level == "DEBUG"
        assert cfg.smtp_host == "smtp.example.com"
        assert cfg.smtp_port == 465
        assert cfg.smtp_user == "admin"

    def test_profile_overrides_static(self, profile_dir: Path) -> None:
        mgr = ConfigManager(profile_name="andre", config_dir=profile_dir)
        cfg = mgr.load()
        # Profile overrides log_level
        assert cfg.log_level == "WARNING"
        # Static value preserved where profile doesn't override
        assert cfg.db_path == Path("data/test.db")

    def test_env_overrides_toml(
        self, config_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("AUTOPLATFORM_LOG_LEVEL", "CRITICAL")
        mgr = ConfigManager(config_dir=config_dir)
        cfg = mgr.load()
        assert cfg.log_level == "CRITICAL"

    def test_missing_config_dir_uses_pydantic_defaults(
        self, tmp_path: Path
    ) -> None:
        mgr = ConfigManager(config_dir=tmp_path / "nonexistent")
        cfg = mgr.load()
        assert cfg.db_path == Path("data/platform.db")
        assert cfg.log_level == "INFO"

    def test_secrets_not_loaded_from_toml(self, config_dir: Path) -> None:
        """Secrets in TOML files are stripped — only env vars count."""
        # Write a secret into platform.toml
        toml_path = config_dir / "platform.toml"
        content = toml_path.read_text()
        content += '\nnotion_api_key = "from-toml-should-be-ignored"\n'
        toml_path.write_text(content)

        mgr = ConfigManager(config_dir=config_dir)
        cfg = mgr.load()
        # Secret should NOT come from TOML
        assert cfg.notion_api_key == ""

    def test_secrets_loaded_from_env(
        self, config_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("AUTOPLATFORM_NOTION_API_KEY", "secret-from-env")
        mgr = ConfigManager(config_dir=config_dir)
        cfg = mgr.load()
        assert cfg.notion_api_key == "secret-from-env"

    def test_learned_runtime_overrides(self, config_dir: Path) -> None:
        mgr = ConfigManager(config_dir=config_dir)
        mgr.set_learned("log_level", "ERROR")
        cfg = mgr.load()
        assert cfg.log_level == "ERROR"


# ---------------------------------------------------------------------------
# ConfigManager.workflow_config() tests
# ---------------------------------------------------------------------------


class TestConfigManagerWorkflowConfig:
    def test_load_linkedin_from_static(self, config_dir: Path) -> None:
        mgr = ConfigManager(config_dir=config_dir)
        mgr.load()  # populate static data
        cfg = mgr.workflow_config("linkedin", LinkedInConfig)
        assert cfg.max_pages == 5
        assert cfg.max_scan == 30
        assert cfg.headless is True
        assert cfg.us_only is True
        assert cfg.retry_max == 5

    def test_profile_overrides_workflow(self, profile_dir: Path) -> None:
        mgr = ConfigManager(profile_name="andre", config_dir=profile_dir)
        mgr.load()
        cfg = mgr.workflow_config("linkedin", LinkedInConfig)
        # Profile overrides
        assert cfg.max_pages == 10
        assert cfg.headless is False
        # Static preserved
        assert cfg.max_scan == 30

    def test_unknown_workflow_returns_defaults(self, config_dir: Path) -> None:
        mgr = ConfigManager(config_dir=config_dir)
        mgr.load()
        cfg = mgr.workflow_config("nonexistent", WorkflowConfig)
        assert cfg.enabled is True
        assert cfg.retry_max == 3


# ---------------------------------------------------------------------------
# ConfigManager.get_secret() tests
# ---------------------------------------------------------------------------


class TestConfigManagerGetSecret:
    def test_returns_env_value(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("AUTOPLATFORM_GITHUB_TOKEN", "ghp_abc123")
        mgr = ConfigManager()
        assert mgr.get_secret("github_token") == "ghp_abc123"

    def test_raises_on_missing_secret(self) -> None:
        mgr = ConfigManager()
        with pytest.raises(ConfigError, match="Required secret 'github_token'"):
            mgr.get_secret("github_token")

    def test_raises_on_empty_secret(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("AUTOPLATFORM_GITHUB_TOKEN", "")
        mgr = ConfigManager()
        with pytest.raises(ConfigError, match="AUTOPLATFORM_GITHUB_TOKEN"):
            mgr.get_secret("github_token")

    def test_case_insensitive_key(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("AUTOPLATFORM_JIRA_TOKEN", "jira-secret")
        mgr = ConfigManager()
        assert mgr.get_secret("jira_token") == "jira-secret"
        assert mgr.get_secret("JIRA_TOKEN") == "jira-secret"


# ---------------------------------------------------------------------------
# ConfigManager.set_learned() tests
# ---------------------------------------------------------------------------


class TestConfigManagerSetLearned:
    def test_cannot_set_secret_via_learned(self) -> None:
        mgr = ConfigManager()
        with pytest.raises(ConfigError, match="Cannot set secret"):
            mgr.set_learned("notion_api_key", "bad")

    def test_learned_overrides_static_and_profile(
        self, profile_dir: Path
    ) -> None:
        mgr = ConfigManager(profile_name="andre", config_dir=profile_dir)
        mgr.set_learned("log_level", "CRITICAL")
        cfg = mgr.load()
        assert cfg.log_level == "CRITICAL"


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


class TestEdgeCases:
    def test_empty_platform_toml(self, tmp_path: Path) -> None:
        cfg_dir = tmp_path / "config"
        cfg_dir.mkdir()
        (cfg_dir / "platform.toml").write_text("")
        mgr = ConfigManager(config_dir=cfg_dir)
        cfg = mgr.load()
        # Falls back to Pydantic defaults
        assert cfg.db_path == Path("data/platform.db")

    def test_profile_without_platform_section(self, config_dir: Path) -> None:
        profile = config_dir / "profiles" / "minimal.toml"
        profile.write_text("[workflows.linkedin]\nmax_pages = 99\n")
        mgr = ConfigManager(profile_name="minimal", config_dir=config_dir)
        cfg = mgr.load()
        # Static defaults still apply
        assert cfg.db_path == Path("data/test.db")
        # Workflow section from profile
        mgr2 = ConfigManager(profile_name="minimal", config_dir=config_dir)
        mgr2.load()
        wf = mgr2.workflow_config("linkedin", LinkedInConfig)
        assert wf.max_pages == 99
