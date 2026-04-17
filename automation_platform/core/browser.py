"""Shared Playwright session management.

Provides :class:`BrowserManager` for consistent browser context creation,
persistent profile support, screenshot capture, and trace recording.

Persistent profiles use Playwright's ``chromium.launch_persistent_context()``
with ``channel="chrome"`` to reuse the system Chrome installation.  This
migrates the existing ``.playwright-profile-{applicant}`` pattern from
``pw_autofill/`` into the shared platform infrastructure.

Screenshot filenames follow the convention::

    {workflow_name}_{label}_{YYYYMMDD_HHMMSS}.png

Validates: Requirements 5.1–5.5
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path

from playwright.async_api import BrowserContext, Page, Playwright

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class BrowserError(Exception):
    """Raised when a browser context fails to launch."""


# ---------------------------------------------------------------------------
# BrowserManager
# ---------------------------------------------------------------------------


class BrowserManager:
    """Shared Playwright session management.

    Wraps Playwright's async API to provide a consistent interface for
    browser context creation, persistent profiles, screenshot capture,
    and trace recording.

    Parameters
    ----------
    playwright:
        An active :class:`Playwright` instance (from ``async_playwright``).
    storage:
        Optional :class:`StorageManager` for resolving output directories.
        When provided, screenshots are written to the workflow's output
        directory.  When ``None``, an explicit *output_dir* must be passed
        to :meth:`screenshot`.
    """

    def __init__(
        self,
        playwright: Playwright,
        storage: object | None = None,
    ) -> None:
        self._playwright = playwright
        self._storage = storage

    # -- Context creation — Req 5.1, 5.2, 5.5 ------------------------------

    async def create_context(
        self,
        headless: bool = False,
        user_agent: str | None = None,
        profile_dir: Path | None = None,
    ) -> BrowserContext:
        """Create a Playwright persistent browser context.

        Uses ``chromium.launch_persistent_context()`` with
        ``channel="chrome"`` so the system Chrome installation is reused
        and session cookies persist across runs.

        Parameters
        ----------
        headless:
            Run the browser without a visible window.
        user_agent:
            Custom User-Agent string.  ``None`` keeps the browser default.
        profile_dir:
            Directory for the persistent browser profile.  Created
            automatically if it does not exist.  When ``None`` a
            non-persistent context is launched instead.

        Returns
        -------
        BrowserContext
            A ready-to-use Playwright browser context.

        Raises
        ------
        BrowserError
            If the context fails to launch, with browser type, profile
            path, and the underlying failure reason.
        """
        launch_kwargs: dict = {
            "headless": headless,
            "channel": "chrome",
            "args": ["--disable-blink-features=AutomationControlled"],
        }
        if user_agent is not None:
            launch_kwargs["user_agent"] = user_agent

        browser_type = "chromium"
        profile_path_str = str(profile_dir) if profile_dir else "<non-persistent>"

        try:
            if profile_dir is not None:
                resolved = Path(profile_dir).resolve()
                resolved.mkdir(parents=True, exist_ok=True)
                logger.info(
                    "Launching persistent browser context | "
                    "browser=%s profile=%s headless=%s",
                    browser_type,
                    resolved,
                    headless,
                )
                context = await self._playwright.chromium.launch_persistent_context(
                    str(resolved),
                    **launch_kwargs,
                )
            else:
                logger.info(
                    "Launching non-persistent browser context | "
                    "browser=%s headless=%s",
                    browser_type,
                    headless,
                )
                browser = await self._playwright.chromium.launch(**launch_kwargs)
                context_kwargs: dict = {}
                if user_agent is not None:
                    context_kwargs["user_agent"] = user_agent
                context = await browser.new_context(**context_kwargs)

        except Exception as exc:
            msg = (
                f"Failed to launch browser context: "
                f"browser={browser_type}, "
                f"profile={profile_path_str}, "
                f"reason={exc}"
            )
            logger.error(msg)
            raise BrowserError(msg) from exc

        logger.info(
            "Browser context ready | browser=%s profile=%s",
            browser_type,
            profile_path_str,
        )
        return context

    # -- Screenshot capture — Req 5.3 --------------------------------------

    async def screenshot(
        self,
        page: Page,
        workflow_name: str,
        label: str,
        output_dir: Path | None = None,
    ) -> Path:
        """Capture a screenshot with a timestamped filename.

        The screenshot is saved to the workflow's output directory (via
        :class:`StorageManager`) or to *output_dir* when provided
        explicitly.

        Filename convention::

            {workflow_name}_{label}_{YYYYMMDD_HHMMSS}.png

        Parameters
        ----------
        page:
            The Playwright page to screenshot.
        workflow_name:
            Workflow that triggered the capture (used in filename and
            for StorageManager path resolution).
        label:
            Descriptive label for the screenshot (e.g. ``"login_page"``).
        output_dir:
            Explicit output directory.  Overrides StorageManager when
            provided.

        Returns
        -------
        Path
            Absolute path to the saved screenshot.

        Raises
        ------
        ValueError
            If neither *output_dir* nor a StorageManager is available.
        """
        dest_dir = self._resolve_output_dir(workflow_name, output_dir)
        dest_dir.mkdir(parents=True, exist_ok=True)

        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        filename = f"{workflow_name}_{label}_{ts}.png"
        dest = dest_dir / filename

        await page.screenshot(path=str(dest), full_page=True)

        logger.info("Screenshot saved: %s", dest)
        return dest.resolve()

    # -- Trace recording — Req 5.4 -----------------------------------------

    async def start_trace(self, context: BrowserContext) -> None:
        """Start Playwright trace recording on *context*.

        Captures screenshots and snapshots for post-mortem debugging of
        browser automation failures.

        Parameters
        ----------
        context:
            The browser context to trace.
        """
        await context.tracing.start(screenshots=True, snapshots=True)
        logger.info("Trace recording started")

    async def stop_trace(
        self,
        context: BrowserContext,
        output_path: Path,
    ) -> None:
        """Stop trace recording and save to *output_path*.

        Parameters
        ----------
        context:
            The browser context being traced.
        output_path:
            File path where the trace zip is written.
        """
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        await context.tracing.stop(path=str(output_path))
        logger.info("Trace saved: %s", output_path)

    # -- Internal helpers ---------------------------------------------------

    def _resolve_output_dir(
        self,
        workflow_name: str,
        explicit_dir: Path | None,
    ) -> Path:
        """Determine the output directory for screenshots.

        Priority: *explicit_dir* > StorageManager > raise ValueError.
        """
        if explicit_dir is not None:
            return Path(explicit_dir)
        if self._storage is not None:
            return self._storage.workflow_output(workflow_name)  # type: ignore[union-attr]
        raise ValueError(
            "No output directory available. Provide output_dir or "
            "initialize BrowserManager with a StorageManager."
        )
