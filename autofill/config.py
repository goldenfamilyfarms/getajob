"""Configuration loader for applicant data.

Provides ApplicantConfig dataclass, load_config (JSON/YAML),
serialize_config, and deserialize_config for round-trip serialization.
Validates required fields and file paths on load.
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

REQUIRED_FIELDS: tuple[str, ...] = (
    "first_name",
    "last_name",
    "email",
    "phone",
    "resume_path",
)


@dataclass
class ApplicantConfig:
    """Applicant data loaded from a JSON or YAML configuration file."""

    first_name: str
    last_name: str
    email: str
    phone: str
    resume_path: str
    location: str | None = None
    linkedin: str | None = None
    preferred_first_name: str | None = None
    cover_letter_path: str | None = None
    job_url: str | None = None
    company: str | None = None
    current_company: str | None = None
    country_timezone: str | None = None
    dropdown_answers: dict[str, str] | None = None
    extra_answers: dict[str, str] | None = None
    eeoc: dict[str, str] | None = None
    retry_max: int = 3
    retry_backoff: float = 2.0
    timeout: int = 15
    log_level: str = "INFO"
    report_path: str | None = None


def _validate_dropdown_answers(answers: dict[str, str] | None, path: Path) -> None:
    """Validate that dropdown_answers values are non-empty strings (Req 12.5)."""
    if answers is None:
        return
    for key, value in answers.items():
        if not isinstance(value, str) or not value:
            sys.exit(
                f"Config error ({path}): dropdown_answers['{key}'] "
                f"must be a non-empty string, got {value!r}"
            )


def _load_raw(path: Path) -> dict:
    """Read and parse a JSON or YAML file, returning the raw dict.

    Raises json.JSONDecodeError for bad JSON, ValueError for bad YAML,
    and calls sys.exit for unsupported extensions or missing PyYAML.
    """
    suffix = path.suffix.lower()
    text = path.read_text(encoding="utf-8")

    if suffix == ".json":
        return json.loads(text)

    if suffix in (".yaml", ".yml"):
        try:
            import yaml  # type: ignore[import-untyped]
        except ImportError:
            sys.exit(
                f"Config error ({path}): PyYAML is required for YAML configs. "
                "Install with: python -m pip install pyyaml"
            )
        try:
            return yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise ValueError(str(exc)) from exc

    sys.exit(
        f"Config error ({path}): unsupported file extension '{suffix}'. "
        "Use .json, .yaml, or .yml"
    )



def load_config(path: Path) -> ApplicantConfig:
    """Load and validate config from a JSON or YAML file.

    Raises ``SystemExit`` with a descriptive message on:
    - File not found
    - Parse error (invalid JSON/YAML)
    - Missing required fields
    - ``resume_path`` pointing to a nonexistent file
    - Invalid ``dropdown_answers`` values
    """
    if not path.exists():
        sys.exit(f"Config error: file not found — {path}")

    try:
        raw = _load_raw(path)
    except (json.JSONDecodeError, ValueError, TypeError, KeyError) as exc:
        sys.exit(f"Config error ({path}): failed to parse — {exc}")

    if not isinstance(raw, dict):
        sys.exit(f"Config error ({path}): expected a JSON/YAML mapping, got {type(raw).__name__}")

    # --- required fields ---
    missing = [f for f in REQUIRED_FIELDS if f not in raw or raw[f] is None]
    if missing:
        sys.exit(
            f"Config error ({path}): missing required fields — {', '.join(missing)}"
        )

    # --- dropdown_answers validation (Req 12.5) ---
    _validate_dropdown_answers(raw.get("dropdown_answers"), path)

    # --- build config, ignoring unknown keys ---
    known_fields = {f.name for f in ApplicantConfig.__dataclass_fields__.values()}
    filtered = {k: v for k, v in raw.items() if k in known_fields}
    config = ApplicantConfig(**filtered)

    # --- resume_path must exist on disk (Req 1.5) ---
    resume = Path(config.resume_path)
    if not resume.exists():
        sys.exit(
            f"Config error ({path}): resume_path does not exist — {config.resume_path}"
        )

    return config


def serialize_config(config: ApplicantConfig) -> str:
    """Serialize an ApplicantConfig to a JSON string."""
    return json.dumps(asdict(config), indent=2)


def deserialize_config(json_str: str) -> ApplicantConfig:
    """Deserialize a JSON string to an ApplicantConfig."""
    data = json.loads(json_str)
    return ApplicantConfig(**data)
