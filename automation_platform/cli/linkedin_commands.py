"""LinkedIn workflow CLI — backward-compatible Typer subcommand group.

Provides the ``linkedin`` subcommand group for the ``autoplatform`` CLI.
Maps CLI flags to :class:`LinkedInConfig`, :class:`ApplicantConfig`, and
:class:`LinkedInWorkflowRunner` invocation.

Backward compatibility with existing ``global-cli-commands.md`` flags is
preserved: --applicant, --recon-only, --us-only, --live, --confirm,
--no-confirm, --max-submit, --ledger-path, --submit-delay, --max-pages,
--max-scan, --max-apply, --headless, --report-dir, --resume, --overrides.

Validates: Requirements 1.5, 35.5, 35.10
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Optional

import typer

from automation_platform.core.config import ConfigManager, LinkedInConfig
from automation_platform.core.database import DatabaseManager
from automation_platform.core.safety import SafetyController
from automation_platform.workflows.linkedin.applicant import (
    ApplicantConfig,
    get_applicant,
    load_config,
)
from automation_platform.workflows.linkedin.runner import LinkedInWorkflowRunner

logger = logging.getLogger(__name__)

linkedin_app = typer.Typer(
    name="linkedin",
    help="LinkedIn job application workflow — recon, fill, and submit.",
    no_args_is_help=True,
)


@linkedin_app.command()
def run(
    applicant: str = typer.Option(
        "derrick",
        "--applicant",
        help="Applicant name from the registry (e.g. derrick, andre).",
    ),
    recon_only: bool = typer.Option(
        False,
        "--recon-only",
        help="Only scan jobs — don't fill or submit.",
    ),
    us_only: bool = typer.Option(
        True,
        "--us-only",
        help="Filter to US-based or Remote positions only.",
    ),
    live: bool = typer.Option(
        False,
        "--live",
        help="Enable actual submission (default: dry-run).",
    ),
    confirm: bool = typer.Option(
        True,
        "--confirm/--no-confirm",
        help="Require user confirmation before each submission.",
    ),
    max_submit: int = typer.Option(
        5,
        "--max-submit",
        help="Maximum submissions per run.",
    ),
    ledger_path: Optional[str] = typer.Option(
        None,
        "--ledger-path",
        help="Path to legacy JSON ledger for migration.",
    ),
    submit_delay: float = typer.Option(
        5.0,
        "--submit-delay",
        help="Delay in seconds between submissions.",
    ),
    max_pages: int = typer.Option(
        3,
        "--max-pages",
        help="Max LinkedIn result pages to scrape.",
    ),
    max_scan: int = typer.Option(
        20,
        "--max-scan",
        help="Max jobs to scan for fields.",
    ),
    max_apply: int = typer.Option(
        5,
        "--max-apply",
        help="Max jobs to auto-fill after recon.",
    ),
    headless: bool = typer.Option(
        False,
        "--headless",
        help="Run browser in headless mode.",
    ),
    report_dir: Path = typer.Option(
        Path("reports"),
        "--report-dir",
        help="Directory for report output.",
    ),
    resume_run: Optional[str] = typer.Option(
        None,
        "--resume",
        help="Resume a previous run by run_id.",
    ),
    overrides: Optional[str] = typer.Option(
        None,
        "--overrides",
        help="JSON string of config overrides.",
    ),
) -> None:
    """Run the LinkedIn job application workflow.

    Discovers jobs, autofills applications, and optionally submits them.
    Supports recon-only mode, US-only filtering, live submission with
    confirmation, and checkpoint-based resume.
    """
    # -- Resolve applicant profile ------------------------------------------
    try:
        profile = get_applicant(applicant)
    except KeyError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    typer.echo(f"Applicant: {profile.name}")

    # -- Load applicant config ----------------------------------------------
    resume_path = Path(profile.config_path).parent / "resume.md"
    overrides_path = Path(profile.config_path)

    # Apply JSON string overrides if provided
    override_dict: dict = {}
    if overrides:
        try:
            override_dict = json.loads(overrides)
        except json.JSONDecodeError as exc:
            typer.echo(f"Error: Invalid --overrides JSON: {exc}", err=True)
            raise typer.Exit(code=1) from exc

    try:
        applicant_config = load_config(
            resume_path=resume_path,
            overrides_path=overrides_path,
        )
        # Apply runtime overrides on top
        if override_dict:
            merged = {**applicant_config.model_dump(), **override_dict}
            applicant_config = ApplicantConfig(**merged)
    except Exception as exc:
        typer.echo(f"Error loading applicant config: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    # -- Build LinkedInConfig -----------------------------------------------
    linkedin_config = LinkedInConfig(
        max_pages=max_pages,
        max_scan=max_scan,
        max_apply=max_apply,
        max_submit=max_submit,
        submit_delay=submit_delay,
        headless=headless,
        us_only=us_only,
    )

    # -- Safety controller --------------------------------------------------
    safety = SafetyController(
        dry_run=not live,
        confirm_bypass=not confirm,
    )

    # -- Database session ---------------------------------------------------
    cm = ConfigManager()
    platform_cfg = cm.load()
    db_path = platform_cfg.db_path
    db = DatabaseManager(db_path=db_path)
    db.create_tables()
    session = db.get_session()

    # -- Migrate legacy ledger if provided ----------------------------------
    if ledger_path:
        _migrate_legacy_ledger(session, Path(ledger_path))

    # -- Create runner and execute ------------------------------------------
    runner = LinkedInWorkflowRunner(
        linkedin_config=linkedin_config,
        applicant_config=applicant_config,
        session=session,
        safety=safety,
        report_dir=report_dir,
        recon_only=recon_only,
        live_mode=live,
        profile_dir=Path(profile.profile_dir),
        config_path=profile.config_path,
    )

    typer.echo(
        f"Running LinkedIn workflow "
        f"(recon_only={recon_only}, live={live}, us_only={us_only}, "
        f"headless={headless}, max_pages={max_pages}, max_scan={max_scan}, "
        f"max_apply={max_apply}, max_submit={max_submit})"
    )

    try:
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
    except Exception as exc:
        typer.echo(f"\nWorkflow error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    finally:
        session.close()
        db.close()


def _migrate_legacy_ledger(session: "Session", ledger_path: Path) -> None:
    """Import entries from a legacy JSON ledger into the DB-backed ledger.

    Delegates to :meth:`SubmissionLedger.migrate_from_json` which handles
    deduplication, Job record creation, and entry insertion.

    Parameters
    ----------
    session:
        Active SQLAlchemy session.
    ledger_path:
        Path to the legacy JSON ledger file.
    """
    if not ledger_path.is_file():
        typer.echo(f"Warning: Ledger file not found at {ledger_path}, skipping migration.")
        return

    try:
        from automation_platform.workflows.linkedin.models import SubmissionLedger

        ledger = SubmissionLedger(session)
        counts = ledger.migrate_from_json(ledger_path)
        session.commit()
        typer.echo(
            f"Legacy ledger migration: {counts['migrated']} migrated, "
            f"{counts['skipped']} skipped, {counts['total']} total."
        )
    except Exception as exc:
        typer.echo(f"Warning: Legacy ledger migration failed: {exc}")
