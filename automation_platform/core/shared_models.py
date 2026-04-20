"""Canonical shared data models and config loader for all pipelines.

Defines the single source of truth for ApplicantConfig, FillResult,
FillReport, FieldDescriptor, BatchSummary, FillAction, and the config
loader/serializer functions. All other modules (autofill_pw, async
pipeline, etc.) should import from here.

Uses plain @dataclass — no Pydantic, no SQLAlchemy dependency.
"""

from __future__ import annotations

import json
import logging
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

REQUIRED_FIELDS: tuple[str, ...] = (
    "first_name",
    "last_name",
    "email",
    "phone",
    "resume_path",
)

VALID_STATUSES: tuple[str, ...] = (
    "success",
    "failed",
    "skipped",
    "manual_attention",
    "unmatched",
    "learned",
)

# ---------------------------------------------------------------------------
# Canonical data types
# ---------------------------------------------------------------------------


@dataclass
class ApplicantConfig:
    """Superset applicant profile used by all pipelines.

    Contains all fields from autofill_pw/config.py and
    automation_platform/workflows/linkedin/applicant.py.
    Required fields have no default; optional fields default to None
    or appropriate empty values.
    """

    # --- Required fields ---
    first_name: str
    last_name: str
    email: str
    phone: str
    resume_path: str  # Resolved to absolute path by load_config

    # --- Optional identity / contact fields ---
    full_name: str | None = None
    preferred_first_name: str | None = None
    location: str | None = None
    address_line1: str | None = None
    address_line2: str | None = None
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None
    country: str | None = None
    country_phone_code: str | None = None
    country_timezone: str | None = None
    linkedin: str | None = None
    github: str | None = None
    current_company: str | None = None
    current_title: str | None = None

    # --- Gate credentials (async pipeline) ---
    gate_email: str | None = None
    gate_password: str | None = None

    # --- Answers ---
    how_did_you_hear: str | None = None
    dropdown_answers: dict[str, str] = field(default_factory=dict)
    extra_answers: dict[str, str] = field(default_factory=dict)
    custom_answers: dict[str, str] = field(default_factory=dict)

    # --- Operational settings ---
    retry_max: int = 5
    retry_backoff: float = 2.0
    timeout: int = 60000
    log_level: str = "INFO"
    report_path: str | None = None


@dataclass
class FieldDescriptor:
    """Metadata for a single form field extracted from an accessibility snapshot."""

    role: str  # "textbox", "combobox", "listbox", "checkbox", "radio", "button"
    name: str  # Label text from accessibility tree
    value: str | None  # Current value if any
    ref: str  # Playwright ref identifier for interaction
    field_type: str  # "standard_field", "custom_question", "eeoc_field", "file_input"


@dataclass
class FillResult:
    """Outcome of a single field fill attempt."""

    field_name: str
    status: str  # One of VALID_STATUSES
    value_intended: str
    value_actual: str | None = None
    ref_used: str | None = None
    error: str | None = None
    attempts: int = 1
    source: str | None = None  # "standard", "custom", "learned", "manual"


@dataclass
class FillReport:
    """Aggregated results for a single job application."""

    job_url: str
    job_title: str
    timestamp: str  # ISO 8601 UTC
    config_path: str  # Active_Config_Path used
    results: list[FillResult] = field(default_factory=list)

    @property
    def succeeded(self) -> list[FillResult]:
        return [r for r in self.results if r.status == "success"]

    @property
    def failed(self) -> list[FillResult]:
        return [r for r in self.results if r.status == "failed"]

    @property
    def manual_attention(self) -> list[FillResult]:
        return [r for r in self.results if r.status == "manual_attention"]

    @property
    def skipped(self) -> list[FillResult]:
        return [r for r in self.results if r.status == "skipped"]

    @property
    def unmatched(self) -> list[FillResult]:
        return [r for r in self.results if r.status == "unmatched"]

    @property
    def learned(self) -> list[FillResult]:
        return [r for r in self.results if r.status == "learned"]


@dataclass
class BatchSummary:
    """Summary of all jobs processed in a batch run."""

    total_jobs: int
    succeeded_jobs: int
    failed_jobs: int
    skipped_jobs: int
    reports: list[FillReport] = field(default_factory=list)


@dataclass
class FillAction:
    """A planned fill action (used in dry-run mode)."""

    field_name: str
    field_ref: str
    value: str
    method: str  # "type", "select_option", "click", "upload"


# ---------------------------------------------------------------------------
# Config loader / serializer
# ---------------------------------------------------------------------------


def load_config(path: Path) -> ApplicantConfig:
    """Read, validate, and return config from a JSON file.

    Resolves resume_path relative to config file directory.
    Exits with descriptive error on missing file, invalid JSON,
    or missing required fields.
    """
    if not path.exists():
        sys.exit(f"Config error: file not found — {path}")

    try:
        text = path.read_text(encoding="utf-8")
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        sys.exit(f"Config error ({path}): failed to parse — {exc}")

    if not isinstance(raw, dict):
        sys.exit(
            f"Config error ({path}): expected a JSON mapping, got {type(raw).__name__}"
        )

    # --- required fields ---
    missing = [f for f in REQUIRED_FIELDS if f not in raw or not raw[f]]
    if missing:
        sys.exit(
            f"Config error ({path}): missing required fields — {', '.join(missing)}"
        )

    # --- build config, ignoring unknown keys ---
    known_fields = {f.name for f in ApplicantConfig.__dataclass_fields__.values()}
    filtered = {k: v for k, v in raw.items() if k in known_fields}
    config = ApplicantConfig(**filtered)

    # --- resolve resume_path relative to config file directory ---
    config_dir = path.resolve().parent
    resume = Path(config.resume_path)
    if not resume.is_absolute():
        resume = config_dir / resume
    config.resume_path = str(resume.resolve())

    return config


def serialize_config(config: ApplicantConfig) -> str:
    """Serialize an ApplicantConfig to a JSON string."""
    return json.dumps(asdict(config), indent=2)


def deserialize_config(json_str: str) -> ApplicantConfig:
    """Deserialize a JSON string to an ApplicantConfig."""
    data = json.loads(json_str)
    return ApplicantConfig(**data)


def update_config_custom_answer(
    config_path: Path,
    pattern: str,
    answer: str,
) -> None:
    """Read-modify-write: add a new custom_answers entry to the config file.

    Reads current file contents, adds the pattern→answer pair,
    writes back preserving all existing data.
    """
    try:
        text = config_path.read_text(encoding="utf-8")
        raw = json.loads(text)
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning(
            "Could not read config at %s for update: %s", config_path, exc
        )
        return

    if not isinstance(raw, dict):
        logger.warning(
            "Config at %s is not a JSON object; skipping update", config_path
        )
        return

    custom_answers = raw.setdefault("custom_answers", {})
    custom_answers[pattern] = answer

    try:
        config_path.write_text(
            json.dumps(raw, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    except OSError as exc:
        logger.warning(
            "Failed to write updated config to %s: %s", config_path, exc
        )
