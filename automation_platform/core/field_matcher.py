"""Shared field matcher for all pipelines.

Maps form field labels to applicant config values using two strategies:

1. **Standard field mapping** — case-insensitive substring matching against
   a fixed keyword→attribute map, with longest-match-wins disambiguation.
2. **Custom answer resolution** — case-insensitive regex matching against
   the ``custom_answers`` dictionary from the active profile.

The top-level :func:`match_field` function tries standard mapping first,
then falls back to custom answer regex resolution.
"""

from __future__ import annotations

import logging
import re

from automation_platform.core.shared_models import ApplicantConfig
from automation_platform.core.shared_models import FieldDescriptor

logger = logging.getLogger(__name__)

# ── Standard field keyword → config attribute mapping ──────────────────────

STANDARD_FIELD_MAP: dict[str, str] = {
    "first name": "first_name",
    "last name": "last_name",
    "full name": "full_name",
    "legal name": "full_name",
    "preferred name": "preferred_first_name",
    "email": "email",
    "phone number": "phone",
    "mobile phone": "phone",
    "phone": "phone",
    "city": "city",
    "state": "state",
    "province": "state",
    "zip": "postal_code",
    "postal": "postal_code",
    "address": "address_line1",
    "country": "country",
    "location": "city",
    "linkedin": "linkedin",
    "resume": "resume_path",
}


# ── Public API ─────────────────────────────────────────────────────────────

def match_standard_field(field_name: str, config: ApplicantConfig) -> str | None:
    """Match a field label to a config value via case-insensitive substring.

    Checks every keyword in :data:`STANDARD_FIELD_MAP` against *field_name*.
    When multiple keywords match, the **longest** keyword wins (most specific
    match).

    Parameters
    ----------
    field_name:
        The label text of the form field.
    config:
        The active applicant configuration.

    Returns
    -------
    str | None
        The config attribute value for the best match, or ``None`` if no
        keyword is found in *field_name*.
    """
    lower_name = field_name.lower()

    best_keyword: str | None = None
    best_length = 0

    for keyword in STANDARD_FIELD_MAP:
        if keyword in lower_name and len(keyword) > best_length:
            best_keyword = keyword
            best_length = len(keyword)

    if best_keyword is None:
        return None

    attr_name = STANDARD_FIELD_MAP[best_keyword]
    value = getattr(config, attr_name, None)
    return value


def resolve_custom_answer(
    field_label: str,
    custom_answers: dict[str, str],
) -> str | None:
    """Evaluate *field_label* against regex pattern keys in *custom_answers*.

    Uses case-insensitive regex search (``re.IGNORECASE``).  Returns the
    value of the **first** matching pattern in iteration order, or ``None``
    if no pattern matches.

    Parameters
    ----------
    field_label:
        The label text of the form field.
    custom_answers:
        Ordered mapping of regex pattern strings to answer values.

    Returns
    -------
    str | None
        The answer value for the first matching pattern, or ``None``.
    """
    for pattern, answer in custom_answers.items():
        try:
            if re.search(pattern, field_label, re.IGNORECASE):
                return answer
        except re.error:
            logger.warning("Invalid regex pattern in custom_answers: %r", pattern)
            continue

    return None


def match_field(
    field: FieldDescriptor,
    config: ApplicantConfig,
) -> tuple[str | None, str]:
    """Try standard mapping first, then custom answer regex.

    Parameters
    ----------
    field:
        The form field descriptor to match.
    config:
        The active applicant configuration (includes ``custom_answers``).

    Returns
    -------
    tuple[str | None, str]
        ``(value, source)`` where *source* is ``"standard"``, ``"custom"``,
        or ``"unmatched"``.
    """
    # 1. Standard field mapping
    value = match_standard_field(field.name, config)
    if value is not None:
        return value, "standard"

    # 2. Custom answer regex resolution
    value = resolve_custom_answer(field.name, config.custom_answers)
    if value is not None:
        return value, "custom"

    return None, "unmatched"
