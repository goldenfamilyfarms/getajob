"""Platform-level CLI commands: init, status, report, run-all-pending.

Provides the ``platform`` subcommand group for the ``autoplatform`` CLI.
These commands manage the platform itself rather than individual workflows.

Validates: Requirements 35.1, 35.2, 35.3, 35.4, 35.9
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer

from automation_platform.core.config import ConfigError, ConfigManager
from automation_platform.core.database import DatabaseError, DatabaseManager
from automation_platform.core.models import WorkflowRun
from automation_platform.core.storage import StorageError, StorageManager

platform_app = typer.Typer(
    name="platform",
    help="Platform management commands — init, status, report, run-all-pending.",
    no_args_is_help=True,
)


def _resolve_base_dir(base_dir: str | None) -> Path:
    """Resolve the platform base directory, defaulting to cwd."""
    return Path(base_dir).resolve() if base_dir else Path.cwd().resolve()


@platform_app.command()
def init(
    base_dir: Optional[str] = typer.Option(
        None,
        "--base-dir",
        help="Platform root directory. Defaults to current working directory.",
    ),
    profile: Optional[str] = typer.Option(
        None,
        "--profile",
        help="User profile name for configuration loading.",
    ),
) -> None:
    """Initialize the platform: create DB tables, directory structures, validate config."""
    resolved = _resolve_base_dir(base_dir)
    typer.echo(f"Initializing platform in {resolved} ...")

    # Step 1: Validate configuration
    typer.echo("  Validating configuration...")
    try:
        config_dir = resolved / "config"
        cm = ConfigManager(profile_name=profile, config_dir=config_dir)
        cfg = cm.load()
        typer.echo("  Configuration loaded successfully.")
    except ConfigError as exc:
        typer.echo(f"  Configuration error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    # Step 2: Create directory structures
    typer.echo("  Creating directory structures...")
    try:
        storage = StorageManager(base_dir=resolved)
        storage.reports_dir()
        storage.logs_dir()
        storage.config_dir()
        typer.echo("  Directories created.")
    except StorageError as exc:
        typer.echo(f"  Storage error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    # Step 3: Initialize database
    typer.echo("  Initializing database...")
    try:
        db_path = resolved / cfg.db_path if not cfg.db_path.is_absolute() else cfg.db_path
        db = DatabaseManager(db_path=db_path)
        db.create_tables()
        db.close()
        typer.echo(f"  Database ready at {db_path}.")
    except DatabaseError as exc:
        typer.echo(f"  Database error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo("Platform initialized successfully.")


@platform_app.command()
def status(
    base_dir: Optional[str] = typer.Option(
        None,
        "--base-dir",
        help="Platform root directory. Defaults to current working directory.",
    ),
    limit: int = typer.Option(
        20,
        "--limit",
        "-n",
        help="Maximum number of recent runs to display.",
    ),
    workflow: Optional[str] = typer.Option(
        None,
        "--workflow",
        "-w",
        help="Filter runs by workflow name.",
    ),
) -> None:
    """Show recent workflow run history."""
    resolved = _resolve_base_dir(base_dir)

    try:
        cm = ConfigManager(config_dir=resolved / "config")
        cfg = cm.load()
        db_path = resolved / cfg.db_path if not cfg.db_path.is_absolute() else cfg.db_path
        db = DatabaseManager(db_path=db_path)
    except (ConfigError, DatabaseError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    try:
        with db.get_session() as session:
            query = session.query(WorkflowRun).order_by(WorkflowRun.start_time.desc())
            if workflow:
                query = query.filter(WorkflowRun.workflow_name == workflow)
            runs = query.limit(limit).all()

        if not runs:
            typer.echo("No workflow runs found.")
            return

        # Table header
        typer.echo(
            f"{'ID':<6} {'Workflow':<24} {'Status':<18} {'Started':<22} {'Ended':<22}"
        )
        typer.echo("-" * 92)

        for run in runs:
            started = run.start_time.strftime("%Y-%m-%d %H:%M:%S") if run.start_time else "—"
            ended = run.end_time.strftime("%Y-%m-%d %H:%M:%S") if run.end_time else "—"
            typer.echo(
                f"{run.id:<6} {run.workflow_name:<24} {run.status:<18} {started:<22} {ended:<22}"
            )

        typer.echo(f"\nShowing {len(runs)} run(s).")
    except Exception as exc:
        typer.echo(f"Error querying runs: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    finally:
        db.close()


@platform_app.command()
def report(
    base_dir: Optional[str] = typer.Option(
        None,
        "--base-dir",
        help="Platform root directory. Defaults to current working directory.",
    ),
    workflow: Optional[str] = typer.Option(
        None,
        "--workflow",
        "-w",
        help="Filter reports by workflow name (substring match on filename).",
    ),
) -> None:
    """List report files in the reports directory."""
    resolved = _resolve_base_dir(base_dir)

    try:
        storage = StorageManager(base_dir=resolved)
        reports_path = storage.reports_dir()
    except StorageError as exc:
        typer.echo(f"Storage error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    report_files = sorted(reports_path.iterdir()) if reports_path.is_dir() else []
    # Filter to actual files only
    report_files = [f for f in report_files if f.is_file()]

    if workflow:
        report_files = [f for f in report_files if workflow in f.name]

    if not report_files:
        msg = "No reports found"
        if workflow:
            msg += f" for workflow '{workflow}'"
        typer.echo(f"{msg}.")
        return

    typer.echo(f"{'Filename':<50} {'Size':>10} {'Modified':<22}")
    typer.echo("-" * 82)

    for f in report_files:
        stat = f.stat()
        size_str = _format_size(stat.st_size)
        from datetime import datetime, timezone

        modified = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        typer.echo(f"{f.name:<50} {size_str:>10} {modified:<22}")

    typer.echo(f"\n{len(report_files)} report(s) found.")


@platform_app.command("run-all-pending")
def run_all_pending(
    base_dir: Optional[str] = typer.Option(
        None,
        "--base-dir",
        help="Platform root directory. Defaults to current working directory.",
    ),
) -> None:
    """Execute all workflows with pending work in dependency order.

    This is a placeholder — actual execution requires all workflow runners
    to be registered. Use individual workflow commands for now.
    """
    typer.echo(
        "run-all-pending: Not yet implemented.\n"
        "Workflow runners must be registered before this command can execute.\n"
        "Use individual workflow subcommands (e.g. `autoplatform linkedin run`) instead."
    )


def _format_size(size_bytes: int) -> str:
    """Format a byte count into a human-readable string."""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    else:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
