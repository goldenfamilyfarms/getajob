"""NotebookLM browser automation — Playwright logic.

Isolates all NotebookLM-specific Playwright interactions (upload, trigger
generation, download artifacts) so that UI brittleness does not affect
other workflows.

Each function wraps its Playwright operations in try/except and returns
descriptive errors including the selector or interaction that failed,
enabling the runner to return RETRYABLE_FAILURE with actionable details.

Validates: Requirements 18.1, 18.2, 18.3, 18.5
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from playwright.async_api import Page, TimeoutError as PlaywrightTimeout

logger = logging.getLogger("autoplatform.notebooklm.browser")

# ---------------------------------------------------------------------------
# Constants — NotebookLM UI selectors (centralized for easy updates)
# ---------------------------------------------------------------------------

NOTEBOOKLM_URL = "https://notebooklm.google.com"

# These selectors are best-effort approximations of the NotebookLM UI.
# They WILL break when Google updates the interface — that's expected.
# Update them here; no other file needs to change.
SELECTORS = {
    "new_notebook_button": 'button:has-text("New notebook"), [aria-label="Create new notebook"]',
    "notebook_title_input": 'input[aria-label="Notebook title"], [data-placeholder="Untitled notebook"]',
    "upload_source_button": 'button:has-text("Upload source"), button:has-text("Add source")',
    "file_chooser_trigger": 'button:has-text("Upload"), input[type="file"]',
    "generate_menu_button": 'button:has-text("Generate"), button[aria-label="Generate"]',
    "report_option": 'button:has-text("Report"), [role="menuitem"]:has-text("Report")',
    "audio_option": 'button:has-text("Audio Overview"), [role="menuitem"]:has-text("Audio")',
    "infographic_option": 'button:has-text("Infographic"), [role="menuitem"]:has-text("Infographic")',
    "slide_deck_option": 'button:has-text("Slide deck"), [role="menuitem"]:has-text("Slides")',
    "download_button": 'button:has-text("Download"), [aria-label="Download"]',
    "generation_complete_indicator": '[data-status="complete"], .generation-complete',
}

# Artifact type → selector key mapping
ARTIFACT_SELECTOR_MAP: dict[str, str] = {
    "report": "report_option",
    "audio": "audio_option",
    "infographic": "infographic_option",
    "slide_deck": "slide_deck_option",
}

# Default timeout for UI interactions (ms)
DEFAULT_TIMEOUT_MS = 30_000
GENERATION_TIMEOUT_MS = 300_000  # 5 minutes for generation


# ---------------------------------------------------------------------------
# Result container
# ---------------------------------------------------------------------------


@dataclass
class BrowserResult:
    """Outcome of a single browser automation operation.

    Parameters
    ----------
    success:
        Whether the operation completed without error.
    message:
        Human-readable description of the outcome.
    selector_failed:
        The CSS selector that could not be found, if applicable.
    file_path:
        Path to a downloaded artifact, if applicable.
    error:
        The underlying exception message, if any.
    """

    success: bool
    message: str = ""
    selector_failed: str | None = None
    file_path: Path | None = None
    error: str | None = None


# ---------------------------------------------------------------------------
# Create notebook — Req 18.1
# ---------------------------------------------------------------------------


async def create_notebook(page: Page, title: str) -> BrowserResult:
    """Create a new NotebookLM notebook with the given title.

    Parameters
    ----------
    page:
        An active Playwright page navigated to NotebookLM.
    title:
        The desired notebook title.

    Returns
    -------
    BrowserResult
        Success or failure with selector details.
    """
    try:
        logger.info("Creating notebook: '%s'", title)

        await page.goto(NOTEBOOKLM_URL, wait_until="networkidle", timeout=DEFAULT_TIMEOUT_MS)

        selector = SELECTORS["new_notebook_button"]
        await page.click(selector, timeout=DEFAULT_TIMEOUT_MS)
        logger.debug("Clicked new notebook button")

        title_selector = SELECTORS["notebook_title_input"]
        await page.fill(title_selector, title, timeout=DEFAULT_TIMEOUT_MS)
        await page.keyboard.press("Enter")
        logger.info("Notebook '%s' created", title)

        return BrowserResult(success=True, message=f"Notebook '{title}' created")

    except PlaywrightTimeout as exc:
        msg = f"Timeout creating notebook '{title}': {exc}"
        logger.warning(msg)
        return BrowserResult(
            success=False,
            message=msg,
            selector_failed=selector if "selector" in dir() else "unknown",
            error=str(exc),
        )
    except Exception as exc:
        msg = f"Failed to create notebook '{title}': {exc}"
        logger.error(msg)
        return BrowserResult(success=False, message=msg, error=str(exc))


# ---------------------------------------------------------------------------
# Upload sources — Req 18.1
# ---------------------------------------------------------------------------


async def upload_to_notebooklm(
    page: Page,
    file_paths: list[Path],
) -> BrowserResult:
    """Upload one or more files to the current NotebookLM notebook.

    Handles the file chooser dialog by setting input files on the
    file input element or intercepting the file chooser event.

    Parameters
    ----------
    page:
        An active Playwright page with a notebook open.
    file_paths:
        Paths to PDF files (full book and/or individual chunks).

    Returns
    -------
    BrowserResult
        Success or failure with selector details.
    """
    if not file_paths:
        return BrowserResult(success=True, message="No files to upload")

    selector = ""
    try:
        logger.info("Uploading %d file(s) to NotebookLM", len(file_paths))

        # Click the upload/add source button
        selector = SELECTORS["upload_source_button"]
        await page.click(selector, timeout=DEFAULT_TIMEOUT_MS)
        logger.debug("Clicked upload source button")

        # Handle file chooser — Playwright intercepts the native dialog
        str_paths = [str(p.resolve()) for p in file_paths]

        async with page.expect_file_chooser(timeout=DEFAULT_TIMEOUT_MS) as fc_info:
            trigger_selector = SELECTORS["file_chooser_trigger"]
            await page.click(trigger_selector, timeout=DEFAULT_TIMEOUT_MS)

        file_chooser = await fc_info.value
        await file_chooser.set_files(str_paths)

        # Wait for upload confirmation (network idle as proxy)
        await page.wait_for_load_state("networkidle", timeout=DEFAULT_TIMEOUT_MS)

        filenames = [p.name for p in file_paths]
        logger.info("Uploaded files: %s", filenames)

        return BrowserResult(
            success=True,
            message=f"Uploaded {len(file_paths)} file(s): {', '.join(filenames)}",
        )

    except PlaywrightTimeout as exc:
        msg = f"Timeout uploading files: {exc}"
        logger.warning(msg)
        return BrowserResult(
            success=False,
            message=msg,
            selector_failed=selector,
            error=str(exc),
        )
    except Exception as exc:
        msg = f"Failed to upload files: {exc}"
        logger.error(msg)
        return BrowserResult(
            success=False,
            message=msg,
            selector_failed=selector,
            error=str(exc),
        )


# ---------------------------------------------------------------------------
# Trigger generation — Req 18.2
# ---------------------------------------------------------------------------


async def trigger_generation(
    page: Page,
    artifact_type: str,
) -> BrowserResult:
    """Trigger generation of a specific artifact type in NotebookLM.

    Parameters
    ----------
    page:
        An active Playwright page with sources uploaded.
    artifact_type:
        One of: ``"report"``, ``"audio"``, ``"infographic"``, ``"slide_deck"``.

    Returns
    -------
    BrowserResult
        Success or failure with selector details.
    """
    if artifact_type not in ARTIFACT_SELECTOR_MAP:
        return BrowserResult(
            success=False,
            message=f"Unknown artifact type: '{artifact_type}'. "
            f"Valid types: {list(ARTIFACT_SELECTOR_MAP.keys())}",
        )

    selector = ""
    try:
        logger.info("Triggering generation: %s", artifact_type)

        # Open the generate menu
        selector = SELECTORS["generate_menu_button"]
        await page.click(selector, timeout=DEFAULT_TIMEOUT_MS)
        logger.debug("Opened generate menu")

        # Click the specific artifact option
        option_key = ARTIFACT_SELECTOR_MAP[artifact_type]
        selector = SELECTORS[option_key]
        await page.click(selector, timeout=DEFAULT_TIMEOUT_MS)
        logger.debug("Clicked %s option", artifact_type)

        # Wait for generation to complete (long timeout — generation is slow)
        complete_selector = SELECTORS["generation_complete_indicator"]
        await page.wait_for_selector(
            complete_selector, timeout=GENERATION_TIMEOUT_MS
        )
        logger.info("Generation complete: %s", artifact_type)

        return BrowserResult(
            success=True,
            message=f"Generated {artifact_type} successfully",
        )

    except PlaywrightTimeout as exc:
        msg = f"Timeout during {artifact_type} generation: {exc}"
        logger.warning(msg)
        return BrowserResult(
            success=False,
            message=msg,
            selector_failed=selector,
            error=str(exc),
        )
    except Exception as exc:
        msg = f"Failed to trigger {artifact_type} generation: {exc}"
        logger.error(msg)
        return BrowserResult(
            success=False,
            message=msg,
            selector_failed=selector,
            error=str(exc),
        )


# ---------------------------------------------------------------------------
# Download artifact — Req 18.3
# ---------------------------------------------------------------------------


async def download_artifact(
    page: Page,
    output_dir: Path,
) -> BrowserResult:
    """Download the most recently generated artifact from NotebookLM.

    Uses Playwright's download event interception to capture the file
    and save it to the specified output directory.

    Parameters
    ----------
    page:
        An active Playwright page with a completed generation.
    output_dir:
        Directory where the downloaded file will be saved.

    Returns
    -------
    BrowserResult
        Success with ``file_path`` set, or failure with selector details.
    """
    selector = ""
    try:
        logger.info("Downloading artifact to %s", output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        # Intercept the download event
        async with page.expect_download(timeout=DEFAULT_TIMEOUT_MS) as dl_info:
            selector = SELECTORS["download_button"]
            await page.click(selector, timeout=DEFAULT_TIMEOUT_MS)

        download = await dl_info.value
        suggested_name = download.suggested_filename or "artifact"
        dest_path = output_dir / suggested_name

        await download.save_as(str(dest_path))
        logger.info("Downloaded artifact: %s", dest_path)

        return BrowserResult(
            success=True,
            message=f"Downloaded: {dest_path.name}",
            file_path=dest_path,
        )

    except PlaywrightTimeout as exc:
        msg = f"Timeout downloading artifact: {exc}"
        logger.warning(msg)
        return BrowserResult(
            success=False,
            message=msg,
            selector_failed=selector,
            error=str(exc),
        )
    except Exception as exc:
        msg = f"Failed to download artifact: {exc}"
        logger.error(msg)
        return BrowserResult(
            success=False,
            message=msg,
            selector_failed=selector,
            error=str(exc),
        )
