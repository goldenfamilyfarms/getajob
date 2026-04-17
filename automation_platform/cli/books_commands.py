"""Book Preparation workflow CLI — Typer subcommand group.

Provides the ``books`` subcommand group for the ``autoplatform`` CLI.
Maps CLI commands to :class:`BookPreparationWorkflowRunner` invocation
and :class:`ProcessedBook` status queries.

Validates: Requirements 35.5
"""

from __future__ import annotations

import asyncio
import logging

import typer

from automation_platform.core.config import ConfigManager
from automation_platform.core.database import DatabaseManager
from automation_platform.core.storage import StorageManager
from automation_platform.workflows.book_preparation.models import ProcessedBook

logger = logging.getLogger(__name__)

books_app = typer.Typer(
    name="books",
    help="Book preparation workflow — process PDFs into organized, split chunks.",
    no_args_is_help=True,
)


@books_app.command()
def process() -> None:
    """Process all new PDFs in the book preparation input directory.

    Scans for unprocessed PDFs, detects titles, splits into chapters or
    page chunks, generates manifests, and records results in the database.
    """
    cm = ConfigManager()
    cfg = cm.load()
    db = DatabaseManager(db_path=cfg.db_path)
    db.create_tables()
    session = db.get_session()

    try:
        storage = StorageManager(base_dir=cfg.data_dir.parent)

        from automation_platform.workflows.book_preparation.runner import (
            BookPreparationWorkflowRunner,
        )

        runner = BookPreparationWorkflowRunner(session=session, storage=storage)

        typer.echo("Starting book preparation workflow ...")
        result = asyncio.run(runner.run())

        typer.echo(f"\nResult: {result.status.value} — {result.message}")

        if result.data:
            for key, value in result.data.items():
                if key != "manifests":
                    typer.echo(f"  {key}: {value}")

    except KeyboardInterrupt:
        typer.echo("\nRun interrupted by user.")
        raise typer.Exit(code=130)
    except Exception as exc:
        typer.echo(f"\nWorkflow error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    finally:
        session.close()
        db.close()


@books_app.command()
def status() -> None:
    """Show processing status of all books in the database."""
    cm = ConfigManager()
    cfg = cm.load()
    db = DatabaseManager(db_path=cfg.db_path)
    db.create_tables()

    try:
        session = db.get_session()
        books = (
            session.query(ProcessedBook)
            .order_by(ProcessedBook.created_at.desc())
            .all()
        )

        if not books:
            typer.echo("No processed books found.")
            return

        # Table header
        typer.echo(
            f"{'ID':<6} {'Title':<40} {'Split':<10} {'Status':<14} {'Sync':<14} {'Chunks':<8} {'Created':<22}"
        )
        typer.echo("-" * 114)

        for book in books:
            created = (
                book.created_at.strftime("%Y-%m-%d %H:%M:%S")
                if book.created_at
                else "—"
            )
            chunk_count = len(book.chunks) if book.chunks else 0
            typer.echo(
                f"{book.id:<6} "
                f"{book.title[:38]:<40} "
                f"{book.split_mode:<10} "
                f"{book.processing_status:<14} "
                f"{book.downstream_sync_status:<14} "
                f"{chunk_count:<8} "
                f"{created:<22}"
            )

        typer.echo(f"\n{len(books)} book(s) found.")

    except Exception as exc:
        typer.echo(f"Error querying books: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    finally:
        session.close()
        db.close()
