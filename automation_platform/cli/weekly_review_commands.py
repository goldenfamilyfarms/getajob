"""Weekly Review workflow CLI — Typer subcommand group.

Provides the ``weekly-review`` subcommand group for the ``autoplatform``
CLI.  Maps CLI commands to :class:`WeeklyReviewWorkflowRunner`.

Validates: Requirements 35.5, 35.7
"""

from __future__ import annotations

import asyncio
import logging

import typer

from automation_platform.core.config import ConfigManager
from automation_platform.core.database import DatabaseManager
from automation_platform.core.storage import StorageManager

logger = logging.getLogger(__name__)

weekly_review_app = typer.Typer(
    name="weekly-review",
    help="Weekly review workflow — aggregate weekly work into structured summaries.",
    no_args_is_help=True,
)


@weekly_review_app.command()
def run(
    week: str = typer.Option(
        None,
        "--week",
        help="Target week in ISO format (e.g. 2024-W15). Defaults to current week.",
    ),
    email: bool = typer.Option(
        False,
        "--email",
        help="Send weekly review digest via email.",
    ),
) -> None:
    """Run the weekly review workflow for a given week.

    Aggregates daily summaries, meeting notes, and activities for the
    target week, then generates a structured weekly review.

    Supports reruns — running again for the same week updates the
    existing review without creating duplicates.
    """
    cm = ConfigManager()
    cfg = cm.load()
    db = DatabaseManager(db_path=cfg.db_path)
    db.create_tables()
    session = db.get_session()

    try:
        storage = StorageManager(base_dir=cfg.data_dir.parent)
        output_dir = storage.workflow_output("weekly_review")

        from automation_platform.workflows.weekly_review.runner import (
            WeeklyReviewWorkflowRunner,
        )

        runner = WeeklyReviewWorkflowRunner(
            session=session,
            output_dir=output_dir,
        )

        config: dict[str, object] = {}
        if week:
            # Validate format
            if "-W" not in week:
                typer.echo(
                    f"Invalid week format: '{week}'. Use YYYY-Www (e.g. 2024-W15).",
                    err=True,
                )
                raise typer.Exit(code=1)
            config["target_week"] = week
        if email:
            config["send_email"] = True

        display_week = week or "current week"
        typer.echo(f"Running weekly review for {display_week} ...")

        result = asyncio.run(runner.run(config=config))

        typer.echo(f"\nResult: {result.status.value} — {result.message}")

        if result.data:
            data = result.data
            typer.echo(f"  Target week: {data.get('target_week')}")
            typer.echo(f"  Daily summaries: {data.get('daily_summaries_count', 0)}")
            typer.echo(f"  Meetings: {data.get('meetings_count', 0)}")
            typer.echo(f"  Projects: {data.get('projects_count', 0)}")
            typer.echo(f"  Action items: {data.get('action_items_count', 0)}")
            typer.echo(f"  Blockers: {data.get('blockers_count', 0)}")
            typer.echo(f"  Carryover: {data.get('carryover_count', 0)}")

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
