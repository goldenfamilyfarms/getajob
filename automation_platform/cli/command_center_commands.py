"""Command Center workflow CLI — Typer subcommand group.

Provides the ``command-center`` subcommand group for the ``autoplatform``
CLI.  Maps CLI commands to :class:`CommandCenterWorkflowRunner`.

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

command_center_app = typer.Typer(
    name="command-center",
    help="Command center workflow — daily prioritized overview page.",
    no_args_is_help=True,
)


@command_center_app.command()
def generate(
    date_str: str = typer.Option(
        None,
        "--date",
        help="Target date in ISO format (YYYY-MM-DD). Defaults to today.",
    ),
    email: bool = typer.Option(
        False,
        "--email",
        help="Send command center digest via email.",
    ),
) -> None:
    """Generate the daily command center page.

    Aggregates open tasks, study status, job pipeline, reminders, and
    unfinished work into a single prioritized view.

    Supports regeneration — running again for the same date updates
    the existing page without creating duplicates.
    """
    cm = ConfigManager()
    cfg = cm.load()
    db = DatabaseManager(db_path=cfg.db_path)
    db.create_tables()
    session = db.get_session()

    try:
        storage = StorageManager(base_dir=cfg.data_dir.parent)
        output_dir = storage.workflow_output("command_center")

        from automation_platform.workflows.command_center.runner import (
            CommandCenterWorkflowRunner,
        )

        runner = CommandCenterWorkflowRunner(
            session=session,
            output_dir=output_dir,
        )

        config: dict[str, object] = {}
        if date_str:
            config["target_date"] = date_str
        if email:
            config["send_email"] = True

        display_date = date_str or "today"
        typer.echo(f"Generating command center for {display_date} ...")

        result = asyncio.run(runner.run(config=config))

        typer.echo(f"\nResult: {result.status.value} — {result.message}")

        if result.data:
            data = result.data
            typer.echo(f"  Target date: {data.get('target_date')}")
            paths = data.get("artifact_paths", [])
            if paths:
                typer.echo("  Artifacts:")
                for p in paths:
                    typer.echo(f"    - {p}")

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
