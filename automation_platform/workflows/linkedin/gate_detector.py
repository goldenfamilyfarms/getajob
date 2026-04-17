"""Account gate detection.

Extracted from linkedin_pipeline.py. Detects registration fields (Create
Password, Confirm Password, Sign Up, Register) vs application fields (Resume,
Cover Letter) to distinguish login/account-creation gates from actual
application forms.

Validates: Requirements 15.4
"""

from __future__ import annotations

import logging
import re

from playwright.async_api import Page

from automation_platform.workflows.linkedin.linkedin_pipeline import (
    FieldInfo,
    classify_field,
    scan_page_fields,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Gate field patterns — labels that indicate a registration / login wall
# ---------------------------------------------------------------------------

GATE_FIELD_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"create\s+password", re.I),
    re.compile(r"confirm\s+password", re.I),
    re.compile(r"create\s+account", re.I),
    re.compile(r"sign\s+up", re.I),
    re.compile(r"register", re.I),
]

# ---------------------------------------------------------------------------
# Application field keys — classify_field() results that indicate a real
# application form rather than a gate page
# ---------------------------------------------------------------------------

APPLICATION_FIELD_KEYS: set[str] = {"resume", "cover_letter"}


def _best_label(f: FieldInfo) -> str:
    """Extract the best available label from a FieldInfo, priority ordered."""
    return f.label or f.aria_label or f.placeholder or f.name or f.id or ""


async def detect_account_gate(page: Page) -> bool:
    """Detect if the current page is a registration/login wall.

    Scans all visible form fields on *page* and checks whether any label
    matches a gate pattern (e.g. "create password", "sign up").  Returns
    ``True`` only when at least one gate field is found **and** no typical
    application fields (resume upload, cover letter) are present.

    This prevents false positives on application forms that happen to
    contain a "create account" checkbox alongside real application inputs.
    """
    fields = await scan_page_fields(page)

    has_gate_field = False
    has_app_field = False

    for f in fields:
        label = _best_label(f)
        if not label:
            continue

        if not has_gate_field:
            for pat in GATE_FIELD_PATTERNS:
                if pat.search(label):
                    has_gate_field = True
                    logger.debug("Gate field detected: %r matched %r", label, pat.pattern)
                    break

        if not has_app_field:
            key = classify_field(label)
            if key in APPLICATION_FIELD_KEYS:
                has_app_field = True
                logger.debug("Application field detected: %r → %s", label, key)

    if has_gate_field and not has_app_field:
        logger.info("Account gate detected on page")
    elif has_gate_field and has_app_field:
        logger.info(
            "Gate fields found but application fields also present — not a gate"
        )

    return has_gate_field and not has_app_field
