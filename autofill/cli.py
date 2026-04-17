"""CLI entry point for the autofill application.

Provides argparse-based interface with --config, --company, and --job-id
arguments. Orchestrates the full flow: config load → company resolution →
job URL resolution → driver setup → form scan → field fill → report.
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from autofill.companies import (
    COMPANY_PROFILES,
    CompanyProfile,
    get_company_profile,
    prompt_company,
)
from autofill.config import ApplicantConfig, load_config
from autofill.driver import capture_screenshot, setup_driver, switch_to_form, wait_for_page_load
from autofill.dropdowns import select_dropdown, select_dropdown_multi
from autofill.fields import LocatorChain, fill_text_field, upload_file
from autofill.job_id import build_job_url, prompt_job_id
from autofill.report import FillReport, FillResult, export_report_json, print_report
from autofill.scanner import FieldDescriptor, FieldInventory, scan_form

logger = logging.getLogger(__name__)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Auto-fill Greenhouse ATS job applications.",
    )
    parser.add_argument(
        "--config",
        default="applicant_config.json",
        help="Path to applicant config file (default: applicant_config.json)",
    )
    parser.add_argument(
        "--company",
        choices=list(COMPANY_PROFILES),
        help="Target company (datadog or grafana)",
    )
    parser.add_argument(
        "--job-id",
        type=int,
        dest="job_id",
        help="Greenhouse job ID (positive integer)",
    )
    parser.add_argument(
        "--job-url",
        dest="job_url",
        help="Full job application URL (overrides --job-id and config)",
    )
    return parser.parse_args(argv)


def resolve_company(
    cli_company: str | None, config: ApplicantConfig
) -> CompanyProfile:
    """Resolve company profile: CLI arg > config value > interactive prompt."""
    if cli_company:
        logger.info("Company from CLI arg: %s", cli_company)
        return get_company_profile(cli_company)
    if config.company:
        logger.info("Company from config: %s", config.company)
        return get_company_profile(config.company)
    logger.info("No company specified — prompting interactively")
    return prompt_company()


def resolve_job_url(
    cli_job_url: str | None,
    cli_job_id: int | None,
    profile: CompanyProfile,
    config: ApplicantConfig,
) -> str:
    """Resolve job URL: CLI --job-url > CLI --job-id > config.job_url > interactive prompt.

    No interactive prompt when any of the first three sources provides a value.
    """
    if cli_job_url:
        logger.info("Job URL from CLI --job-url: %s", cli_job_url)
        return cli_job_url
    if cli_job_id is not None:
        url = build_job_url(cli_job_id, profile)
        logger.info("Job URL from CLI --job-id: %s", url)
        return url
    if config.job_url:
        logger.info("Job URL from config: %s", config.job_url)
        return config.job_url
    return prompt_job_id(profile, default_url=None)


# ---------------------------------------------------------------------------
# Placeholder field mappings — Task 13 will populate these with real locators
# ---------------------------------------------------------------------------

def _get_datadog_field_mappings(
    config: ApplicantConfig,
) -> list[tuple[LocatorChain, str]]:
    """Return Datadog-specific (LocatorChain, value) pairs for text fields.

    Datadog Greenhouse forms are iframe-based with React Select comboboxes.
    All form inputs are type='text' with autocomplete='off'. Dropdown fields
    (country, work_auth, sponsorship, how_heard, cities, languages) are
    handled separately by _fill_dropdown_answers via config.dropdown_answers.

    Locator strategies derived from the legacy navigate_careers_page.py script.
    """
    mappings: list[tuple[LocatorChain, str]] = [
        (
            LocatorChain("first_name", required=True, strategies=[
                ("id", "first_name"),
            ]),
            config.first_name,
        ),
        (
            LocatorChain("last_name", required=True, strategies=[
                ("id", "last_name"),
            ]),
            config.last_name,
        ),
        (
            LocatorChain("email", required=True, strategies=[
                ("id", "email"),
            ]),
            config.email,
        ),
        (
            LocatorChain("phone", required=True, strategies=[
                ("id", "phone"),
            ]),
            config.phone,
        ),
    ]

    if config.preferred_first_name:
        mappings.append((
            LocatorChain("preferred_first_name", required=False, strategies=[
                ("xpath",
                 "//label[contains(translate(text(),'PREFERRED','preferred'),'preferred')]"
                 "/following::input[1]"),
                ("xpath", "//input[contains(@id, 'preferred')]"),
                ("xpath", "//input[contains(@name, 'preferred')]"),
            ]),
            config.preferred_first_name,
        ))

    if config.linkedin:
        mappings.append((
            LocatorChain("linkedin", required=False, strategies=[
                ("xpath",
                 "//label[contains(translate(text(),'LINKEDIN','linkedin'),'linkedin')]"
                 "/following::input[1]"),
                ("css", "input[autocomplete='url']"),
                ("xpath", "//input[contains(@id, 'linkedin')]"),
            ]),
            config.linkedin,
        ))

    return mappings


def _get_grafana_field_mappings(
    config: ApplicantConfig,
) -> list[tuple[LocatorChain, str]]:
    """Return Grafana-specific (LocatorChain, value) pairs for standard text fields.

    Grafana Greenhouse forms render directly on the page (no iframe).
    Standard fields use simple id-based locators. Location is a React Select
    combobox — handled via dropdown_answers, not here.

    Note: phone country selector (intl-tel-input) is handled separately
    by _handle_phone_country_selector before the phone field is filled.
    """
    mappings: list[tuple[LocatorChain, str]] = [
        (
            LocatorChain("first_name", required=True, strategies=[
                ("id", "first_name"),
                ("name", "first_name"),
            ]),
            config.first_name,
        ),
        (
            LocatorChain("last_name", required=True, strategies=[
                ("id", "last_name"),
                ("name", "last_name"),
            ]),
            config.last_name,
        ),
        (
            LocatorChain("email", required=True, strategies=[
                ("id", "email"),
                ("name", "email"),
            ]),
            config.email,
        ),
        (
            LocatorChain("phone", required=True, strategies=[
                ("id", "phone"),
                ("name", "phone"),
            ]),
            config.phone,
        ),
    ]

    # preferred_name is optional — may not exist on all Grafana postings
    mappings.append((
        LocatorChain("preferred_name", required=False, strategies=[
            ("id", "preferred_name"),
            ("name", "preferred_name"),
        ]),
        config.first_name,  # default to first_name if no separate preferred name
    ))

    return mappings


def _get_standard_field_mappings(
    config: ApplicantConfig,
    profile: CompanyProfile,
) -> list[tuple[LocatorChain, str]]:
    """Return (LocatorChain, value) pairs for standard text fields.

    Delegates to company-specific mapping functions when available,
    falls back to generic Greenhouse field mappings.
    """
    if profile.name == "datadog":
        return _get_datadog_field_mappings(config)
    if profile.name == "grafana":
        return _get_grafana_field_mappings(config)

    # Generic Greenhouse fallback
    mappings: list[tuple[LocatorChain, str]] = [
        (
            LocatorChain("first_name", required=True, strategies=[
                ("id", "first_name"), ("name", "first_name"),
            ]),
            config.first_name,
        ),
        (
            LocatorChain("last_name", required=True, strategies=[
                ("id", "last_name"), ("name", "last_name"),
            ]),
            config.last_name,
        ),
        (
            LocatorChain("email", required=True, strategies=[
                ("id", "email"), ("name", "email"),
            ]),
            config.email,
        ),
        (
            LocatorChain("phone", required=True, strategies=[
                ("id", "phone"), ("name", "phone"),
            ]),
            config.phone,
        ),
    ]

    if config.location:
        mappings.append((
            LocatorChain("location", required=False, strategies=[
                ("id", "location"), ("name", "location"),
                ("id", "job_application_location"),
            ]),
            config.location,
        ))

    if config.linkedin:
        mappings.append((
            LocatorChain("linkedin", required=False, strategies=[
                ("css", "input[autocomplete='url']"),
                ("xpath", "//input[contains(@id, 'linkedin')]"),
                ("xpath", "//input[contains(@name, 'linkedin')]"),
            ]),
            config.linkedin,
        ))

    return mappings

def _build_config_lookup(config: ApplicantConfig) -> dict[str, str]:
    """Build a normalized lookup of all fillable config values.

    Merges top-level string fields, dropdown_answers, and extra_answers
    into a single dict keyed by lowercase normalized names. This is used
    by _auto_fill_remaining to match scanned form fields to config values.

    O(n) where n = total config keys.
    """
    lookup: dict[str, str] = {}

    # Top-level string fields
    field_map: dict[str, str | None] = {
        "first_name": config.first_name,
        "first name": config.first_name,
        "last_name": config.last_name,
        "last name": config.last_name,
        "email": config.email,
        "phone": config.phone,
        "location": config.location,
        "linkedin": config.linkedin,
        "preferred_first_name": config.preferred_first_name,
        "preferred first name": config.preferred_first_name,
        "preferred name": config.preferred_first_name,
        "current_company": config.current_company,
        "current company": config.current_company,
        "country_timezone": config.country_timezone,
        "country and time zone": config.country_timezone,
    }
    for key, val in field_map.items():
        if val:
            lookup[key.lower()] = val

    # dropdown_answers
    if config.dropdown_answers:
        for key, val in config.dropdown_answers.items():
            lookup[key.lower()] = val
            # Also add with underscores replaced by spaces
            lookup[key.lower().replace("_", " ")] = val

    # extra_answers — highest priority, can override anything above
    if config.extra_answers:
        for key, val in config.extra_answers.items():
            lookup[key.lower()] = val
            lookup[key.lower().replace("_", " ")] = val

    return lookup


def _match_field_to_config(
    descriptor: FieldDescriptor,
    lookup: dict[str, str],
) -> str | None:
    """Try to match a scanned field descriptor to a config value.

    Checks label_text, field_id, name, placeholder, aria_label against
    the lookup keys using substring matching.

    Returns the config value if matched, None otherwise.
    O(k * m) where k = number of searchable attributes, m = lookup size.
    """
    searchable = [
        descriptor.label_text,
        descriptor.field_id,
        descriptor.name,
        descriptor.placeholder,
        descriptor.aria_label,
    ]

    for attr in searchable:
        if not attr:
            continue
        attr_lower = attr.lower()
        # Exact match on the attribute itself
        if attr_lower in lookup:
            return lookup[attr_lower]
        # Check if any lookup key is a substring of the attribute
        for key, val in lookup.items():
            if key in attr_lower:
                return val

    return None


def _auto_fill_remaining(
    driver: WebDriver,
    inventory: FieldInventory,
    config: ApplicantConfig,
    filled_names: set[str],
) -> list[FillResult]:
    """Auto-fill any scanned form fields not already handled by explicit mappings.

    For each standard field in the inventory that wasn't already filled,
    tries to match it against config values and fill it. Handles both
    text inputs and select/React Select dropdowns.

    Args:
        driver: Selenium WebDriver instance.
        inventory: Scanned form field inventory.
        config: Applicant configuration.
        filled_names: Set of field_id/name values already filled by explicit mappings.
    """
    lookup = _build_config_lookup(config)
    results: list[FillResult] = []

    for descriptor in inventory.standard_fields:
        # Skip fields already handled by explicit mappings
        field_key = descriptor.field_id or descriptor.name
        if field_key and field_key.lower() in {n.lower() for n in filled_names}:
            continue

        # Skip hidden/submit/button inputs
        if descriptor.field_type in ("hidden", "submit", "button", "file"):
            continue

        value = _match_field_to_config(descriptor, lookup)
        if not value:
            logger.debug(
                "No config match for field: id=%r name=%r label=%r",
                descriptor.field_id,
                descriptor.name,
                descriptor.label_text,
            )
            continue

        field_label = (
            descriptor.label_text
            or descriptor.field_id
            or descriptor.name
            or "unknown"
        )
        logger.info("Auto-fill: matched %r → %r", field_label, value)

        # Build a LocatorChain from the descriptor's attributes
        strategies: list[tuple[str, str]] = []
        if descriptor.field_id:
            strategies.append(("id", descriptor.field_id))
        if descriptor.name:
            strategies.append(("name", descriptor.name))

        if not strategies:
            logger.debug("No usable locator for auto-fill field %r", field_label)
            continue

        # Determine if this is a dropdown (select tag) or text input
        if descriptor.tag == "select":
            try:
                element = driver.find_element(
                    By.ID if descriptor.field_id else By.NAME,
                    descriptor.field_id or descriptor.name or "",
                )
                if "," in value:
                    multi_values = [v.strip() for v in value.split(",")]
                    result = select_dropdown_multi(driver, element, multi_values)
                else:
                    result = select_dropdown(driver, element, value)
                result.field_name = f"auto:{field_label}"
                results.append(result)
            except Exception as exc:
                logger.warning("Auto-fill dropdown failed for %r: %s", field_label, exc)
                results.append(FillResult(
                    field_name=f"auto:{field_label}",
                    status="failed",
                    value_intended=value,
                    error=str(exc),
                ))
        else:
            locators = LocatorChain(
                f"auto:{field_label}",
                required=False,
                strategies=strategies,
            )
            result = fill_text_field(
                driver, value, locators,
                retry_max=config.retry_max,
                backoff=config.retry_backoff,
            )
            results.append(result)

    return results


def _handle_phone_country_selector(
    driver: WebDriver, profile: CompanyProfile
) -> FillResult | None:
    """If the company uses a phone country selector, select US (+1).

    Grafana uses intl-tel-input — click the flag dropdown, then select
    the United States option.
    """
    if not profile.phone_country_selector:
        return None

    logger.info("Selecting phone country code: US (+1)")
    try:
        # intl-tel-input: click the flag container to open the dropdown
        flag_container = driver.find_element(
            By.CSS_SELECTOR, ".iti__flag-container, .intl-tel-input .flag-container"
        )
        flag_container.click()

        # Select United States from the country list
        us_option = driver.find_element(
            By.CSS_SELECTOR, "li[data-country-code='us'], li[data-dial-code='1']"
        )
        us_option.click()

        return FillResult(
            field_name="phone_country",
            status="success",
            value_intended="US (+1)",
            value_actual="US (+1)",
            locator_used="intl-tel-input",
        )
    except Exception as exc:
        logger.warning("Failed to select phone country: %s", exc)
        return FillResult(
            field_name="phone_country",
            status="failed",
            value_intended="US (+1)",
            error=str(exc),
        )


def _fill_grafana_custom_questions(
    driver: WebDriver, config: ApplicantConfig
) -> list[FillResult]:
    """Fill Grafana-specific custom question text fields.

    Uses actual Greenhouse question IDs as primary locators with XPath
    text-matching fallbacks. Only handles text inputs and textareas here —
    React Select dropdowns (sponsorship, non_compete) are handled via
    config.dropdown_answers in _fill_dropdown_answers.

    Question IDs below are from the Grafana Observability Architect posting.
    Other Grafana postings will have different IDs — the fallback XPath
    locators provide resilience for that case.
    """
    results: list[FillResult] = []

    # (field_name, value, locator_strategies)
    # Only text inputs / textareas — React Select fields go through dropdown_answers
    custom_text_fields: list[tuple[str, str | None, list[tuple[str, str]]]] = [
        (
            "current_company",
            config.current_company,
            [
                ("id", "question_15279241004"),
                ("xpath",
                 "//input[contains(@id, 'question_') and "
                 "ancestor::*[contains(., 'Current company')]]"),
            ],
        ),
        (
            "country_timezone",
            config.country_timezone,
            [
                ("id", "question_15279242004"),
                ("xpath",
                 "//input[contains(@id, 'question_') and "
                 "ancestor::*[contains(., 'country and time zone')]]"),
            ],
        ),
        (
            "how_heard",
            (config.dropdown_answers or {}).get("how_heard"),
            [
                ("id", "question_15279244004"),
                ("xpath",
                 "//input[contains(@id, 'question_') and "
                 "ancestor::*[contains(., 'How did you hear')]]"),
            ],
        ),
        (
            "anything_else",
            None,  # no dedicated config field — skip if not available
            [
                ("id", "question_15279245004"),
                ("xpath",
                 "//textarea[contains(@id, 'question_') and "
                 "ancestor::*[contains(., 'anything else')]]"),
            ],
        ),
        (
            "linkedin",
            config.linkedin,
            [
                ("id", "question_15279247004"),
                ("xpath",
                 "//input[contains(@id, 'question_') and "
                 "ancestor::*[contains(., 'LinkedIn')]]"),
            ],
        ),
    ]

    for field_name, value, strategies in custom_text_fields:
        if not value:
            logger.debug(
                "Skipping Grafana custom field %r — no value configured",
                field_name,
            )
            continue
        locators = LocatorChain(field_name, required=False, strategies=strategies)
        result = fill_text_field(driver, value, locators)
        results.append(result)

    return results


def _handle_bot_check(driver: WebDriver) -> FillResult | None:
    """Look for a 'best describes you' bot-check question and select 'human'.

    Searches for a dropdown or select element near text containing
    "best describes you", then selects the option containing "human".
    Returns None if no bot-check question is found.
    """
    logger.debug("Checking for bot-check question")
    try:
        # Look for elements containing "best describes you" text
        candidates = driver.find_elements(
            By.XPATH,
            "//*[contains(translate(text(), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', "
            "'abcdefghijklmnopqrstuvwxyz'), 'best describes you')]",
        )
        if not candidates:
            logger.debug("No bot-check question found")
            return None

        # Find the nearest select or React Select control
        for candidate in candidates:
            parent = candidate.find_element(By.XPATH, "..")
            # Try native select first
            selects = parent.find_elements(By.TAG_NAME, "select")
            if selects:
                result = select_dropdown(driver, selects[0], "human")
                result.field_name = "bot_check"
                return result

            # Try React Select control
            react_controls = parent.find_elements(
                By.CSS_SELECTOR, "[class*='select__control']"
            )
            if react_controls:
                result = select_dropdown(driver, react_controls[0], "human")
                result.field_name = "bot_check"
                return result

        logger.debug("Bot-check text found but no associated dropdown")
        return None
    except Exception as exc:
        logger.warning("Error handling bot-check: %s", exc)
        return FillResult(
            field_name="bot_check",
            status="failed",
            value_intended="human",
            error=str(exc),
        )


def _fill_dropdown_answers(
    driver: WebDriver, config: ApplicantConfig
) -> list[FillResult]:
    """Fill dropdown answers from config.dropdown_answers.

    Iterates each label/ID → value pair, finds the element by label text
    or ID, and uses select_dropdown to interact with it.
    """
    if not config.dropdown_answers:
        logger.debug("No dropdown_answers configured — skipping")
        return []

    results: list[FillResult] = []
    for label_or_id, value in config.dropdown_answers.items():
        logger.info("Filling dropdown %r with %r", label_or_id, value)
        is_multi = "," in value
        try:
            # Try finding by ID first
            elements = driver.find_elements(By.ID, label_or_id)
            if not elements:
                # Try finding by label text → associated element
                elements = driver.find_elements(
                    By.XPATH,
                    f"//label[contains(translate(text(), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', "
                    f"'abcdefghijklmnopqrstuvwxyz'), '{label_or_id.lower()}')]"
                    f"/following-sibling::*[self::select or contains(@class, 'select__control')]"
                    f" | //label[contains(translate(text(), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', "
                    f"'abcdefghijklmnopqrstuvwxyz'), '{label_or_id.lower()}')]"
                    f"/parent::*//*[self::select or contains(@class, 'select__control')]",
                )
            if elements:
                if is_multi:
                    multi_values = [v.strip() for v in value.split(",")]
                    result = select_dropdown_multi(driver, elements[0], multi_values)
                else:
                    result = select_dropdown(driver, elements[0], value)
                result.field_name = f"dropdown:{label_or_id}"
                results.append(result)
            else:
                logger.warning("No element found for dropdown %r", label_or_id)
                results.append(FillResult(
                    field_name=f"dropdown:{label_or_id}",
                    status="failed",
                    value_intended=value,
                    error=f"No element found for label/ID '{label_or_id}'",
                ))
        except Exception as exc:
            logger.warning("Failed to fill dropdown %r: %s", label_or_id, exc)
            results.append(FillResult(
                field_name=f"dropdown:{label_or_id}",
                status="failed",
                value_intended=value,
                error=str(exc),
            ))

    return results


def _fill_eeoc_fields(
    driver: WebDriver, config: ApplicantConfig
) -> list[FillResult]:
    """Fill EEOC demographic fields from config.eeoc.

    If config.eeoc is absent or empty, skip and log.
    Each EEOC key maps to a dropdown on the form.
    """
    if not config.eeoc:
        logger.info("No EEOC values configured — skipping EEOC fields")
        return []

    results: list[FillResult] = []
    # EEOC field label patterns for locating elements
    eeoc_label_map: dict[str, list[str]] = {
        "gender": ["gender"],
        "hispanic_latino": ["hispanic", "latino"],
        "race_ethnicity": ["race", "ethnicity"],
        "veteran_status": ["veteran"],
        "disability_status": ["disability"],
        "transgender_experience": ["transgender"],
    }

    for key, value in config.eeoc.items():
        patterns = eeoc_label_map.get(key, [key])
        logger.info("Filling EEOC field %r with %r", key, value)

        element = None
        for pattern in patterns:
            try:
                # Find select or React Select near label text matching the pattern
                candidates = driver.find_elements(
                    By.XPATH,
                    f"//*[contains(translate(text(), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', "
                    f"'abcdefghijklmnopqrstuvwxyz'), '{pattern}')]"
                    f"/ancestor::*[position()<=3]"
                    f"/descendant::*[self::select or contains(@class, 'select__control')]",
                )
                if candidates:
                    element = candidates[0]
                    break
            except Exception:
                continue

        if element:
            result = select_dropdown(driver, element, value)
            result.field_name = f"eeoc:{key}"
            results.append(result)
        else:
            logger.warning("No element found for EEOC field %r", key)
            results.append(FillResult(
                field_name=f"eeoc:{key}",
                status="failed",
                value_intended=value,
                error=f"No element found for EEOC field '{key}'",
            ))

    return results


def run(argv: list[str] | None = None) -> None:
    """Main orchestration flow.

    1. Parse args + load config
    2. Configure logging
    3. Resolve company + job URL
    4. Setup driver → navigate → switch to form
    5. Scan form fields
    6. Fill standard fields (explicit mappings)
    7. Handle Grafana phone country selector
    8. Fill Grafana custom questions
    9. Fill dropdown answers from config
    10. Handle bot-check question
    11. Fill EEOC fields
    12. Auto-fill remaining fields from config + extra_answers
    13. Upload resume
    14. Generate report
    """
    args = parse_args(argv)

    # --- Load config ---
    config_path = Path(args.config)
    config = load_config(config_path)

    # --- Configure logging ---
    log_level = getattr(logging, config.log_level.upper(), logging.INFO)
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logger.info("Config loaded from %s", config_path)

    # --- Resolve company ---
    profile = resolve_company(args.company, config)
    logger.info("Target company: %s", profile.display_name)

    # --- Resolve job URL ---
    job_url = resolve_job_url(args.job_url, args.job_id, profile, config)
    logger.info("Target URL: %s", job_url)

    # --- Setup driver and navigate ---
    driver = setup_driver()
    results: list[FillResult] = []

    try:
        driver.get(job_url)
        wait_for_page_load(driver, timeout=config.timeout)
        logger.info("Page loaded: %s", job_url)

        # --- Switch to form context (iframe for Datadog, no-op for Grafana) ---
        switch_to_form(driver, profile, timeout=config.timeout)

        # --- Scan form fields ---
        inventory = scan_form(driver)
        logger.info(
            "Form scan complete: %d standard, %d EEOC, %d file inputs",
            len(inventory.standard_fields),
            len(inventory.eeoc_fields),
            len(inventory.file_inputs),
        )

        # --- Fill standard text fields ---
        filled_names: set[str] = set()
        field_mappings = _get_standard_field_mappings(config, profile)
        for locators, value in field_mappings:
            result = fill_text_field(
                driver, value, locators,
                retry_max=config.retry_max,
                backoff=config.retry_backoff,
            )
            results.append(result)
            # Track filled field names for auto-fill dedup
            for _strategy, selector in locators.strategies:
                filled_names.add(selector)
            filled_names.add(locators.field_name)
            logger.info("Field %r: %s", locators.field_name, result.status)

        # --- Grafana: phone country selector before phone fill ---
        phone_country_result = _handle_phone_country_selector(driver, profile)
        if phone_country_result:
            results.append(phone_country_result)

        # --- Grafana: custom questions ---
        if profile.name == "grafana":
            grafana_results = _fill_grafana_custom_questions(driver, config)
            results.extend(grafana_results)

        # --- Dropdown answers from config ---
        dropdown_results = _fill_dropdown_answers(driver, config)
        results.extend(dropdown_results)

        # --- Bot-check question ---
        bot_result = _handle_bot_check(driver)
        if bot_result:
            results.append(bot_result)

        # --- EEOC fields ---
        eeoc_results = _fill_eeoc_fields(driver, config)
        results.extend(eeoc_results)

        # --- Auto-fill remaining fields from config/extra_answers ---
        auto_results = _auto_fill_remaining(driver, inventory, config, filled_names)
        results.extend(auto_results)
        if auto_results:
            logger.info("Auto-fill matched %d additional fields", len(auto_results))

        # --- Upload resume ---
        resume_result = upload_file(
            driver, config.resume_path,
            retry_max=config.retry_max,
            backoff=config.retry_backoff,
        )
        results.append(resume_result)
        logger.info("Resume upload: %s", resume_result.status)

    except Exception:
        logger.exception("Unexpected error during form filling")
        screenshot_path = capture_screenshot(driver)
        if screenshot_path:
            logger.info("Error screenshot saved: %s", screenshot_path)
        driver.quit()
        sys.exit(1)

    # --- Generate report ---
    timestamp = datetime.now(timezone.utc).isoformat()
    report = FillReport(
        job_url=job_url,
        company=profile.display_name,
        timestamp=timestamp,
        results=results,
    )
    print_report(report)

    if config.report_path:
        export_report_json(report, Path(config.report_path))
        logger.info("JSON report written to %s", config.report_path)

    driver.quit()
    logger.info("Done — driver closed")


def main() -> None:
    """Entry point for ``python -m autofill`` or console_scripts."""
    run()


if __name__ == "__main__":
    main()
