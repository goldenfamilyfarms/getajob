"""Job Search OS workflow CLI — Typer subcommand group.

Provides the ``job-search`` subcommand group for the ``autoplatform``
CLI.  Maps CLI commands to :class:`JobSearchOSWorkflowRunner`.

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

job_search_app = typer.Typer(
    name="job-search",
    help="Job Search OS workflow — pipeline tracking, deduplication, and follow-ups.",
    no_args_is_help=True,
)


@job_search_app.command()
def run() -> None:
    """Run the job search OS pipeline.

    Ingests job records, deduplicates, tracks pipeline stages, and
    identifies follow-up actions.
    """
    cm = ConfigManager()
    cfg = cm.load()
    db = DatabaseManager(db_path=cfg.db_path)
    db.create_tables()
    session = db.get_session()

    try:
        storage = StorageManager(base_dir=cfg.data_dir.parent)
        output_dir = storage.workflow_output("job_search_os")

        from automation_platform.workflows.job_search_os.runner import (
            JobSearchOSWorkflowRunner,
        )

        runner = JobSearchOSWorkflowRunner(
            session=session,
            output_dir=output_dir,
        )

        typer.echo("Running job search OS pipeline ...")
        result = asyncio.run(runner.run())

        typer.echo(f"\nResult: {result.status.value} — {result.message}")

        if result.data:
            data = result.data
            typer.echo(f"  Total jobs: {data.get('total_jobs', 0)}")
            typer.echo(f"  Unique jobs: {data.get('unique_jobs', 0)}")
            typer.echo(f"  Linked to LinkedIn: {data.get('linked_count', 0)}")
            typer.echo(f"  Follow-up queue: {data.get('follow_up_count', 0)}")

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


@job_search_app.command()
def status() -> None:
    """Show current job pipeline stage breakdown."""
    cm = ConfigManager()
    cfg = cm.load()
    db = DatabaseManager(db_path=cfg.db_path)
    db.create_tables()
    session = db.get_session()

    try:
        from automation_platform.workflows.linkedin.models import Job

        total = session.query(Job).count()
        if total == 0:
            typer.echo("No jobs found in the database.")
            return

        typer.echo(f"Total jobs: {total}\n")
        typer.echo("Pipeline stages:")

        from automation_platform.workflows.job_search_os.pipeline_tracker import (
            VALID_TRANSITIONS,
        )

        for stage in VALID_TRANSITIONS:
            count = (
                session.query(Job)
                .filter(Job.pipeline_stage == stage)
                .count()
            )
            if count > 0:
                typer.echo(f"  {stage}: {count}")

    except Exception as exc:
        typer.echo(f"\nError: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    finally:
        session.close()
        db.close()
