"""Form scanner and field inventory.

Discovers and catalogs all form fields within a Greenhouse form.
Provides FieldDescriptor, FieldInventory dataclasses, EEOC pattern
classifier, scan_form, and JSON round-trip serialization.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field

from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement

logger = logging.getLogger(__name__)

EEOC_PATTERNS: list[str] = [
    "gender",
    "race",
    "ethnicity",
    "veteran",
    "disability",
    "hispanic",
    "transgender",
]


@dataclass
class FieldDescriptor:
    """Metadata for a single form element."""

    tag: str                    # "input", "select", "textarea"
    field_id: str | None
    name: str | None
    field_type: str | None      # "text", "email", "tel", "file", etc.
    autocomplete: str | None
    placeholder: str | None
    aria_label: str | None
    label_text: str | None
    is_eeoc: bool = False


@dataclass
class FieldInventory:
    """Categorized collection of form fields."""

    standard_fields: list[FieldDescriptor] = field(default_factory=list)
    eeoc_fields: list[FieldDescriptor] = field(default_factory=list)
    file_inputs: list[FieldDescriptor] = field(default_factory=list)


def classify_eeoc(descriptor: FieldDescriptor) -> bool:
    """Determine whether a field is an EEOC demographic field.

    Checks if any EEOC_PATTERNS token appears (case-insensitive) in the
    field's label_text, field_id, or name.

    O(k) per call where k = len(EEOC_PATTERNS).
    """
    searchable = " ".join(
        (v or "").lower()
        for v in (descriptor.label_text, descriptor.field_id, descriptor.name)
    )
    return any(pattern in searchable for pattern in EEOC_PATTERNS)


def _get_label_text(driver: WebDriver, element: WebElement) -> str | None:
    """Resolve the label text for a form element.

    Strategy:
    1. If the element has an id, look for ``<label for="id">``.
    2. Otherwise, check if the element is nested inside a ``<label>``.
    """
    element_id = element.get_attribute("id")
    if element_id:
        try:
            label = driver.find_element(
                By.CSS_SELECTOR, f"label[for='{element_id}']"
            )
            text = label.text.strip()
            if text:
                return text
        except Exception:
            pass

    # Fallback: walk up to a parent <label>
    try:
        parent_label = element.find_element(By.XPATH, "ancestor::label")
        text = parent_label.text.strip()
        if text:
            return text
    except Exception:
        pass

    return None


def _build_descriptor(driver: WebDriver, element: WebElement) -> FieldDescriptor:
    """Extract metadata from a single form element and classify it."""
    tag = element.tag_name.lower()
    field_id = element.get_attribute("id") or None
    name = element.get_attribute("name") or None
    field_type = element.get_attribute("type") if tag == "input" else None
    autocomplete = element.get_attribute("autocomplete") or None
    placeholder = element.get_attribute("placeholder") or None
    aria_label = element.get_attribute("aria-label") or None
    label_text = _get_label_text(driver, element)

    descriptor = FieldDescriptor(
        tag=tag,
        field_id=field_id,
        name=name,
        field_type=field_type,
        autocomplete=autocomplete,
        placeholder=placeholder,
        aria_label=aria_label,
        label_text=label_text,
    )
    descriptor.is_eeoc = classify_eeoc(descriptor)
    return descriptor


def scan_form(driver: WebDriver) -> FieldInventory:
    """Enumerate all input/select/textarea elements and classify them.

    Returns a FieldInventory with fields sorted into standard_fields,
    eeoc_fields, and file_inputs.
    """
    elements = driver.find_elements(By.CSS_SELECTOR, "input, select, textarea")
    logger.info("FormScanner found %d elements", len(elements))

    inventory = FieldInventory()

    for element in elements:
        try:
            descriptor = _build_descriptor(driver, element)
        except Exception:
            logger.warning(
                "Failed to build descriptor for element, skipping",
                exc_info=True,
            )
            continue

        if descriptor.field_type == "file":
            inventory.file_inputs.append(descriptor)
        elif descriptor.is_eeoc:
            inventory.eeoc_fields.append(descriptor)
        else:
            inventory.standard_fields.append(descriptor)

    logger.info(
        "Inventory: %d standard, %d EEOC, %d file inputs",
        len(inventory.standard_fields),
        len(inventory.eeoc_fields),
        len(inventory.file_inputs),
    )
    return inventory


def serialize_inventory(inventory: FieldInventory) -> str:
    """Serialize a FieldInventory to a JSON string."""
    return json.dumps(asdict(inventory), indent=2)


def deserialize_inventory(json_str: str) -> FieldInventory:
    """Deserialize a JSON string to a FieldInventory."""
    data = json.loads(json_str)
    return FieldInventory(
        standard_fields=[FieldDescriptor(**f) for f in data["standard_fields"]],
        eeoc_fields=[FieldDescriptor(**f) for f in data["eeoc_fields"]],
        file_inputs=[FieldDescriptor(**f) for f in data["file_inputs"]],
    )
