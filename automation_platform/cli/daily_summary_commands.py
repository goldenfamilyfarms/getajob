"""Daily Summary workflow CLI — Typer subcommand group.

Provides the ``daily-summary`` subcommand group for the ``autoplatform``
CLI.  Maps CLI commands to :class:`DailySynthesisWorkflowRunner`.

Validates: Requirements 35.5, 35.6
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date

import typer

from automation_platform.core.config import ConfigManager
from automation_platform.core.database import DatabaseManager
from automation_platform.core.storage import StorageManager

logger = logging.getLogger(__name__)

daily_summary_app = typer.Typer(
    name="daily-summary",
    help="Daily synthesis workflow — consolidate daily work into structured summaries.",
    no_args_is_help=True,
)


@daily_summary_app.command()
def run(
    target_date: str = typer.Option(
        None,
        "--date",
        help="Target date in YYYY-MM-DD format. Defaults to today.",
    ),
) -> None:
    """Run the daily synthesis workflow for a given date.

    Ingests activities from all configured source adapters, deduplicates
    and clusters them, then generates daily summary, standup update,
    Jira update, and knowledge capture artifacts.

    Supports reruns — running again for the same date updates the
    existing record without creating duplicates.
    """
    cm = ConfigManager()
    cfg = cm.load()
    db = DatabaseManager(db_path=cfg.db_path)
    db.create_tables()
    session = db.get_session()

    try:
        storage = StorageManager(base_dir=cfg.data_dir.parent)
        output_dir = storage.workflow_output("daily_synthesis")

        from automation_platform.workflows.daily_synthesis.runner import (
            DailySynthesisWorkflowRunner,
        )

        runner = DailySynthesisWorkflowRunner(
            session=session,
            output_dir=output_dir,
        )

        # Resolve target date
        resolved_date: date
        if target_date:
            try:
                resolved_date = date.fromisoformat(target_date)
            except ValueError:
                typer.echo(
                    f"Invalid date format: '{target_date}'. Use YYYY-MM-DD.",
                    err=True,
                )
                raise typer.Exit(code=1)
        else:
            resolved_date = date.today()

        typer.echo(f"Running daily synthesis for {resolved_date.isoformat()} ...")

        result = asyncio.run(
            runner.run(config={"target_date": resolved_date})
        )

        typer.echo(f"\nResult: {result.status.value} — {result.message}")

        if result.data:
            data = result.data
            typer.echo(f"  Activities: {data.get('activities_count', 0)}")
            typer.echo(f"  Duplicates removed: {data.get('duplicates_removed', 0)}")
            typer.echo(f"  Topic clusters: {data.get('clusters', 0)}")

            used = data.get("adapters_used", [])
            if used:
                typer.echo(f"  Adapters used: {', '.join(used)}")

            failed = data.get("adapters_failed", [])
            if failed:
                typer.echo(f"  Adapters failed: {', '.join(failed)}")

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
