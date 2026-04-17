"""Layered configuration management with Pydantic Settings.

Four config layers in priority order (highest wins):
    1. Static defaults  — ``config/platform.toml``
    2. User profile     — ``config/profiles/{profile_name}.toml``
    3. Workflow-specific — ``[workflows.{name}]`` section from layers 1/2
    4. Learned runtime   — reserved for future DB-backed overrides

Secrets are resolved **exclusively** from environment variables with the
``AUTOPLATFORM_`` prefix — never from config files.

Validates: Requirements 2.1–2.6
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any

from pydantic import Field
from pydantic_settings import BaseSettings


# ---------------------------------------------------------------------------
# Secret field names — resolved only from env vars, never from TOML files.
# ---------------------------------------------------------------------------
_SECRET_FIELDS: frozenset[str] = frozenset(
    {
        "notion_api_key",
        "smtp_password",
        "github_token",
        "gitlab_token",
        "jira_token",
    }
)


# ---------------------------------------------------------------------------
# Pydantic Settings models
# ---------------------------------------------------------------------------


class PlatformConfig(BaseSettings):
    """Top-level platform configuration."""

    model_config = {"env_prefix": "AUTOPLATFORM_"}

    db_path: Path = Field(default=Path("data/platform.db"))
    log_level: str = Field(default="INFO")
    log_dir: Path = Field(default=Path("logs"))
    data_dir: Path = Field(default=Path("data"))
    reports_dir: Path = Field(default=Path("reports"))
    config_dir: Path = Field(default=Path("config"))

    # Secrets — env vars only
    notion_api_key: str = Field(default="")
    smtp_host: str = Field(default="")
    smtp_port: int = Field(default=587)
    smtp_user: str = Field(default="")
    smtp_password: str = Field(default="")
    github_token: str = Field(default="")
    gitlab_token: str = Field(default="")
    jira_token: str = Field(default="")


class WorkflowConfig(BaseSettings):
    """Base for workflow-specific config sections."""

    enabled: bool = True
    log_level: str | None = None
    retry_max: int = 3
    retry_backoff: float = 2.0


class LinkedInConfig(WorkflowConfig):
    """LinkedIn workflow configuration."""

    max_pages: int = 3
    max_scan: int = 20
    max_apply: int = 5
    max_submit: int = 5
    submit_delay: float = 5.0
    headless: bool = False
    us_only: bool = False


# ---------------------------------------------------------------------------
# TOML helpers
# ---------------------------------------------------------------------------


def _load_toml(path: Path) -> dict[str, Any]:
    """Read a TOML file and return its contents as a dict.

    Returns an empty dict when the file does not exist.
    """
    if not path.is_file():
        return {}
    with open(path, "rb") as fh:
        return tomllib.load(fh)


def _flatten_platform_section(data: dict[str, Any]) -> dict[str, Any]:
    """Extract and flatten the ``[platform]`` section from a TOML dict.

    Nested tables like ``[platform.smtp]`` are flattened so that
    ``smtp.host`` becomes ``smtp_host``.
    """
    platform = dict(data.get("platform", {}))
    flat: dict[str, Any] = {}
    for key, value in platform.items():
        if isinstance(value, dict):
            # Flatten nested table: [platform.smtp] → smtp_host, smtp_port …
            for sub_key, sub_value in value.items():
                flat[f"{key}_{sub_key}"] = sub_value
        else:
            flat[key] = value
    return flat


def _extract_workflow_section(
    data: dict[str, Any], workflow_name: str
) -> dict[str, Any]:
    """Return the ``[workflows.<workflow_name>]`` section from a TOML dict."""
    return dict(data.get("workflows", {}).get(workflow_name, {}))


# ---------------------------------------------------------------------------
# ConfigManager
# ---------------------------------------------------------------------------


class ConfigManager:
    """Loads and merges config layers: static → profile → workflow → learned.

    Parameters
    ----------
    profile_name:
        Optional user profile name.  When provided the manager also reads
        ``config/profiles/{profile_name}.toml``.
    config_dir:
        Root directory containing ``platform.toml`` and ``profiles/``.
        Defaults to ``config/`` relative to the current working directory.
    """

    def __init__(
        self,
        profile_name: str | None = None,
        *,
        config_dir: Path | None = None,
    ) -> None:
        self._profile_name = profile_name
        self._config_dir = config_dir or Path("config")
        self._static_data: dict[str, Any] = {}
        self._profile_data: dict[str, Any] = {}
        self._learned_data: dict[str, Any] = {}

    # -- public API ---------------------------------------------------------

    def load(self) -> PlatformConfig:
        """Load platform config by merging all layers.

        Layer priority (highest wins):
            env vars > learned runtime > profile > static defaults > Pydantic defaults

        Secrets are **never** read from TOML files — they come exclusively
        from environment variables via Pydantic Settings.
        """
        # Layer 1: static defaults from platform.toml
        static_path = self._config_dir / "platform.toml"
        self._static_data = _load_toml(static_path)
        static_flat = _flatten_platform_section(self._static_data)

        # Layer 2: user profile overrides
        profile_flat: dict[str, Any] = {}
        if self._profile_name:
            profile_path = (
                self._config_dir / "profiles" / f"{self._profile_name}.toml"
            )
            self._profile_data = _load_toml(profile_path)
            profile_flat = _flatten_platform_section(self._profile_data)

        # Merge: profile overrides static (secrets stripped from both)
        merged = {**static_flat, **profile_flat}

        # Layer 4: learned runtime overrides (highest priority, non-secret)
        for key, value in self._learned_data.items():
            if key not in _SECRET_FIELDS:
                merged[key] = value

        # Strip secrets — they must come from env vars only
        for secret in _SECRET_FIELDS:
            merged.pop(secret, None)

        # Strip keys that have a corresponding env var set so that
        # Pydantic Settings resolves the env var (kwargs beat env vars
        # in pydantic-settings, so we must not pass them as kwargs).
        env_prefix = "AUTOPLATFORM_"
        merged = {
            k: v
            for k, v in merged.items()
            if f"{env_prefix}{k.upper()}" not in os.environ
        }

        # Pydantic Settings will layer env vars on top automatically
        return PlatformConfig(**merged)

    def workflow_config(
        self,
        workflow_name: str,
        config_cls: type[WorkflowConfig] = WorkflowConfig,
    ) -> WorkflowConfig:
        """Build a workflow-specific config by merging layers.

        Layer priority (highest wins):
            learned runtime > profile workflow section > static workflow section > class defaults
        """
        # Layer 1: static workflow section
        static_wf = _extract_workflow_section(self._static_data, workflow_name)

        # Layer 2: profile workflow section
        profile_wf = _extract_workflow_section(self._profile_data, workflow_name)

        # Merge: profile overrides static
        merged = {**static_wf, **profile_wf}

        # Layer 4: learned runtime overrides
        for key, value in self._learned_data.items():
            if key not in _SECRET_FIELDS:
                merged[key] = value

        return config_cls(**merged)

    def get_secret(self, key: str) -> str:
        """Resolve a secret from environment variables.

        Looks up ``AUTOPLATFORM_{KEY}`` (uppercased).  Returns the value or
        raises :class:`ConfigError` when the variable is unset or empty.
        """
        env_key = f"AUTOPLATFORM_{key.upper()}"
        value = os.environ.get(env_key, "")
        if not value:
            raise ConfigError(
                f"Required secret '{key}' is not set. "
                f"Set the environment variable '{env_key}'."
            )
        return value

    def set_learned(self, key: str, value: Any) -> None:
        """Register a learned runtime override (highest-priority layer).

        Secrets cannot be set via learned data — they must come from env vars.
        """
        if key in _SECRET_FIELDS:
            raise ConfigError(
                f"Cannot set secret '{key}' via learned data. "
                "Secrets must be set as environment variables."
            )
        self._learned_data[key] = value

    # -- helpers ------------------------------------------------------------

    def _check_required(
        self,
        field: str,
        layers: dict[str, dict[str, Any]],
    ) -> None:
        """Raise :class:`ConfigError` when *field* is missing from all layers."""
        checked = []
        for name, data in layers.items():
            if field in data and data[field] not in ("", None):
                return
            checked.append(name)
        raise ConfigError(
            f"Required config field '{field}' is missing. "
            f"Checked layers: {', '.join(checked)}."
        )


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class ConfigError(Exception):
    """Raised when configuration is invalid or a required field is missing."""
