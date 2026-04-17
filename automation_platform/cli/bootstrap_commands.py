"""Bootstrap workflow CLI — Typer subcommand group.

Provides the ``bootstrap`` subcommand group for the ``autoplatform``
CLI.  Maps CLI commands to :class:`BootstrapWorkflowRunner`.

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

bootstrap_app = typer.Typer(
    name="bootstrap",
    help="Bootstrap workflow — automated environment and project setup.",
    no_args_is_help=True,
)


@bootstrap_app.command("run")
def run_bootstrap(
    profile: str = typer.Option(
        ...,
        "--profile",
        help="Name of the setup profile to use.",
    ),
    force: bool = typer.Option(
        False,
        "--force",
        help="Overwrite existing files and directories.",
    ),
    base_dir: str = typer.Option(
        None,
        "--base-dir",
        help="Base directory for setup. Defaults to current directory.",
    ),
) -> None:
    """Run a bootstrap setup profile.

    Executes all steps in the named profile: create directories,
    generate starter files, clone repos, install dependencies.

    Never overwrites existing files unless --force is specified.

    \\b
    Available profiles:
        python-project       Standard Python project setup
        automation-platform  Automation platform workspace setup
    """
    cm = ConfigManager()
    cfg = cm.load()
    db = DatabaseManager(db_path=cfg.db_path)
    db.create_tables()
    session = db.get_session()

    try:
        storage = StorageManager(base_dir=cfg.data_dir.parent)
        output_dir = storage.workflow_output("bootstrap")

        from automation_platform.workflows.bootstrap.runner import (
            BootstrapWorkflowRunner,
        )

        runner = BootstrapWorkflowRunner(
            session=session,
            output_dir=output_dir,
        )

        config = {
            "profile": profile,
            "force": force,
        }
        if base_dir:
            config["base_dir"] = base_dir

        typer.echo(f"Running bootstrap with profile '{profile}' ...")
        if force:
            typer.echo("  (--force enabled: existing files will be overwritten)")

        result = asyncio.run(runner.run(config=config))

        typer.echo(f"\nResult: {result.status.value} — {result.message}")

        if result.data:
            data = result.data
            typer.echo(f"  Profile: {data.get('profile')}")
            typer.echo(f"  Steps completed: {data.get('steps_completed', 0)}")
            typer.echo(f"  Steps failed: {data.get('steps_failed', 0)}")

            report_path = data.get("report_path")
            if report_path:
                typer.echo(f"  Report: {report_path}")

            outcomes = data.get("outcomes", [])
            if outcomes:
                typer.echo("\n  Step details:")
                for o in outcomes:
                    icon = "✅" if o["success"] else "❌"
                    typer.echo(f"    {icon} {o['step']}: {o['message']}")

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


@bootstrap_app.command("profiles")
def list_profiles() -> None:
    """List available bootstrap setup profiles."""
    from automation_platform.workflows.bootstrap.setup_executor import (
        get_default_profiles,
    )

    profiles = get_default_profiles()

    if not profiles:
        typer.echo("No profiles available.")
        return

    typer.echo("Available bootstrap profiles:\n")
    for name, profile in sorted(profiles.items()):
        typer.echo(f"  {name}")
        typer.echo(f"    Environment: {profile.target_env}")
        typer.echo(f"    Description: {profile.description}")
        typer.echo(f"    Steps: {len(profile.steps)}")
        typer.echo()
