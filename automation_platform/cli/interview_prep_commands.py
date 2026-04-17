"""Interview Prep workflow CLI — Typer subcommand group.

Provides the ``interview-prep`` subcommand group for the ``autoplatform``
CLI.  Maps CLI commands to :class:`InterviewPrepWorkflowRunner`.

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

interview_prep_app = typer.Typer(
    name="interview-prep",
    help="Interview prep workflow — generate role-specific preparation materials.",
    no_args_is_help=True,
)


@interview_prep_app.command()
def generate(
    job_id: int = typer.Argument(
        ...,
        help="ID of the job to generate interview prep for.",
    ),
    resume_text: str = typer.Option(
        "",
        "--resume",
        help="Resume text content for tailored prep.",
    ),
    recruiter_notes: str = typer.Option(
        "",
        "--recruiter-notes",
        help="Notes from recruiter conversations.",
    ),
    company_notes: str = typer.Option(
        "",
        "--company-notes",
        help="Notes about the company.",
    ),
) -> None:
    """Generate interview preparation artifacts for a specific job.

    Creates prep brief, topic areas, STAR stories, technical checklist,
    mock prompts, cheat sheet, and follow-up templates.
    """
    cm = ConfigManager()
    cfg = cm.load()
    db = DatabaseManager(db_path=cfg.db_path)
    db.create_tables()
    session = db.get_session()

    try:
        storage = StorageManager(base_dir=cfg.data_dir.parent)
        output_dir = storage.workflow_output("interview_prep")

        from automation_platform.workflows.interview_prep.runner import (
            InterviewPrepWorkflowRunner,
        )

        runner = InterviewPrepWorkflowRunner(
            session=session,
            output_dir=output_dir,
        )

        config = {
            "job_id": job_id,
            "resume_text": resume_text,
            "recruiter_notes": recruiter_notes,
            "company_notes": company_notes,
        }

        typer.echo(f"Generating interview prep for job_id={job_id} ...")
        result = asyncio.run(runner.run(config=config))

        typer.echo(f"\nResult: {result.status.value} — {result.message}")

        if result.data:
            data = result.data
            typer.echo(f"  Company: {data.get('company')}")
            typer.echo(f"  Role: {data.get('role')}")
            typer.echo(f"  Artifacts: {data.get('artifacts_count', 0)}")
            types = data.get("artifact_types", [])
            if types:
                for t in types:
                    typer.echo(f"    - {t}")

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
