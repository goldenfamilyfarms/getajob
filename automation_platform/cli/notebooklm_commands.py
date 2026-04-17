"""NotebookLM workflow CLI — Typer subcommand group.

Provides the ``notebooklm`` subcommand group for the ``autoplatform`` CLI.
Maps CLI commands to :class:`NotebookLMWorkflowRunner` invocation and
:class:`NotebookGeneration` status queries.

Validates: Requirements 35.5
"""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

import typer

from automation_platform.core.config import ConfigManager
from automation_platform.core.database import DatabaseManager
from automation_platform.core.storage import StorageManager
from automation_platform.workflows.notebooklm.models import NotebookGeneration

logger = logging.getLogger(__name__)

notebooklm_app = typer.Typer(
    name="notebooklm",
    help="NotebookLM artifact generation workflow — upload, generate, download.",
    no_args_is_help=True,
)


@notebooklm_app.command()
def run(
    headless: bool = typer.Option(
        False,
        "--headless",
        help="Run browser in headless mode.",
    ),
    resume_run: Optional[str] = typer.Option(
        None,
        "--resume",
        help="Resume a previous run by run_id.",
    ),
    no_browser: bool = typer.Option(
        False,
        "--no-browser",
        help="Run without browser (records pending generations only).",
    ),
) -> None:
    """Run the NotebookLM artifact generation workflow.

    Processes all books that have been prepared by the book preparation
    workflow but not yet processed by NotebookLM. For each book: creates
    a notebook, uploads sources, triggers generation for each artifact
    type (report, audio, infographic, slide deck), downloads results,
    and enqueues Notion sync.
    """
    cm = ConfigManager()
    cfg = cm.load()
    db = DatabaseManager(db_path=cfg.db_path)
    db.create_tables()
    session = db.get_session()

    try:
        storage = StorageManager(base_dir=cfg.data_dir.parent)

        from automation_platform.workflows.notebooklm.runner import (
            NotebookLMWorkflowRunner,
        )

        page = None
        if not no_browser:
            page = _create_browser_page(headless=headless)

        runner = NotebookLMWorkflowRunner(
            session=session,
            storage=storage,
            page=page,
        )

        mode = "no-browser" if no_browser else f"headless={headless}"
        typer.echo(f"Starting NotebookLM workflow ({mode}) ...")

        if resume_run:
            typer.echo(f"Resuming run_id={resume_run} ...")
            result = asyncio.run(runner.resume(resume_run))
        else:
            result = asyncio.run(runner.run())

        typer.echo(f"\nResult: {result.status.value} — {result.message}")

        if result.data:
            for key, value in result.data.items():
                if key != "artifacts":
                    typer.echo(f"  {key}: {value}")

    except KeyboardInterrupt:
        typer.echo("\nRun interrupted by user.")
        raise typer.Exit(code=130)
    except Exception as exc:
        typer.echo(f"\nWorkflow error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    finally:
        session.close()
        db.close()


@notebooklm_app.command()
def status() -> None:
    """Show generation status of all NotebookLM artifacts in the database."""
    cm = ConfigManager()
    cfg = cm.load()
    db = DatabaseManager(db_path=cfg.db_path)
    db.create_tables()

    try:
        session = db.get_session()
        generations = (
            session.query(NotebookGeneration)
            .order_by(NotebookGeneration.created_at.desc())
            .all()
        )

        if not generations:
            typer.echo("No NotebookLM generations found.")
            return

        # Table header
        typer.echo(
            f"{'ID':<6} {'Book ID':<10} {'Type':<16} {'Status':<16} "
            f"{'Sync':<14} {'Output':<40} {'Created':<22}"
        )
        typer.echo("-" * 124)

        for gen in generations:
            created = (
                gen.created_at.strftime("%Y-%m-%d %H:%M:%S")
                if gen.created_at
                else "—"
            )
            output = gen.output_file_path or "—"
            if len(output) > 38:
                output = "..." + output[-35:]
            typer.echo(
                f"{gen.id:<6} "
                f"{gen.book_id:<10} "
                f"{gen.artifact_type:<16} "
                f"{gen.generation_status:<16} "
                f"{gen.notion_sync_status:<14} "
                f"{output:<40} "
                f"{created:<22}"
            )

        typer.echo(f"\n{len(generations)} generation(s) found.")

    except Exception as exc:
        typer.echo(f"Error querying generations: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    finally:
        session.close()
        db.close()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _create_browser_page(headless: bool = False) -> object | None:
    """Create a Playwright browser page for NotebookLM automation.

    Launches a persistent browser context using BrowserManager and
    returns the first page. Returns ``None`` if browser launch fails.

    Parameters
    ----------
    headless:
        Whether to run the browser in headless mode.

    Returns
    -------
    Page | None
        A Playwright page, or None if launch failed.
    """
    try:
        from pathlib import Path

        from playwright.sync_api import sync_playwright

        pw = sync_playwright().start()
        context = pw.chromium.launch_persistent_context(
            str(Path(".playwright-profile").resolve()),
            headless=headless,
            channel="chrome",
            args=["--disable-blink-features=AutomationControlled"],
        )
        page = context.pages[0] if context.pages else context.new_page()
        return page
    except Exception as exc:
        logger.warning("Failed to create browser page: %s", exc)
        typer.echo(
            f"Warning: Could not launch browser ({exc}). "
            "Running in no-browser mode.",
            err=True,
        )
        return None
