"""Generic form filler — detects fields on any job application page and fills them.

Migrated from pw_autofill/filler.py. Uses heuristic label/placeholder/aria
matching to work across arbitrary ATS platforms (Greenhouse, Lever, Ashby,
Workday, custom, etc.).

Strategy:
1. Scan all visible input/select/textarea/combobox elements
2. Match each to applicant config via label text, placeholder, name, id
3. Fill matched fields (text, combobox, dropdown)
4. Match remaining fields against custom_answers regex patterns
5. Upload resume if file input found

Uses the platform's core RetryHandler for retry logic instead of manual
retry loops.

Validates: Requirements 1.4, 15.1, 15.3, 15.5
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path

from playwright.async_api import Page

from automation_platform.core.retry import RetryHandler, StepResult, WorkflowStatus
from automation_platform.workflows.linkedin.applicant import ApplicantConfig
from automation_platform.workflows.linkedin.fields import (
    FieldLocator,
    LocatorStrategy,
    fill_text_field,
    upload_file,
    select_dropdown,
)
from automation_platform.workflows.linkedin.report_models import FillReport, FillResult

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Field matching patterns — maps regex patterns to config attribute names
# ---------------------------------------------------------------------------
FIELD_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bfirst[\s_-]*name\b", re.I), "first_name"),
    (re.compile(r"\blast[\s_-]*name\b", re.I), "last_name"),
    (re.compile(r"\bfull[\s_-]*name\b", re.I), "full_name"),
    (re.compile(r"\be[\s_-]*mail\b", re.I), "email"),
    (re.compile(r"\bphone\b|\bmobile\b|\bcell\b", re.I), "phone"),
    (re.compile(r"\blinkedin\b", re.I), "linkedin"),
    (re.compile(r"\bcurrent[\s_-]*company\b|\bemployer\b", re.I), "current_company"),
    (re.compile(r"\bcurrent[\s_-]*title\b|\bjob[\s_-]*title\b", re.I), "current_title"),
    (re.compile(r"\bpreferred[\s_-]*name\b", re.I), "first_name"),
]

# Fields that should NOT be matched by custom_answers (already handled above)
_SKIP_CUSTOM_LABELS = re.compile(
    r"first.name|last.name|full.name|e.?mail|phone|mobile|resume|cv|"
    r"current.company|employer|preferred.name|country",
    re.I,
)


def _get_config_value(config: ApplicantConfig, attr: str) -> str | None:
    """Resolve a config attribute name to its value."""
    if attr == "full_name":
        return f"{config.first_name} {config.last_name}"
    return getattr(config, attr, None) or None


def _match_custom_answer(label: str, custom_answers: dict[str, str]) -> str | None:
    """Match a field label against custom_answers regex keys. Return answer or None."""
    for pattern_str, answer in custom_answers.items():
        if re.search(pattern_str, label, re.IGNORECASE):
            return answer
    return None


async def _scan_all_fields(page: Page) -> list[dict]:
    """Scan all visible form fields and return metadata for each.

    Queries native inputs AND div[role=combobox] elements (Greenhouse dropdowns).
    For each element, walks up the DOM to find the nearest label text from:
    - <label for="id">
    - parent <label>
    - aria-labelledby
    - Greenhouse parent container with label/legend/header class
    - Nearest preceding sibling or parent div containing question text
    """
    return await page.evaluate("""() => {
        const fields = [];

        function extractLabel(el) {
            let labelText = '';
            // 1. <label for="id">
            const id = el.id;
            if (id) {
                const label = document.querySelector(`label[for='${id}']`);
                if (label) labelText = label.textContent.trim();
            }
            // 2. Ancestor <label>
            if (!labelText) {
                const parent = el.closest('label');
                if (parent) labelText = parent.textContent.trim();
            }
            // 3. aria-labelledby
            if (!labelText) {
                const labelledBy = el.getAttribute('aria-labelledby');
                if (labelledBy) {
                    const labelEl = document.getElementById(labelledBy);
                    if (labelEl) labelText = labelEl.textContent.trim();
                }
            }
            // 4. aria-label on the element itself
            if (!labelText) {
                const ariaLabel = el.getAttribute('aria-label');
                if (ariaLabel) labelText = ariaLabel.trim();
            }
            // 5. Greenhouse: parent container with label/legend/header
            if (!labelText) {
                const container = el.closest('[class*="field"]') || el.parentElement;
                if (container) {
                    const lbl = container.querySelector(
                        '[class*="label"], legend, [class*="header"]'
                    );
                    if (lbl) labelText = lbl.textContent.trim();
                }
            }
            // 6. Greenhouse combobox: walk up to find the question text div.
            //    Structure: div(question text) > div > div[role=combobox]
            //    Walk up max 4 levels looking for a div whose direct text
            //    content looks like a question/label (>5 chars, not just whitespace).
            if (!labelText) {
                let node = el.parentElement;
                for (let i = 0; i < 4 && node; i++) {
                    // Check for a child div/span that contains the label text
                    // but is NOT the combobox itself
                    for (const child of node.children) {
                        if (child === el || child.contains(el)) continue;
                        if (child.getAttribute('role') === 'combobox') continue;
                        const txt = child.textContent.trim();
                        if (txt.length > 3 && txt.length < 200) {
                            labelText = txt;
                            break;
                        }
                    }
                    if (labelText) break;
                    node = node.parentElement;
                }
            }
            return labelText;
        }

        // --- Native inputs, selects, textareas ---
        const nativeEls = document.querySelectorAll('input, select, textarea');
        nativeEls.forEach((el, idx) => {
            const type = (el.type || '').toLowerCase();
            if (type === 'hidden' || type === 'submit' || type === 'button') return;
            if (el.offsetParent === null && type !== 'file') return;

            fields.push({
                tag: el.tagName.toLowerCase(),
                id: el.id || null,
                name: el.name || null,
                type: type,
                placeholder: el.placeholder || null,
                label: extractLabel(el) || null,
                aria_label: el.getAttribute('aria-label') || null,
                autocomplete: el.getAttribute('autocomplete') || null,
                role: el.getAttribute('role') || null,
                index: idx,
            });
        });

        // --- Greenhouse combobox divs (role=combobox) ---
        const comboboxes = document.querySelectorAll('[role="combobox"]');
        comboboxes.forEach((el, idx) => {
            // Skip if already captured as a native input above
            if (el.tagName.toLowerCase() === 'input') return;
            if (el.offsetParent === null) return;

            fields.push({
                tag: el.tagName.toLowerCase(),
                id: el.id || null,
                name: el.getAttribute('name') || null,
                type: 'combobox',
                placeholder: null,
                label: extractLabel(el) || null,
                aria_label: el.getAttribute('aria-label') || null,
                autocomplete: el.getAttribute('autocomplete') || null,
                role: 'combobox',
                index: 1000 + idx,
            });
        });

        return fields;
    }""")


async def _scan_and_match_fields(
    page: Page,
    config: ApplicantConfig,
) -> list[tuple[dict, str, str]]:
    """Scan visible form fields and match them to config values.

    Returns list of (element_info, config_attr, config_value) tuples.
    """
    fields_data = await _scan_all_fields(page)

    matched: list[tuple[dict, str, str]] = []
    matched_attrs: set[str] = set()

    for field_info in fields_data:
        if field_info["type"] == "file":
            continue

        searchable_parts = [
            field_info.get("label") or "",
            field_info.get("id") or "",
            field_info.get("name") or "",
            field_info.get("placeholder") or "",
            field_info.get("aria_label") or "",
            field_info.get("autocomplete") or "",
        ]
        searchable = " ".join(searchable_parts).lower()

        if not searchable.strip():
            continue

        for pattern, attr in FIELD_PATTERNS:
            if attr in matched_attrs:
                continue
            if pattern.search(searchable):
                value = _get_config_value(config, attr)
                if value:
                    matched.append((field_info, attr, value))
                    matched_attrs.add(attr)
                    break

    return matched


async def _fill_greenhouse_combobox(
    page: Page,
    label_text: str,
    value: str,
    element_id: str | None = None,
) -> FillResult:
    """Fill a Greenhouse-style combobox (aria role=combobox with flyout options).

    These are the Select... dropdowns used for Yes/No, EEO, etc.
    Strategy: find the combobox by id (preferred) or aria-label, click to open,
    type to filter, then select the matching option.

    Uses Playwright's get_by_role for option selection (not CSS :has-text)
    to avoid issues with special characters in option text.
    """
    field_name = label_text[:60]
    try:
        combo = None

        # Preferred: find by element id (most reliable)
        if element_id:
            # Use attribute selector — CSS #id fails when id starts with a digit
            combo = page.locator(f'[id="{element_id}"]')
            if await combo.count() == 0:
                combo = None

        # Fallback: aria-label attribute selector
        if not combo:
            escaped_label = label_text[:40].replace('"', '\\"')
            combo = page.locator(
                f'[role="combobox"][aria-label*="{escaped_label}"]'
            )
            if await combo.count() == 0:
                combo = None

        # Fallback: get_by_role with regex
        if not combo:
            combo = page.get_by_role(
                "combobox", name=re.compile(re.escape(label_text[:40]), re.I)
            )
            if await combo.count() == 0:
                return FillResult(
                    field_name=field_name, status="skipped",
                    value_intended=value,
                    error=f"Combobox not found for: {label_text[:60]}",
                )

        # Click to open the flyout
        await combo.first.click()
        await asyncio.sleep(0.4)

        # Type to filter options
        await combo.first.fill(value)
        await asyncio.sleep(0.6)

        # Find the matching option using get_by_role to scope to the correct
        # listbox — avoids matching phone country code options or other
        # unrelated [role=option] elements elsewhere in the DOM.
        # Scope: find the nearest listbox that appeared after clicking.
        option = page.get_by_role("option", name=re.compile(f"^{re.escape(value)}$", re.I))
        if await option.count() > 0:
            await option.first.click()
            await asyncio.sleep(0.3)
            return FillResult(
                field_name=field_name, status="success",
                value_intended=value, locator_used="greenhouse_combobox",
            )

        # Fallback: try partial match via get_by_role with substring
        option_partial = page.get_by_role("option", name=re.compile(re.escape(value), re.I))
        if await option_partial.count() > 0:
            await option_partial.first.click()
            await asyncio.sleep(0.3)
            return FillResult(
                field_name=field_name, status="success",
                value_intended=value, locator_used="greenhouse_combobox (partial)",
            )

        # Last resort: press Enter to select first filtered option
        await combo.first.press("Enter")
        await asyncio.sleep(0.3)
        return FillResult(
            field_name=field_name, status="success",
            value_intended=value, locator_used="greenhouse_combobox (enter)",
        )

    except Exception as exc:
        return FillResult(
            field_name=field_name, status="failed",
            value_intended=value, error=str(exc),
        )


async def _fill_custom_questions(
    page: Page,
    config: ApplicantConfig,
    already_filled: set[str],
) -> list[FillResult]:
    """Match remaining unfilled fields against custom_answers patterns.

    Handles both text inputs and Greenhouse combobox dropdowns.
    """
    results: list[FillResult] = []
    if not config.custom_answers:
        return results

    fields_data = await _scan_all_fields(page)
    logger.info("Custom scan found %d total fields", len(fields_data))

    for field_info in fields_data:
        if field_info["type"] == "file":
            continue

        # Build the best label from available metadata
        label = (
            field_info.get("label")
            or field_info.get("aria_label")
            or field_info.get("placeholder")
            or ""
        ).strip()
        if not label:
            continue

        # Skip fields we already filled via FIELD_PATTERNS
        if _SKIP_CUSTOM_LABELS.search(label):
            continue
        if label in already_filled:
            continue

        answer = _match_custom_answer(label, config.custom_answers)
        if answer is None:
            logger.debug("No custom match for: %r", label)
            continue

        # Skip empty answers (user explicitly wants to leave blank)
        if answer == "":
            already_filled.add(label)
            continue

        already_filled.add(label)
        field_name = label[:60]

        # Determine field type and fill accordingly
        is_combobox = (
            field_info.get("role") == "combobox"
            or field_info.get("type") == "combobox"
        )
        tag = field_info["tag"]

        if is_combobox:
            # Use element id for reliable combobox lookup, fall back to aria_label
            combo_label = field_info.get("aria_label") or label
            result = await _fill_greenhouse_combobox(
                page, combo_label, answer, element_id=field_info.get("id"),
            )
            results.append(result)
        elif tag == "select":
            loc = page.locator(f"#{field_info['id']}" if field_info.get("id")
                               else f"[name='{field_info['name']}']")
            result = await select_dropdown(page, loc, answer)
            result.field_name = field_name
            results.append(result)
        else:
            # Text input or textarea
            strategies: list[LocatorStrategy] = []
            if field_info.get("id"):
                strategies.append(LocatorStrategy("id", field_info["id"]))
            if field_info.get("name"):
                strategies.append(LocatorStrategy("name", field_info["name"]))
            if field_info.get("placeholder"):
                strategies.append(LocatorStrategy("placeholder", field_info["placeholder"]))
            if field_info.get("aria_label"):
                strategies.append(LocatorStrategy("label", field_info["aria_label"]))
            if not strategies and label:
                strategies.append(LocatorStrategy("label", label))

            locator = FieldLocator(
                field_name=field_name,
                required=False,
                strategies=strategies,
            )
            result = await fill_text_field(page, answer, locator)
            results.append(result)

        status_icon = "✓" if result.status == "success" else "✗"
        logger.info("[%s] custom: %s → %s", status_icon, field_name, result.status)

    return results


async def _click_submit(page: Page) -> FillResult:
    """Find and click the submit button on the application form.

    Searches for common submit button patterns across ATS platforms:
    - button[type=submit] or input[type=submit]
    - Buttons with text like "Submit Application", "Apply", "Submit"
    - Greenhouse-specific submit buttons
    """
    # Ordered list of selectors to try, most specific first
    submit_selectors = [
        # Greenhouse
        ("css", "button#submit_app"),
        ("css", "input#submit_app"),
        ("css", "button[type='submit']"),
        ("css", "input[type='submit']"),
        # Generic text-based
        ("role", "Submit Application"),
        ("role", "Submit application"),
        ("role", "Submit"),
        ("role", "Apply Now"),
        ("role", "Apply"),
        # Fallback CSS
        ("css", "button[class*='submit']"),
        ("css", "button[data-action='submit']"),
    ]

    for method, value in submit_selectors:
        try:
            if method == "css":
                btn = page.locator(value)
            else:
                btn = page.get_by_role("button", name=value)

            if await btn.count() > 0 and await btn.first.is_visible():
                await btn.first.scroll_into_view_if_needed()
                await asyncio.sleep(0.3)
                await btn.first.click()
                logger.info("Clicked submit: %s=%s", method, value)

                # Wait for navigation or confirmation
                await asyncio.sleep(3)

                return FillResult(
                    field_name="submit",
                    status="success",
                    value_intended="submit",
                    locator_used=f"{method}={value}",
                )
        except Exception as exc:
            logger.debug("Submit attempt failed (%s=%s): %s", method, value, exc)
            continue

    return FillResult(
        field_name="submit",
        status="manual_attention",
        value_intended="submit",
        error="No submit button found",
    )


async def _submit_with_retry(
    page: Page,
    retry_handler: RetryHandler,
) -> FillResult:
    """Submit the application form using core RetryHandler for retry logic.

    Wraps ``_click_submit`` in the platform's RetryHandler so transient
    failures (e.g. button not yet visible, navigation timeout) are retried
    with exponential backoff.
    """

    async def _attempt_submit() -> StepResult:
        result = await _click_submit(page)
        if result.status == "success":
            return StepResult(
                status=WorkflowStatus.SUCCESS,
                message="Submit clicked successfully",
                data={"locator_used": result.locator_used},
            )
        if result.status == "manual_attention":
            # Not retryable — no submit button found at all
            return StepResult(
                status=WorkflowStatus.USER_INPUT_REQUIRED,
                message=result.error or "No submit button found",
            )
        # Treat other failures as retryable
        return StepResult(
            status=WorkflowStatus.RETRYABLE_FAILURE,
            message=result.error or "Submit failed",
        )

    step_result = await retry_handler.execute(_attempt_submit, "click_submit")

    if step_result.status == WorkflowStatus.SUCCESS:
        return FillResult(
            field_name="submit",
            status="success",
            value_intended="submit",
            locator_used=(step_result.data or {}).get("locator_used", ""),
            attempts=step_result.attempts,
        )
    if step_result.status == WorkflowStatus.USER_INPUT_REQUIRED:
        return FillResult(
            field_name="submit",
            status="manual_attention",
            value_intended="submit",
            error=step_result.message,
            attempts=step_result.attempts,
        )
    # FAILED after retries exhausted
    return FillResult(
        field_name="submit",
        status="failed",
        value_intended="submit",
        error=step_result.message,
        attempts=step_result.attempts,
    )


async def _upload_resume_with_retry(
    page: Page,
    resume_path: str,
    retry_handler: RetryHandler,
) -> FillResult:
    """Upload resume using core RetryHandler for retry logic.

    Wraps ``upload_file`` in the platform's RetryHandler so transient
    failures (e.g. file input not yet rendered) are retried with
    exponential backoff.
    """

    async def _attempt_upload() -> StepResult:
        result = await upload_file(page, resume_path, retry_max=1, retry_delay=0)
        if result.status == "success":
            return StepResult(
                status=WorkflowStatus.SUCCESS,
                message="Resume uploaded",
                data={"value_actual": result.value_actual or ""},
            )
        if result.status == "manual_attention":
            # File input exists but no confirmation — retryable
            return StepResult(
                status=WorkflowStatus.RETRYABLE_FAILURE,
                message=result.error or "Upload unconfirmed",
            )
        # Hard failure (file not found, etc.)
        if result.error and "File not found" in result.error:
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=result.error,
            )
        return StepResult(
            status=WorkflowStatus.RETRYABLE_FAILURE,
            message=result.error or "Upload failed",
        )

    step_result = await retry_handler.execute(_attempt_upload, "upload_resume")

    if step_result.status == WorkflowStatus.SUCCESS:
        return FillResult(
            field_name="resume",
            status="success",
            value_intended=resume_path,
            value_actual=(step_result.data or {}).get("value_actual", ""),
            locator_used="input[type='file']",
            attempts=step_result.attempts,
        )
    return FillResult(
        field_name="resume",
        status="failed" if step_result.status == WorkflowStatus.FAILED else "manual_attention",
        value_intended=resume_path,
        error=step_result.message,
        attempts=step_result.attempts,
    )


# ---------------------------------------------------------------------------
# Manual intervention + config persistence
# ---------------------------------------------------------------------------


def _save_custom_answer_to_config(
    config_path: Path | str | None,
    field_label: str,
    answer: str,
) -> None:
    """Persist a new custom_answer entry to the applicant's JSON config.

    Reads the JSON file, adds/updates the ``custom_answers`` dict with a
    regex pattern derived from the field label, and writes it back.

    Parameters
    ----------
    config_path:
        Path to the applicant's JSON config file (e.g. ``andre_applicant_config.json``).
    field_label:
        The field label text from the form.
    answer:
        The user's answer to save.
    """
    if not config_path:
        logger.debug("No config_path — skipping answer persistence")
        return

    config_path = Path(config_path)
    if not config_path.exists():
        logger.warning("Config file not found: %s — skipping save", config_path)
        return

    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Could not read config %s: %s", config_path, exc)
        return

    if "custom_answers" not in data:
        data["custom_answers"] = {}

    # Build a regex pattern from the label: escape special chars, collapse
    # whitespace into \s+, make case-insensitive-friendly
    pattern = re.sub(r"\s+", r".*", re.escape(field_label.strip().lower()))
    # Avoid overwriting existing patterns that already match this label
    for existing_pattern in data["custom_answers"]:
        try:
            if re.search(existing_pattern, field_label, re.IGNORECASE):
                # Update the existing pattern's answer instead of adding a new one
                data["custom_answers"][existing_pattern] = answer
                logger.info(
                    "Updated existing custom_answer pattern %r → %r in %s",
                    existing_pattern, answer, config_path.name,
                )
                config_path.write_text(
                    json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )
                return
        except re.error:
            continue

    # No existing pattern matched — add a new one
    data["custom_answers"][pattern] = answer
    config_path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    logger.info(
        "Saved new custom_answer %r → %r to %s",
        pattern, answer, config_path.name,
    )


async def _get_dropdown_options(page: Page, field_info: dict) -> list[str]:
    """Extract available options from a select or combobox field.

    For ``<select>`` elements, reads ``<option>`` text values.
    For combobox elements, clicks to open the flyout and reads visible options.

    Returns a list of option strings (may be empty if extraction fails).
    """
    tag = field_info.get("tag", "")
    field_type = field_info.get("type", "")
    is_combobox = field_info.get("role") == "combobox" or field_type == "combobox"

    if tag == "select":
        # Native <select> — extract <option> text via JS
        sel = f"#{field_info['id']}" if field_info.get("id") else f"[name='{field_info.get('name', '')}']"
        try:
            options = await page.eval_on_selector(
                sel,
                "el => Array.from(el.options).map(o => o.text.trim()).filter(t => t && t !== 'Select...' && t !== 'Please select')",
            )
            return options
        except Exception:
            return []

    if is_combobox:
        # Greenhouse-style combobox — click to open, read options
        try:
            combo = None
            if field_info.get("id"):
                combo = page.locator(f'[id="{field_info["id"]}"]')
            elif field_info.get("aria_label"):
                combo = page.locator(f'[role="combobox"][aria-label*="{field_info["aria_label"][:40]}"]')

            if combo and await combo.count() > 0:
                await combo.first.click()
                await asyncio.sleep(0.5)
                # Read visible options
                option_els = page.get_by_role("option")
                count = await option_els.count()
                options = []
                for i in range(min(count, 20)):  # Cap at 20
                    text = await option_els.nth(i).inner_text()
                    if text.strip():
                        options.append(text.strip())
                # Press Escape to close the flyout
                await page.keyboard.press("Escape")
                await asyncio.sleep(0.3)
                return options
        except Exception:
            pass

    return []


async def _prompt_and_fill_unfilled_fields(
    page: Page,
    config: ApplicantConfig,
    already_filled: set[str],
    config_path: Path | str | None = None,
) -> list[FillResult]:
    """Scan for unfilled fields and prompt the user for each one.

    For each unfilled field:
    1. Show the field label (and dropdown options if applicable)
    2. Accept user input from the terminal
    3. Fill the field on the page
    4. Save the answer to the applicant's config JSON for future runs

    Parameters
    ----------
    page:
        Playwright page with the form.
    config:
        Current applicant config.
    already_filled:
        Set of field labels already filled by auto-fill phases.
    config_path:
        Path to the applicant's JSON config file for persisting answers.

    Returns
    -------
    list[FillResult]
        Results for each manually filled field.
    """
    results: list[FillResult] = []
    fields_data = await _scan_all_fields(page)

    unfilled: list[dict] = []
    for field_info in fields_data:
        if field_info["type"] in ("file", "hidden", "submit", "button"):
            continue

        label = (
            field_info.get("label")
            or field_info.get("aria_label")
            or field_info.get("placeholder")
            or ""
        ).strip()
        if not label:
            continue
        if label in already_filled:
            continue
        if _SKIP_CUSTOM_LABELS.search(label):
            continue

        # Check if the field already has a value
        has_value = False
        try:
            if field_info.get("id"):
                val = await page.eval_on_selector(
                    f'[id="{field_info["id"]}"]',
                    "el => el.value || el.textContent || ''",
                )
                has_value = bool(val.strip())
        except Exception:
            pass

        if not has_value:
            unfilled.append(field_info)

    if not unfilled:
        return results

    print(f"\n{'─' * 50}")
    print(f"  {len(unfilled)} field(s) need manual input")
    print(f"{'─' * 50}")

    loop = asyncio.get_event_loop()

    for field_info in unfilled:
        label = (
            field_info.get("label")
            or field_info.get("aria_label")
            or field_info.get("placeholder")
            or "Unknown field"
        ).strip()
        field_name = label[:60]

        tag = field_info.get("tag", "")
        is_combobox = field_info.get("role") == "combobox" or field_info.get("type") == "combobox"
        is_dropdown = tag == "select" or is_combobox

        # Get dropdown options if applicable
        options: list[str] = []
        if is_dropdown:
            options = await _get_dropdown_options(page, field_info)

        # Prompt the user
        print(f"\n  Field: {label}")
        if options:
            print("  Options:")
            for i, opt in enumerate(options, 1):
                print(f"    {i}. {opt}")
            prompt_text = f"  Enter choice (1-{len(options)}) or type value, or 's' to skip: "
        else:
            field_type_label = "dropdown" if is_dropdown else "text"
            prompt_text = f"  Enter value ({field_type_label}), or 's' to skip: "

        answer = await loop.run_in_executor(None, input, prompt_text)
        answer = answer.strip()

        if answer.lower() == "s" or answer == "":
            already_filled.add(label)
            results.append(FillResult(
                field_name=field_name,
                status="skipped",
                value_intended="",
                error="User skipped",
            ))
            continue

        # Resolve numbered choice for dropdowns
        if options and answer.isdigit():
            idx = int(answer) - 1
            if 0 <= idx < len(options):
                answer = options[idx]

        already_filled.add(label)

        # Fill the field
        if is_combobox:
            combo_label = field_info.get("aria_label") or label
            result = await _fill_greenhouse_combobox(
                page, combo_label, answer, element_id=field_info.get("id"),
            )
            results.append(result)
        elif tag == "select":
            sel = f"#{field_info['id']}" if field_info.get("id") else f"[name='{field_info.get('name', '')}']"
            loc = page.locator(sel)
            result = await select_dropdown(page, loc, answer)
            result.field_name = field_name
            results.append(result)
        else:
            strategies: list[LocatorStrategy] = []
            if field_info.get("id"):
                strategies.append(LocatorStrategy("id", field_info["id"]))
            if field_info.get("name"):
                strategies.append(LocatorStrategy("name", field_info["name"]))
            if field_info.get("placeholder"):
                strategies.append(LocatorStrategy("placeholder", field_info["placeholder"]))
            if field_info.get("aria_label"):
                strategies.append(LocatorStrategy("label", field_info["aria_label"]))
            if not strategies and label:
                strategies.append(LocatorStrategy("label", label))

            locator = FieldLocator(
                field_name=field_name,
                required=False,
                strategies=strategies,
            )
            result = await fill_text_field(page, answer, locator)
            results.append(result)

        status_icon = "✓" if result.status == "success" else "✗"
        logger.info("[%s] manual: %s → %s", status_icon, field_name, result.status)

        # Save to config JSON for future runs
        if result.status == "success":
            _save_custom_answer_to_config(config_path, label, answer)

    return results


async def fill_application(
    page: Page,
    config: ApplicantConfig,
    job_url: str,
    site_name: str = "Unknown",
    submit: bool = False,
    retry_handler: RetryHandler | None = None,
    config_path: Path | str | None = None,
) -> FillReport:
    """Fill out a job application form on the current page.

    1. Scans all form fields
    2. Matches fields to config values via heuristic patterns
    3. Fills matched text fields
    4. Matches remaining fields against custom_answers
    5. Uploads resume if file input exists
    6. Prompts user for any remaining unfilled fields
    7. Saves user answers to applicant config JSON for future runs
    8. Optionally submits (with retry via core RetryHandler)
    9. Returns a FillReport

    Parameters
    ----------
    page:
        Playwright page with the application form loaded.
    config:
        Applicant configuration with field values and custom answers.
    job_url:
        URL of the job posting (for reporting).
    site_name:
        Name of the ATS/career site (for reporting).
    submit:
        Whether to click the submit button after filling.
    retry_handler:
        Optional ``RetryHandler`` instance for retry logic. When ``None``,
        a default handler is created using the config's retry settings.
    config_path:
        Path to the applicant's JSON config file. When provided, user
        answers from manual intervention are saved back to this file.
    """
    if retry_handler is None:
        retry_handler = RetryHandler(
            max_retries=config.retry_max,
            backoff_base=config.retry_delay,
        )

    results: list[FillResult] = []

    await page.wait_for_load_state("domcontentloaded")
    await asyncio.sleep(2)

    # Phase 1: Fill known fields (name, email, phone, etc.)
    matched_fields = await _scan_and_match_fields(page, config)
    logger.info("Matched %d fields to config values", len(matched_fields))

    already_filled: set[str] = set()

    for field_info, attr, value in matched_fields:
        strategies: list[LocatorStrategy] = []
        if field_info.get("id"):
            strategies.append(LocatorStrategy("id", field_info["id"]))
        if field_info.get("name"):
            strategies.append(LocatorStrategy("name", field_info["name"]))
        if field_info.get("placeholder"):
            strategies.append(LocatorStrategy("placeholder", field_info["placeholder"]))
        if field_info.get("label"):
            strategies.append(LocatorStrategy("label", field_info["label"]))

        if not strategies:
            strategies.append(LocatorStrategy(
                "css",
                f"{field_info['tag']}:nth-of-type({field_info['index'] + 1})",
            ))

        locator = FieldLocator(
            field_name=attr,
            required=(attr in ("first_name", "last_name", "email")),
            strategies=strategies,
        )

        if field_info["tag"] == "select":
            loc = page.locator(f"#{field_info['id']}" if field_info.get("id")
                               else f"[name='{field_info['name']}']")
            result = await select_dropdown(page, loc, value)
            result.field_name = attr
        else:
            result = await fill_text_field(
                page, value, locator,
                retry_max=config.retry_max,
                retry_delay=config.retry_delay,
            )

        results.append(result)
        if field_info.get("label"):
            already_filled.add(field_info["label"])
        status_icon = "✓" if result.status == "success" else "✗"
        logger.info("[%s] %s: %s", status_icon, attr, result.status)

    # Phase 2: Upload resume (via core RetryHandler)
    resume_result = await _upload_resume_with_retry(
        page, config.resume_path, retry_handler,
    )
    results.append(resume_result)
    logger.info("Resume upload: %s", resume_result.status)

    # Phase 3: Fill custom questions (dropdowns, EEO, role-specific)
    custom_results = await _fill_custom_questions(page, config, already_filled)
    results.extend(custom_results)
    if custom_results:
        logger.info("Filled %d custom questions", len(custom_results))

    # Phase 4: Manual intervention — prompt user for unfilled fields
    manual_results = await _prompt_and_fill_unfilled_fields(
        page, config, already_filled, config_path=config_path,
    )
    results.extend(manual_results)
    if manual_results:
        filled_count = sum(1 for r in manual_results if r.status == "success")
        skipped_count = sum(1 for r in manual_results if r.status == "skipped")
        logger.info("Manual intervention: %d filled, %d skipped", filled_count, skipped_count)

    # Phase 5: Submit (only if --submit flag is set and no critical failures)
    if submit:
        critical_failures = [r for r in results if r.status == "failed"
                             and r.field_name in ("first_name", "last_name", "email", "resume")]
        if critical_failures:
            logger.warning("Skipping submit — %d critical field(s) failed", len(critical_failures))
            results.append(FillResult(
                field_name="submit", status="skipped",
                value_intended="submit",
                error=f"Skipped due to {len(critical_failures)} critical failure(s)",
            ))
        else:
            submit_result = await _submit_with_retry(page, retry_handler)
            results.append(submit_result)
            logger.info("Submit: %s", submit_result.status)

    report = FillReport(
        job_url=job_url,
        site_name=site_name,
        timestamp=datetime.now(timezone.utc).isoformat(),
        results=results,
    )

    return report
