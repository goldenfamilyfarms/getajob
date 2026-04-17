"""Meeting-to-Action workflow CLI — Typer subcommand group.

Provides the ``meeting`` subcommand group for the ``autoplatform`` CLI.
Maps CLI commands to :class:`MeetingToActionWorkflowRunner`.

Validates: Requirements 35.5
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import typer

from automation_platform.core.config import ConfigManager
from automation_platform.core.database import DatabaseManager
from automation_platform.core.storage import StorageManager

logger = logging.getLogger(__name__)

meeting_app = typer.Typer(
    name="meeting",
    help="Meeting-to-Action workflow — extract action items from meeting notes.",
    no_args_is_help=True,
)


@meeting_app.command()
def run(
    source: str = typer.Argument(
        ...,
        help="Path to meeting transcript or notes file.",
    ),
    title: str = typer.Option(
        "Untitled Meeting",
        "--title",
        help="Meeting title.",
    ),
    meeting_date: str = typer.Option(
        None,
        "--date",
        help="Meeting date in YYYY-MM-DD format. Defaults to today.",
    ),
    meeting_type: str = typer.Option(
        "general",
        "--type",
        help="Meeting type (e.g. standup, planning, retro).",
    ),
    project: str = typer.Option(
        "",
        "--project",
        help="Project name associated with the meeting.",
    ),
    meeting_id: int = typer.Option(
        None,
        "--meeting-id",
        help="Existing meeting ID for rerun/merge with appended notes.",
    ),
) -> None:
    """Process a meeting transcript and extract action items.

    Reads the source file, extracts action items, decisions, blockers,
    and follow-ups, then records them in the database.

    Supports reruns — pass --meeting-id to merge new notes with an
    existing meeting record.
    """
    source_path = Path(source)
    if not source_path.exists():
        typer.echo(f"Source file not found: {source}", err=True)
        raise typer.Exit(code=1)

    text = source_path.read_text(encoding="utf-8")
    if not text.strip():
        typer.echo("Source file is empty.", err=True)
        raise typer.Exit(code=1)

    cm = ConfigManager()
    cfg = cm.load()
    db = DatabaseManager(db_path=cfg.db_path)
    db.create_tables()
    session = db.get_session()

    try:
        storage = StorageManager(base_dir=cfg.data_dir.parent)
        output_dir = storage.workflow_output("meeting_to_action")

        from automation_platform.workflows.meeting_to_action.runner import (
            MeetingToActionWorkflowRunner,
        )

        runner = MeetingToActionWorkflowRunner(
            session=session,
            output_dir=output_dir,
        )

        config = {
            "text": text,
            "title": title,
            "meeting_type": meeting_type,
            "project": project,
            "source_path": str(source_path),
        }
        if meeting_date:
            config["meeting_date"] = meeting_date
        if meeting_id:
            config["meeting_id"] = meeting_id

        typer.echo(f"Processing meeting: {title} ...")

        result = asyncio.run(runner.run(config=config))

        typer.echo(f"\nResult: {result.status.value} — {result.message}")

        if result.data:
            data = result.data
            typer.echo(f"  Meeting ID: {data.get('meeting_id')}")
            typer.echo(f"  Action items: {data.get('action_items_count', 0)}")
            typer.echo(f"  Decisions: {data.get('decisions_count', 0)}")
            typer.echo(f"  Blockers: {data.get('blockers_count', 0)}")
            typer.echo(f"  Follow-ups: {data.get('follow_ups_count', 0)}")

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
