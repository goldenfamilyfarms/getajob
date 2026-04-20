"""Form scanner for Playwright MCP accessibility snapshots.

Parses accessibility snapshot trees returned by ``browser_snapshot`` into a
categorised :class:`FieldInventory`.  Each interactive element (textbox,
combobox, listbox, checkbox, radio, file input) is wrapped in a
:class:`~autofill_pw.models.FieldDescriptor` and classified as one of:

* ``standard_field`` – common application fields (name, email, …)
* ``custom_question`` – non-standard questions requiring regex matching
* ``eeoc_field`` – demographic / EEOC questions
* ``file_input`` – file upload controls
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from autofill_pw.models import FieldDescriptor

logger = logging.getLogger(__name__)

# ── Constants ──────────────────────────────────────────────────────────────

EEOC_PATTERNS: list[str] = [
    "gender",
    "race",
    "ethnicity",
    "veteran",
    "disability",
    "hispanic",
    "transgender",
]

INTERACTIVE_ROLES: set[str] = {
    "textbox",
    "combobox",
    "listbox",
    "checkbox",
    "radio",
}

# Standard field keywords used to distinguish standard_field from
# custom_question.  If the label contains any of these (case-insensitive),
# the field is classified as standard_field.
_STANDARD_KEYWORDS: list[str] = [
    "first name",
    "last name",
    "full name",
    "legal name",
    "preferred name",
    "email",
    "phone number",
    "mobile phone",
    "phone extension",
    "phone",
    "city",
    "state",
    "province",
    "zip",
    "postal",
    "address",
    "country",
    "linkedin",
    "resume",
    "cover letter",
    "location",
    "preferred location",
    "how did you hear",
    "compensation",
    "salary",
]

# Workday-specific interactive selectors for custom dropdown controls.
WORKDAY_INTERACTIVE_SELECTORS: list[str] = [
    'button[aria-haspopup="listbox"]',  # Workday custom dropdowns
]


# ── Data model ─────────────────────────────────────────────────────────────

@dataclass
class FieldInventory:
    """Categorised collection of form fields extracted from a snapshot."""

    standard_fields: list[FieldDescriptor] = field(default_factory=list)
    custom_questions: list[FieldDescriptor] = field(default_factory=list)
    eeoc_fields: list[FieldDescriptor] = field(default_factory=list)
    file_inputs: list[FieldDescriptor] = field(default_factory=list)


# ── Classification ─────────────────────────────────────────────────────────

def classify_field(name: str) -> str:
    """Classify a field by its label text.

    Returns
    -------
    str
        ``"eeoc_field"`` if the label contains any EEOC pattern
        (case-insensitive), ``"standard_field"`` if it contains a standard
        keyword, otherwise ``"custom_question"``.

    Note
    ----
    File-input classification is handled by :func:`scan_form` based on the
    element's *role*, not the label text.  This function never returns
    ``"file_input"``.
    """
    lower = name.lower()

    # EEOC check first – takes priority
    if any(pattern in lower for pattern in EEOC_PATTERNS):
        return "eeoc_field"

    # Standard keyword check
    if any(kw in lower for kw in _STANDARD_KEYWORDS):
        return "standard_field"

    return "custom_question"


# ── Snapshot traversal ─────────────────────────────────────────────────────

def _is_workday_dropdown(node: dict) -> bool:
    """Return True if *node* is a Workday-style button dropdown.

    Workday uses ``button[aria-haspopup="listbox"]`` instead of native
    ``<select>`` elements.  In accessibility snapshots these appear as
    nodes with ``role="button"`` and a ``data-automation-id`` attribute,
    or with ``aria-haspopup`` set to ``"listbox"``.

    The honeypot field ``data-automation-id="beecatcher"`` is explicitly
    excluded.
    """
    role = node.get("role", "").lower()
    if role != "button":
        return False

    attrs = node.get("attributes", {})
    automation_id = attrs.get("data-automation-id", "")

    # Never fill the Workday honeypot field.
    if automation_id == "beecatcher":
        return False

    haspopup = attrs.get("aria-haspopup", node.get("haspopup", ""))
    if haspopup == "listbox":
        return True

    # Workday buttons with a data-automation-id that look like form
    # controls (e.g. country, state selectors).
    if automation_id and automation_id not in ("click_filter",):
        return True

    return False


def _traverse(node: dict, results: list[FieldDescriptor]) -> None:
    """Recursively walk the accessibility snapshot tree.

    Collects interactive elements into *results*.  Also detects
    Workday-specific button-dropdown controls and treats them as
    combobox fields.
    """
    role = node.get("role", "")
    name = node.get("name", "")
    value = node.get("value")
    ref = node.get("ref", "")

    # File inputs are identified by role containing "file" or by the
    # node having a role of "button" with a name suggesting file upload.
    # In Playwright accessibility snapshots, file inputs typically appear
    # with a role that is not in INTERACTIVE_ROLES but can be detected.
    if role in INTERACTIVE_ROLES:
        field_type = classify_field(name)
        results.append(
            FieldDescriptor(
                role=role,
                name=name,
                value=value,
                ref=ref,
                field_type=field_type,
            )
        )
    elif _is_workday_dropdown(node):
        # Treat Workday button-dropdowns as combobox fields.
        field_type = classify_field(name)
        results.append(
            FieldDescriptor(
                role="combobox",
                name=name,
                value=value,
                ref=ref,
                field_type=field_type,
            )
        )
    elif _is_file_input(node):
        results.append(
            FieldDescriptor(
                role=role,
                name=name,
                value=value,
                ref=ref,
                field_type="file_input",
            )
        )

    # Recurse into children
    for child in node.get("children", []):
        if isinstance(child, dict):
            _traverse(child, results)


def _is_file_input(node: dict) -> bool:
    """Return True if *node* represents a file upload control.

    Playwright accessibility snapshots may represent file inputs with
    various role strings.  We check for common indicators.
    """
    role = node.get("role", "").lower()
    name = node.get("name", "").lower()

    # Direct role match
    if role in ("file", "fileinput", "file input"):
        return True

    # Some snapshots use a generic "textbox" or "button" with a name
    # hinting at file upload – but we only use explicit role-based
    # detection here to avoid false positives.  The "button" + name
    # heuristic is intentionally narrow.
    if role == "button" and any(
        kw in name for kw in ("upload", "attach", "choose file", "browse")
    ):
        return True

    return False


def scan_form(snapshot: dict) -> FieldInventory:
    """Parse an accessibility snapshot into a categorised field inventory.

    Parameters
    ----------
    snapshot : dict
        The accessibility tree returned by ``browser_snapshot``.

    Returns
    -------
    FieldInventory
        Fields sorted into ``standard_fields``, ``custom_questions``,
        ``eeoc_fields``, and ``file_inputs``.
    """
    descriptors: list[FieldDescriptor] = []
    _traverse(snapshot, descriptors)

    if not descriptors:
        logger.warning("No interactive form elements found in snapshot")
        return FieldInventory()

    inventory = FieldInventory()
    for fd in descriptors:
        if fd.field_type == "file_input":
            inventory.file_inputs.append(fd)
        elif fd.field_type == "eeoc_field":
            inventory.eeoc_fields.append(fd)
        elif fd.field_type == "standard_field":
            inventory.standard_fields.append(fd)
        else:
            inventory.custom_questions.append(fd)

    logger.info(
        "Inventory: %d standard, %d custom, %d EEOC, %d file inputs",
        len(inventory.standard_fields),
        len(inventory.custom_questions),
        len(inventory.eeoc_fields),
        len(inventory.file_inputs),
    )
    return inventory
