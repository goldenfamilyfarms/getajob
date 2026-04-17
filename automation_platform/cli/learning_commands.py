"""Learning Pipeline workflow CLI — Typer subcommand group.

Provides the ``learning`` subcommand group for the ``autoplatform``
CLI.  Maps CLI commands to :class:`LearningPipelineWorkflowRunner`.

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

learning_app = typer.Typer(
    name="learning",
    help="Learning pipeline workflow — study units, reading plans, and progress tracking.",
    no_args_is_help=True,
)


@learning_app.command()
def run(
    plan_title: str = typer.Option(
        "Reading Plan",
        "--plan-title",
        help="Title for the generated reading plan.",
    ),
    source_type: str = typer.Option(
        None,
        "--source-type",
        help="Filter study units by source type (e.g. book, chunk, notebooklm).",
    ),
    source_id: str = typer.Option(
        None,
        "--source-id",
        help="Filter study units by source ID.",
    ),
) -> None:
    """Run the learning pipeline workflow.

    Generates study units from processed materials and creates a
    reading plan.
    """
    cm = ConfigManager()
    cfg = cm.load()
    db = DatabaseManager(db_path=cfg.db_path)
    db.create_tables()
    session = db.get_session()

    try:
        storage = StorageManager(base_dir=cfg.data_dir.parent)
        output_dir = storage.workflow_output("learning_pipeline")

        from automation_platform.workflows.learning_pipeline.runner import (
            LearningPipelineWorkflowRunner,
        )

        runner = LearningPipelineWorkflowRunner(
            session=session,
            output_dir=output_dir,
        )

        config: dict[str, object] = {"plan_title": plan_title}
        if source_type:
            config["source_type"] = source_type
        if source_id:
            config["source_id"] = source_id

        typer.echo("Running learning pipeline ...")
        result = asyncio.run(runner.run(config=config))

        typer.echo(f"\nResult: {result.status.value} — {result.message}")

        if result.data:
            data = result.data
            typer.echo(f"  New units: {data.get('new_units', 0)}")
            typer.echo(f"  Total units: {data.get('total_units', 0)}")
            typer.echo(f"  Plan: {data.get('plan_title')}")
            typer.echo(f"  Plan units: {data.get('plan_units', 0)}")
            typer.echo(f"  Estimated hours: {data.get('estimated_hours', 0):.1f}")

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


@learning_app.command()
def status() -> None:
    """Show current study unit progress summary."""
    cm = ConfigManager()
    cfg = cm.load()
    db = DatabaseManager(db_path=cfg.db_path)
    db.create_tables()
    session = db.get_session()

    try:
        from automation_platform.workflows.learning_pipeline.models import StudyUnit

        total = session.query(StudyUnit).count()
        if total == 0:
            typer.echo("No study units found. Run the learning pipeline first.")
            return

        typer.echo(f"Total study units: {total}")

        for status_val in [
            "unread", "in_progress", "reviewed", "mastered",
            "skipped", "revisit_later",
        ]:
            count = (
                session.query(StudyUnit)
                .filter(StudyUnit.progress_status == status_val)
                .count()
            )
            if count > 0:
                typer.echo(f"  {status_val}: {count}")

    except Exception as exc:
        typer.echo(f"\nError: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    finally:
        session.close()
        db.close()
