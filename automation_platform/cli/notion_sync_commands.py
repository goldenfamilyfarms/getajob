"""Notion Sync workflow CLI — Typer subcommand group.

Provides the ``notion-sync`` subcommand group for the ``autoplatform`` CLI.
Maps CLI commands to :class:`NotionSyncWorkflowRunner` invocation and
:class:`NotionSyncQueue` / :class:`NotionSyncState` status queries.

Validates: Requirements 35.5
"""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

import typer

from automation_platform.core.config import ConfigManager
from automation_platform.core.database import DatabaseManager
from automation_platform.core.models import NotionSyncQueue, NotionSyncState

logger = logging.getLogger(__name__)

notion_sync_app = typer.Typer(
    name="notion-sync",
    help="Notion sync workflow — process pending sync queue entries.",
    no_args_is_help=True,
)


@notion_sync_app.command()
def run(
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Generate and log payloads without sending to Notion.",
    ),
    resume_run: Optional[str] = typer.Option(
        None,
        "--resume",
        help="Resume a previous run by run_id.",
    ),
) -> None:
    """Run the Notion sync workflow.

    Processes all pending entries in the NotionSyncQueue, dispatching
    each to the Notion API via NotionPublisher. Supports dry-run mode
    where payloads are logged but not sent.
    """
    cm = ConfigManager()
    cfg = cm.load()
    db = DatabaseManager(db_path=cfg.db_path)
    db.create_tables()
    session = db.get_session()

    try:
        from automation_platform.core.notion import NotionPublisher
        from automation_platform.core.retry import RetryHandler
        from automation_platform.workflows.notion_sync.runner import (
            NotionSyncWorkflowRunner,
        )

        api_key = cfg.notion_api_key
        if not api_key and not dry_run:
            typer.echo(
                "Error: Notion API key not configured. "
                "Set AUTOPLATFORM_NOTION_API_KEY or use --dry-run.",
                err=True,
            )
            raise typer.Exit(code=1)

        publisher = NotionPublisher(
            api_key=api_key or "dry-run-placeholder",
            session=session,
        )

        if dry_run:
            publisher.set_dry_run(True)

        runner = NotionSyncWorkflowRunner(
            session=session,
            publisher=publisher,
        )

        mode = "dry-run" if dry_run else "live"
        typer.echo(f"Starting Notion sync workflow ({mode}) ...")

        if resume_run:
            typer.echo(f"Resuming run_id={resume_run} ...")
            result = asyncio.run(runner.resume(resume_run))
        else:
            result = asyncio.run(runner.run())

        typer.echo(f"\nResult: {result.status.value} — {result.message}")

        if result.data:
            for key, value in result.data.items():
                typer.echo(f"  {key}: {value}")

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


@notion_sync_app.command()
def status() -> None:
    """Show the current state of the Notion sync queue and sync state."""
    cm = ConfigManager()
    cfg = cm.load()
    db = DatabaseManager(db_path=cfg.db_path)
    db.create_tables()

    session = db.get_session()
    try:
        # Queue entries
        queue_entries = (
            session.query(NotionSyncQueue)
            .order_by(NotionSyncQueue.id.desc())
            .limit(50)
            .all()
        )

        typer.echo("=== Notion Sync Queue (latest 50) ===\n")

        if not queue_entries:
            typer.echo("No sync queue entries found.")
        else:
            typer.echo(
                f"{'ID':<6} {'Workflow':<16} {'Source ID':<20} "
                f"{'Type':<18} {'Status':<12} {'Page ID':<38} {'Error':<30}"
            )
            typer.echo("-" * 140)

            for entry in queue_entries:
                page_id = entry.notion_page_id or "—"
                error = entry.error_message or "—"
                if len(error) > 28:
                    error = error[:25] + "..."
                if len(page_id) > 36:
                    page_id = page_id[:33] + "..."
                typer.echo(
                    f"{entry.id:<6} "
                    f"{entry.source_workflow:<16} "
                    f"{entry.source_id:<20} "
                    f"{entry.sync_type:<18} "
                    f"{entry.status:<12} "
                    f"{page_id:<38} "
                    f"{error:<30}"
                )

            typer.echo(f"\n{len(queue_entries)} queue entry/entries shown.")

        # Sync state
        typer.echo("\n=== Notion Sync State ===\n")

        sync_states = (
            session.query(NotionSyncState)
            .order_by(NotionSyncState.id.desc())
            .limit(50)
            .all()
        )

        if not sync_states:
            typer.echo("No sync state records found.")
        else:
            typer.echo(
                f"{'ID':<6} {'Item ID':<30} {'Page ID':<38} "
                f"{'Status':<12} {'Last Synced':<22}"
            )
            typer.echo("-" * 108)

            for state in sync_states:
                page_id = state.notion_page_id or "—"
                if len(page_id) > 36:
                    page_id = page_id[:33] + "..."
                last_synced = (
                    state.last_synced.strftime("%Y-%m-%d %H:%M:%S")
                    if state.last_synced
                    else "—"
                )
                typer.echo(
                    f"{state.id:<6} "
                    f"{state.item_id:<30} "
                    f"{page_id:<38} "
                    f"{state.sync_status:<12} "
                    f"{last_synced:<22}"
                )

            typer.echo(f"\n{len(sync_states)} sync state record(s) shown.")

    except Exception as exc:
        typer.echo(f"Error querying sync status: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    finally:
        session.close()
        db.close()
