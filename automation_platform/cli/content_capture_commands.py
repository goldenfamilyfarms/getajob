"""Content Capture workflow CLI — Typer subcommand group.

Provides the ``content-capture`` subcommand group for the ``autoplatform``
CLI.  Maps CLI commands to :class:`ContentCaptureWorkflowRunner`.

Validates: Requirements 35.5
"""

from __future__ import annotations

import asyncio
import logging

import typer

from automation_platform.core.config import ConfigManager
from automation_platform.core.database import DatabaseManager
from automation_platform.core.storage import StorageManager

logger = logging.getLogger(__name__)

content_capture_app = typer.Typer(
    name="content-capture",
    help="Content capture workflow — classify and store reusable knowledge assets.",
    no_args_is_help=True,
)


@content_capture_app.command()
def run(
    source_type: str = typer.Option(
        "markdown",
        "--source-type",
        help="Source type for the content (e.g. markdown, voice_note, chatgpt).",
    ),
    content: str = typer.Option(
        None,
        "--content",
        help="Content text to capture. If not provided, reads from stdin.",
    ),
) -> None:
    """Capture and classify content for the knowledge base.

    Classifies content by type and topic, deduplicates by content hash,
    and stores in the database.
    """
    cm = ConfigManager()
    cfg = cm.load()
    db = DatabaseManager(db_path=cfg.db_path)
    db.create_tables()
    session = db.get_session()

    try:
        from automation_platform.workflows.content_capture.runner import (
            ContentCaptureWorkflowRunner,
        )

        runner = ContentCaptureWorkflowRunner(session=session)

        items = []
        if content:
            items.append({"content": content, "source_type": source_type})
        else:
            typer.echo("No content provided. Use --content to specify content.")
            raise typer.Exit(code=1)

        config = {"items": items}

        typer.echo("Running content capture ...")
        result = asyncio.run(runner.run(config=config))

        typer.echo(f"\nResult: {result.status.value} — {result.message}")

        if result.data:
            data = result.data
            typer.echo(f"  Captured: {data.get('captured', 0)}")
            typer.echo(f"  Skipped: {data.get('skipped', 0)}")

    except KeyboardInterrupt:
        typer.echo("\nRun interrupted by user.")
        raise typer.Exit(code=130)
    except typer.Exit:
        raise
    except Exception as exc:
        typer.echo(f"\nWorkflow error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    finally:
        session.close()
        db.close()
