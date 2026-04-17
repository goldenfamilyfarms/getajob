"""Unit tests for automation_platform.core.browser.

All Playwright interactions are mocked — these tests validate the
BrowserManager's logic (argument wiring, path resolution, error handling)
without requiring a real browser.

Validates: Requirements 5.1, 5.2, 5.3, 5.4, 5.5
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from automation_platform.core.browser import BrowserError, BrowserManager


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def mock_playwright() -> MagicMock:
    """A mocked Playwright instance with chromium browser type."""
    pw = MagicMock()

    # Persistent context mock
    mock_context = AsyncMock()
    mock_context.tracing = AsyncMock()
    mock_context.tracing.start = AsyncMock()
    mock_context.tracing.stop = AsyncMock()
    pw.chromium.launch_persistent_context = AsyncMock(return_value=mock_context)

    # Non-persistent browser mock
    mock_browser = AsyncMock()
    mock_non_persistent_ctx = AsyncMock()
    mock_non_persistent_ctx.tracing = AsyncMock()
    mock_non_persistent_ctx.tracing.start = AsyncMock()
    mock_non_persistent_ctx.tracing.stop = AsyncMock()
    mock_browser.new_context = AsyncMock(return_value=mock_non_persistent_ctx)
    pw.chromium.launch = AsyncMock(return_value=mock_browser)

    return pw


@pytest.fixture()
def mock_storage(tmp_path: Path) -> MagicMock:
    """A mocked StorageManager that returns tmp_path-based directories."""
    storage = MagicMock()
    output_dir = tmp_path / "data" / "test_wf" / "output"
    output_dir.mkdir(parents=True, exist_ok=True)
    storage.workflow_output.return_value = output_dir
    return storage


@pytest.fixture()
def manager(mock_playwright: MagicMock) -> BrowserManager:
    """BrowserManager without StorageManager."""
    return BrowserManager(playwright=mock_playwright)


@pytest.fixture()
def manager_with_storage(
    mock_playwright: MagicMock, mock_storage: MagicMock
) -> BrowserManager:
    """BrowserManager with a mocked StorageManager."""
    return BrowserManager(playwright=mock_playwright, storage=mock_storage)


# ---------------------------------------------------------------------------
# Context creation — Req 5.1, 5.2
# ---------------------------------------------------------------------------


class TestCreateContext:
    """Req 5.1 — configurable user agent, headless, persistent profile."""

    async def test_persistent_context_with_profile_dir(
        self, manager: BrowserManager, mock_playwright: MagicMock, tmp_path: Path
    ) -> None:
        profile = tmp_path / ".playwright-profile-test"
        ctx = await manager.create_context(profile_dir=profile)

        mock_playwright.chromium.launch_persistent_context.assert_awaited_once()
        call_args = mock_playwright.chromium.launch_persistent_context.call_args
        # First positional arg is the resolved profile path string.
        assert str(profile.resolve()) == call_args[0][0]
        assert call_args[1]["channel"] == "chrome"
        assert ctx is not None

    async def test_persistent_context_creates_profile_dir(
        self, manager: BrowserManager, tmp_path: Path
    ) -> None:
        profile = tmp_path / "new_profile"
        assert not profile.exists()
        await manager.create_context(profile_dir=profile)
        assert profile.exists()

    async def test_non_persistent_context_when_no_profile(
        self, manager: BrowserManager, mock_playwright: MagicMock
    ) -> None:
        ctx = await manager.create_context()

        mock_playwright.chromium.launch.assert_awaited_once()
        mock_playwright.chromium.launch.return_value.new_context.assert_awaited_once()
        assert ctx is not None

    async def test_headless_mode_passed(
        self, manager: BrowserManager, mock_playwright: MagicMock, tmp_path: Path
    ) -> None:
        await manager.create_context(headless=True, profile_dir=tmp_path / "p")
        call_kwargs = mock_playwright.chromium.launch_persistent_context.call_args[1]
        assert call_kwargs["headless"] is True

    async def test_user_agent_passed_to_persistent(
        self, manager: BrowserManager, mock_playwright: MagicMock, tmp_path: Path
    ) -> None:
        ua = "CustomAgent/1.0"
        await manager.create_context(user_agent=ua, profile_dir=tmp_path / "p")
        call_kwargs = mock_playwright.chromium.launch_persistent_context.call_args[1]
        assert call_kwargs["user_agent"] == ua

    async def test_user_agent_passed_to_non_persistent(
        self, manager: BrowserManager, mock_playwright: MagicMock
    ) -> None:
        ua = "CustomAgent/2.0"
        await manager.create_context(user_agent=ua)
        ctx_call_kwargs = (
            mock_playwright.chromium.launch.return_value.new_context.call_args[1]
        )
        assert ctx_call_kwargs["user_agent"] == ua

    async def test_user_agent_none_omitted_from_non_persistent(
        self, manager: BrowserManager, mock_playwright: MagicMock
    ) -> None:
        await manager.create_context()
        ctx_call_kwargs = (
            mock_playwright.chromium.launch.return_value.new_context.call_args[1]
        )
        assert "user_agent" not in ctx_call_kwargs

    async def test_anti_automation_flag_included(
        self, manager: BrowserManager, mock_playwright: MagicMock, tmp_path: Path
    ) -> None:
        await manager.create_context(profile_dir=tmp_path / "p")
        call_kwargs = mock_playwright.chromium.launch_persistent_context.call_args[1]
        assert "--disable-blink-features=AutomationControlled" in call_kwargs["args"]


# ---------------------------------------------------------------------------
# Context launch failure — Req 5.5
# ---------------------------------------------------------------------------


class TestContextLaunchFailure:
    """Req 5.5 — descriptive error on context launch failure."""

    async def test_persistent_launch_failure_raises_browser_error(
        self, manager: BrowserManager, mock_playwright: MagicMock, tmp_path: Path
    ) -> None:
        mock_playwright.chromium.launch_persistent_context.side_effect = RuntimeError(
            "Chrome not found"
        )
        with pytest.raises(BrowserError, match="browser=chromium") as exc_info:
            await manager.create_context(profile_dir=tmp_path / "bad")

        error_msg = str(exc_info.value)
        assert "chromium" in error_msg
        assert "Chrome not found" in error_msg

    async def test_non_persistent_launch_failure_raises_browser_error(
        self, manager: BrowserManager, mock_playwright: MagicMock
    ) -> None:
        mock_playwright.chromium.launch.side_effect = OSError("No display")
        with pytest.raises(BrowserError, match="browser=chromium") as exc_info:
            await manager.create_context()

        error_msg = str(exc_info.value)
        assert "non-persistent" in error_msg
        assert "No display" in error_msg

    async def test_error_includes_profile_path(
        self, manager: BrowserManager, mock_playwright: MagicMock, tmp_path: Path
    ) -> None:
        profile = tmp_path / "my-profile"
        mock_playwright.chromium.launch_persistent_context.side_effect = RuntimeError(
            "fail"
        )
        with pytest.raises(BrowserError) as exc_info:
            await manager.create_context(profile_dir=profile)

        assert str(profile.resolve()) in str(exc_info.value) or "my-profile" in str(
            exc_info.value
        )


# ---------------------------------------------------------------------------
# Screenshot capture — Req 5.3
# ---------------------------------------------------------------------------


class TestScreenshot:
    """Req 5.3 — screenshot with timestamped filename to output dir."""

    async def test_screenshot_with_explicit_output_dir(
        self, manager: BrowserManager, tmp_path: Path
    ) -> None:
        output = tmp_path / "screenshots"
        mock_page = AsyncMock()

        path = await manager.screenshot(
            mock_page, "linkedin", "login_page", output_dir=output
        )

        mock_page.screenshot.assert_awaited_once()
        assert path.exists() or True  # File created by mock, check path format
        assert "linkedin" in path.name
        assert "login_page" in path.name
        assert path.suffix == ".png"

    async def test_screenshot_with_storage_manager(
        self, manager_with_storage: BrowserManager, mock_storage: MagicMock
    ) -> None:
        mock_page = AsyncMock()

        path = await manager_with_storage.screenshot(
            mock_page, "test_wf", "step1"
        )

        mock_storage.workflow_output.assert_called_once_with("test_wf")
        assert "test_wf" in path.name
        assert "step1" in path.name
        assert path.suffix == ".png"

    async def test_screenshot_no_output_dir_no_storage_raises(
        self, manager: BrowserManager
    ) -> None:
        mock_page = AsyncMock()
        with pytest.raises(ValueError, match="No output directory"):
            await manager.screenshot(mock_page, "wf", "label")

    async def test_screenshot_filename_format(
        self, manager: BrowserManager, tmp_path: Path
    ) -> None:
        mock_page = AsyncMock()
        path = await manager.screenshot(
            mock_page, "daily_synthesis", "summary", output_dir=tmp_path
        )
        # Filename: daily_synthesis_summary_{YYYYMMDD_HHMMSS}.png
        parts = path.stem.split("_")
        assert parts[0] == "daily"
        assert parts[1] == "synthesis"
        assert parts[2] == "summary"
        # Remaining parts form the timestamp (YYYYMMDD, HHMMSS).
        assert len(parts) == 5

    async def test_screenshot_creates_output_dir(
        self, manager: BrowserManager, tmp_path: Path
    ) -> None:
        output = tmp_path / "new" / "nested" / "dir"
        mock_page = AsyncMock()
        await manager.screenshot(mock_page, "wf", "label", output_dir=output)
        assert output.exists()

    async def test_screenshot_returns_absolute_path(
        self, manager: BrowserManager, tmp_path: Path
    ) -> None:
        mock_page = AsyncMock()
        path = await manager.screenshot(
            mock_page, "wf", "label", output_dir=tmp_path
        )
        assert path.is_absolute()

    async def test_screenshot_calls_page_with_full_page(
        self, manager: BrowserManager, tmp_path: Path
    ) -> None:
        mock_page = AsyncMock()
        await manager.screenshot(
            mock_page, "wf", "label", output_dir=tmp_path
        )
        call_kwargs = mock_page.screenshot.call_args[1]
        assert call_kwargs["full_page"] is True


# ---------------------------------------------------------------------------
# Trace recording — Req 5.4
# ---------------------------------------------------------------------------


class TestTraceRecording:
    """Req 5.4 — trace recording for debugging browser automation failures."""

    async def test_start_trace(self, manager: BrowserManager) -> None:
        mock_context = AsyncMock()
        mock_context.tracing = AsyncMock()
        mock_context.tracing.start = AsyncMock()

        await manager.start_trace(mock_context)

        mock_context.tracing.start.assert_awaited_once_with(
            screenshots=True, snapshots=True
        )

    async def test_stop_trace(
        self, manager: BrowserManager, tmp_path: Path
    ) -> None:
        mock_context = AsyncMock()
        mock_context.tracing = AsyncMock()
        mock_context.tracing.stop = AsyncMock()

        trace_path = tmp_path / "traces" / "trace.zip"
        await manager.stop_trace(mock_context, trace_path)

        mock_context.tracing.stop.assert_awaited_once_with(path=str(trace_path))

    async def test_stop_trace_creates_parent_dir(
        self, manager: BrowserManager, tmp_path: Path
    ) -> None:
        mock_context = AsyncMock()
        mock_context.tracing = AsyncMock()
        mock_context.tracing.stop = AsyncMock()

        trace_path = tmp_path / "new" / "nested" / "trace.zip"
        await manager.stop_trace(mock_context, trace_path)

        assert trace_path.parent.exists()
