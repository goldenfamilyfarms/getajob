"""Notion Maintenance workflow CLI — Typer subcommand group.

Provides the ``notion-maintenance`` subcommand group for the
``autoplatform`` CLI.  Maps CLI commands to
:class:`NotionMaintenanceWorkflowRunner`.

Validates: Requirements 35.5, 35.8
"""

from __future__ import annotations

import asyncio
import logging

import typer

from automation_platform.core.config import ConfigManager
from automation_platform.core.database import DatabaseManager
from automation_platform.core.storage import StorageManager

logger = logging.getLogger(__name__)

notion_maintenance_app = typer.Typer(
    name="notion-maintenance",
    help="Notion maintenance workflow — detect and fix workspace issues.",
    no_args_is_help=True,
)


@notion_maintenance_app.command("run")
def run_maintenance(
    dry_run: bool = typer.Option(
        True,
        "--dry-run/--live",
        help="Dry-run mode (default) detects issues without applying fixes. "
        "Use --live to apply fixes.",
    ),
) -> None:
    """Run Notion workspace maintenance.

    By default runs in dry-run mode, detecting and reporting issues
    without making changes.  Use --live to apply fixes.

    \\b
    Examples:
        autoplatform notion-maintenance run          # dry-run (default)
        autoplatform notion-maintenance run --live   # apply fixes
    """
    cm = ConfigManager()
    cfg = cm.load()
    db = DatabaseManager(db_path=cfg.db_path)
    db.create_tables()
    session = db.get_session()

    try:
        storage = StorageManager(base_dir=cfg.data_dir.parent)
        output_dir = storage.workflow_output("notion_maintenance")

        from automation_platform.workflows.notion_maintenance.runner import (
            NotionMaintenanceWorkflowRunner,
        )

        runner = NotionMaintenanceWorkflowRunner(
            session=session,
            output_dir=output_dir,
        )

        mode = "live" if not dry_run else "dry-run"
        typer.echo(f"Running Notion maintenance in {mode} mode ...")

        config = {"live": not dry_run}
        result = asyncio.run(runner.run(config=config))

        typer.echo(f"\nResult: {result.status.value} — {result.message}")

        if result.data:
            data = result.data
            typer.echo(f"  Mode: {data.get('mode')}")
            typer.echo(f"  Issues detected: {data.get('issues_detected', 0)}")
            typer.echo(f"  Actions planned: {data.get('actions_planned', 0)}")
            typer.echo(f"  Actions executed: {data.get('actions_executed', 0)}")
            typer.echo(f"  Actions succeeded: {data.get('actions_succeeded', 0)}")

            report_path = data.get("report_path")
            if report_path:
                typer.echo(f"  Report: {report_path}")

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
