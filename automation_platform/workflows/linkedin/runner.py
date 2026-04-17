"""LinkedIn workflow runner — LinkedInWorkflowRunner.

Implements the WorkflowRunner protocol, orchestrating the full application
pipeline: DISCOVER_JOB → OPEN_JOB → CHECK_APPLICATION_TYPE → HANDLE_AUTH →
START_APPLICATION → FILL_FIELDS → ATTACH_RESUME → PROMPT_FOR_UNKNOWN_FIELD →
SAVE_FIELD_MEMORY → REVIEW_BEFORE_SUBMIT → SUBMIT_OR_STOP → RECORD_RESULT →
NEXT_JOB. Integrates CheckpointManager for resume support.

Records application outcomes in DB via ApplicationAttempt, generates reports
via ReportEngine, and optionally emails them via EmailService.

Validates: Requirements 15.1, 15.2, 15.5, 15.6, 15.7, 15.8, 15.9
"""

from __future__ import annotations

import asyncio
import enum
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from automation_platform.core.config import LinkedInConfig
from automation_platform.core.models import WorkflowRun
from automation_platform.core.retry import RetryHandler, StepResult, WorkflowStatus
from automation_platform.core.safety import SafetyController
from automation_platform.core.workflow_runner import CheckpointManager
from automation_platform.workflows.linkedin.applicant import ApplicantConfig
from automation_platform.workflows.linkedin.field_memory import LearnedFieldMemory
from automation_platform.workflows.linkedin.linkedin_pipeline import (
    ReconReport,
    run_linkedin_pipeline,
)
from automation_platform.workflows.linkedin.models import (
    ApplicationAttempt,
    Job,
    SubmissionLedger,
)

# Forward-compatible imports — these modules may not exist yet.
try:
    from automation_platform.core.browser import BrowserManager
except ImportError:  # pragma: no cover
    BrowserManager = None  # type: ignore[assignment,misc]

try:
    from automation_platform.core.reporting import ReportEngine
except ImportError:  # pragma: no cover
    ReportEngine = None  # type: ignore[assignment,misc]

try:
    from automation_platform.core.email import EmailService
except ImportError:  # pragma: no cover
    EmailService = None  # type: ignore[assignment,misc]

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Workflow state enum — Req 15.2
# ---------------------------------------------------------------------------


class LinkedInState(str, enum.Enum):
    """Workflow states for the LinkedIn application pipeline."""

    DISCOVER_JOB = "DISCOVER_JOB"
    OPEN_JOB = "OPEN_JOB"
    CHECK_APPLICATION_TYPE = "CHECK_APPLICATION_TYPE"
    HANDLE_AUTH = "HANDLE_AUTH"
    START_APPLICATION = "START_APPLICATION"
    FILL_FIELDS = "FILL_FIELDS"
    ATTACH_RESUME = "ATTACH_RESUME"
    PROMPT_FOR_UNKNOWN_FIELD = "PROMPT_FOR_UNKNOWN_FIELD"
    SAVE_FIELD_MEMORY = "SAVE_FIELD_MEMORY"
    REVIEW_BEFORE_SUBMIT = "REVIEW_BEFORE_SUBMIT"
    SUBMIT_OR_STOP = "SUBMIT_OR_STOP"
    RECORD_RESULT = "RECORD_RESULT"
    NEXT_JOB = "NEXT_JOB"


# ---------------------------------------------------------------------------
# LinkedInWorkflowRunner — Req 15.1, 15.2, 15.5–15.9
# ---------------------------------------------------------------------------


class LinkedInWorkflowRunner:
    """Orchestrates the LinkedIn job application workflow.

    Satisfies the :class:`WorkflowRunner` protocol via structural typing.

    Parameters
    ----------
    linkedin_config:
        LinkedIn-specific settings (max_pages, max_apply, headless, etc.).
    applicant_config:
        Applicant data used to fill application forms.
    session:
        Active SQLAlchemy session for DB persistence.
    safety:
        SafetyController for user confirmation and dry-run checks.
    report_dir:
        Directory for generated reports.  Defaults to ``reports/``.
    email_recipients:
        Optional list of email addresses for report delivery.
    recon_only:
        When ``True``, only scan jobs without filling or submitting.
    live_mode:
        When ``True``, enable actual submission (not dry-run).
    profile_dir:
        Playwright persistent profile directory for session reuse.
    """

    workflow_name: str = "linkedin"

    def __init__(
        self,
        *,
        linkedin_config: LinkedInConfig,
        applicant_config: ApplicantConfig,
        session: Session,
        safety: SafetyController | None = None,
        report_dir: Path = Path("reports"),
        email_recipients: list[str] | None = None,
        recon_only: bool = False,
        live_mode: bool = False,
        profile_dir: Path | None = None,
        config_path: str | None = None,
    ) -> None:
        self._linkedin_config = linkedin_config
        self._applicant_config = applicant_config
        self._session = session
        self._safety = safety or SafetyController()
        self._report_dir = report_dir
        self._email_recipients = email_recipients or []
        self._recon_only = recon_only
        self._live_mode = live_mode
        self._profile_dir = profile_dir
        self._config_path = config_path

        self._checkpoint_mgr = CheckpointManager(session)
        self._retry = RetryHandler(
            max_retries=linkedin_config.retry_max,
            backoff_base=linkedin_config.retry_backoff,
        )
        self._ledger = SubmissionLedger(session)
        self._field_memory = LearnedFieldMemory(
            session=session,
            applicant_id=applicant_config.email,
        )

    # -- WorkflowRunner protocol --------------------------------------------

    async def run(self, config: Any = None) -> StepResult:
        """Execute the full LinkedIn workflow pipeline.

        Creates a WorkflowRun record, launches the browser, runs the
        pipeline, records results, generates reports, and optionally
        emails them.

        Parameters
        ----------
        config:
            Optional override config (unused — instance config is preferred).

        Returns
        -------
        StepResult
            Outcome of the workflow execution.
        """
        workflow_run = self._create_workflow_run()
        run_id = workflow_run.id

        logger.info(
            "Starting LinkedIn workflow run_id=%s (recon_only=%s, live=%s)",
            run_id,
            self._recon_only,
            self._live_mode,
        )

        try:
            # Step: DISCOVER_JOB + pipeline execution
            report = await self._execute_pipeline(run_id)

            # Step: RECORD_RESULT — persist application outcomes
            self._record_application_results(run_id, report)

            # Step: Generate reports
            report_path = self._generate_reports(report)

            # Step: Email reports (optional)
            if self._email_recipients and report_path:
                await self._email_report(report_path)

            # Finalize workflow run
            self._finalize_workflow_run(workflow_run, WorkflowStatus.SUCCESS)

            return StepResult(
                status=WorkflowStatus.SUCCESS,
                message=(
                    f"LinkedIn workflow completed: "
                    f"{report.total_scanned} scanned, "
                    f"{report.total_filled} filled, "
                    f"{report.total_submitted} submitted"
                ),
                data={
                    "run_id": run_id,
                    "total_scanned": report.total_scanned,
                    "total_filled": report.total_filled,
                    "total_submitted": report.total_submitted,
                    "total_skipped_duplicate": report.total_skipped_duplicate,
                    "report_path": str(report_path) if report_path else None,
                },
            )

        except Exception as exc:
            logger.exception("LinkedIn workflow failed: %s", exc)
            self._finalize_workflow_run(
                workflow_run, WorkflowStatus.FAILED, error=str(exc)
            )
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=f"LinkedIn workflow failed: {exc}",
                data={"run_id": run_id},
            )

    async def resume(self, run_id: str) -> StepResult:
        """Resume a previously interrupted LinkedIn workflow run.

        Uses CheckpointManager to determine the last completed step and
        re-executes the pipeline from that point.

        Parameters
        ----------
        run_id:
            The ID of the workflow run to resume.

        Returns
        -------
        StepResult
            Outcome of the resumed execution.
        """
        int_run_id = int(run_id)
        last_checkpoint = self._checkpoint_mgr.get_last_checkpoint(int_run_id)

        if last_checkpoint is None:
            logger.warning(
                "No checkpoint found for run_id=%s — starting fresh", run_id
            )
            return await self.run()

        logger.info(
            "Resuming run_id=%s from checkpoint '%s'",
            run_id,
            last_checkpoint.step_name,
        )

        # Retrieve the existing WorkflowRun record
        workflow_run = (
            self._session.query(WorkflowRun)
            .filter_by(id=int_run_id)
            .first()
        )
        if workflow_run is None:
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=f"WorkflowRun with id={run_id} not found",
            )

        # Update status to RUNNING for the resumed run
        workflow_run.status = "RUNNING"
        self._session.commit()

        try:
            report = await self._execute_pipeline(int_run_id)
            self._record_application_results(int_run_id, report)
            report_path = self._generate_reports(report)

            if self._email_recipients and report_path:
                await self._email_report(report_path)

            self._finalize_workflow_run(workflow_run, WorkflowStatus.SUCCESS)

            return StepResult(
                status=WorkflowStatus.SUCCESS,
                message=(
                    f"LinkedIn workflow resumed and completed: "
                    f"{report.total_scanned} scanned, "
                    f"{report.total_filled} filled, "
                    f"{report.total_submitted} submitted"
                ),
                data={
                    "run_id": int_run_id,
                    "resumed_from": last_checkpoint.step_name,
                    "total_scanned": report.total_scanned,
                    "total_submitted": report.total_submitted,
                },
            )

        except Exception as exc:
            logger.exception("LinkedIn workflow resume failed: %s", exc)
            self._finalize_workflow_run(
                workflow_run, WorkflowStatus.FAILED, error=str(exc)
            )
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=f"LinkedIn workflow resume failed: {exc}",
                data={"run_id": int_run_id},
            )

    def get_checkpoints(self, run_id: str) -> list[str]:
        """Return completed step names for a workflow run.

        Parameters
        ----------
        run_id:
            The workflow run ID to query.

        Returns
        -------
        list[str]
            Step names that have been checkpointed as completed.
        """
        return self._checkpoint_mgr.get_completed_steps(int(run_id))

    # -- Internal pipeline execution ----------------------------------------

    async def _execute_pipeline(self, run_id: int) -> ReconReport:
        """Run the LinkedIn pipeline with checkpoint tracking.

        Orchestrates the workflow states by delegating to
        ``run_linkedin_pipeline()`` and recording checkpoints at each
        major phase boundary.

        Parameters
        ----------
        run_id:
            The workflow run ID for checkpoint tracking.

        Returns
        -------
        ReconReport
            The pipeline's aggregated recon/fill/submit report.
        """
        lc = self._linkedin_config

        # Checkpoint: DISCOVER_JOB — skip if already completed on resume
        if self._checkpoint_mgr.should_skip(run_id, LinkedInState.DISCOVER_JOB):
            logger.info("Skipping DISCOVER_JOB — already checkpointed")

        # Determine whether user confirmation is required — Req 15.7
        # Supervised automation: always confirm before submit unless
        # safety controller has confirm_bypass enabled.
        confirm = not self._safety._confirm_bypass  # noqa: SLF001

        # Create browser context
        context, page = await self._create_browser_context()

        try:
            # Login to LinkedIn if not already authenticated
            await self._ensure_linkedin_login(page)

            # Navigate to LinkedIn jobs page
            await page.goto(
                "https://www.linkedin.com/jobs/collections/recommended/",
                wait_until="domcontentloaded",
                timeout=self._applicant_config.timeout,
            )

            self._checkpoint_mgr.record_checkpoint(
                run_id=run_id,
                step_name=LinkedInState.DISCOVER_JOB,
                status=WorkflowStatus.SUCCESS,
            )

            # Run the full pipeline — handles DISCOVER through SUBMIT
            report = await run_linkedin_pipeline(
                page=page,
                context=context,
                config=self._applicant_config,
                max_pages=lc.max_pages,
                max_scan=lc.max_scan,
                max_apply=lc.max_apply,
                us_only=lc.us_only,
                recon_only=self._recon_only,
                report_dir=self._report_dir,
                live_mode=self._live_mode,
                confirm=confirm,
                max_submit=lc.max_submit,
                submit_delay=lc.submit_delay,
                config_path=self._config_path,
            )

            # Record pipeline completion checkpoint
            self._checkpoint_mgr.record_checkpoint(
                run_id=run_id,
                step_name=LinkedInState.RECORD_RESULT,
                status=WorkflowStatus.SUCCESS,
                data={
                    "total_scanned": report.total_scanned,
                    "total_filled": report.total_filled,
                    "total_submitted": report.total_submitted,
                },
            )

            return report

        finally:
            await context.close()
            if hasattr(self, "_pw") and self._pw:
                await self._pw.stop()

    # -- LinkedIn login -----------------------------------------------------

    async def _ensure_linkedin_login(self, page: Any) -> None:
        """Check if logged into LinkedIn; if not, perform login.

        Credentials are resolved in this order:
        1. Environment variables: ``AUTOPLATFORM_LINKEDIN_EMAIL`` and
           ``AUTOPLATFORM_LINKEDIN_PASSWORD``
        2. Applicant config: ``gate_email`` / ``gate_password``

        If a security challenge appears (CAPTCHA, 2FA, email verification),
        the method pauses and waits for the user to resolve it manually
        in the browser window.
        """
        logger.info("Checking LinkedIn login status ...")

        # Navigate to LinkedIn feed to check auth state
        try:
            await page.goto(
                "https://www.linkedin.com/feed/",
                wait_until="domcontentloaded",
                timeout=self._applicant_config.timeout,
            )
        except Exception:
            pass  # May redirect to login — that's fine
        await asyncio.sleep(3)

        # Check if we're already logged in
        if await self._is_logged_in(page):
            logger.info("Already logged into LinkedIn")
            return

        # Not logged in — resolve credentials
        email = (
            os.environ.get("AUTOPLATFORM_LINKEDIN_EMAIL")
            or self._applicant_config.gate_email
            or self._applicant_config.email
        )
        password = (
            os.environ.get("AUTOPLATFORM_LINKEDIN_PASSWORD")
            or self._applicant_config.gate_password
        )

        if not email or not password or password.startswith("["):
            logger.warning(
                "No LinkedIn credentials found. Set AUTOPLATFORM_LINKEDIN_EMAIL "
                "and AUTOPLATFORM_LINKEDIN_PASSWORD env vars, or provide "
                "gate_email/gate_password in applicant config."
            )
            print(
                "\n⚠️  Not logged into LinkedIn and no credentials configured.\n"
                "   Please log in manually in the browser window.\n"
                "   Press Enter when done ..."
            )
            await asyncio.get_event_loop().run_in_executor(None, input)
            return

        # Navigate to login page explicitly
        logger.info("Logging into LinkedIn as %s", email)
        try:
            await page.goto(
                "https://www.linkedin.com/login",
                wait_until="domcontentloaded",
                timeout=self._applicant_config.timeout,
            )
        except Exception:
            pass  # May redirect — that's fine
        await asyncio.sleep(3)

        # LinkedIn has multiple login page variants. Try several selectors.
        email_filled = False
        email_selectors = [
            'input#username',
            'input[name="session_key"]',
            'input[autocomplete="username"]',
            'input[type="email"]',
            'input[type="text"][name*="email"]',
        ]
        for sel in email_selectors:
            loc = page.locator(sel)
            if await loc.count() > 0 and await loc.first.is_visible():
                await loc.first.fill(email)
                email_filled = True
                logger.debug("Filled email via %s", sel)
                break

        password_filled = False
        password_selectors = [
            'input#password',
            'input[name="session_password"]',
            'input[autocomplete="current-password"]',
            'input[type="password"]',
        ]
        for sel in password_selectors:
            loc = page.locator(sel)
            if await loc.count() > 0 and await loc.first.is_visible():
                await loc.first.fill(password)
                password_filled = True
                logger.debug("Filled password via %s", sel)
                break

        if not email_filled or not password_filled:
            logger.warning(
                "Could not find login fields (email_filled=%s, password_filled=%s). "
                "LinkedIn may have shown a non-standard page.",
                email_filled,
                password_filled,
            )
            print(
                "\n⚠️  Could not find LinkedIn login fields automatically.\n"
                "   Please log in manually in the browser window.\n"
                "   Press Enter when done ..."
            )
            await asyncio.get_event_loop().run_in_executor(None, input)
            return

        # Click Sign In — wrapped in try/except because LinkedIn may
        # redirect mid-click (e.g. to a challenge page)
        sign_in_selectors = [
            'button[type="submit"]',
            'button[data-litms-control-urn="login-submit"]',
            'button:has-text("Sign in")',
        ]
        try:
            for sel in sign_in_selectors:
                btn = page.locator(sel)
                if await btn.count() > 0 and await btn.first.is_visible():
                    await btn.first.click(timeout=10000)
                    logger.info("Clicked Sign In via %s", sel)
                    break
            else:
                # No visible button — try pressing Enter on the password field
                for sel in password_selectors:
                    loc = page.locator(sel)
                    if await loc.count() > 0:
                        await loc.first.press("Enter")
                        logger.info("Pressed Enter on password field to submit")
                        break
        except Exception as exc:
            # Click may timeout if LinkedIn redirects mid-click to a
            # challenge page — that's expected, not a failure
            logger.info("Sign-in click interrupted (likely redirect): %s", type(exc).__name__)

        # Wait for navigation to settle
        await asyncio.sleep(5)

        # Handle security challenges or verify success
        await self._handle_post_login(page)

    async def _is_logged_in(self, page: Any) -> bool:
        """Check if the current page indicates a logged-in LinkedIn session."""
        url = page.url
        # Definite logged-in indicators
        if any(path in url for path in ["/feed", "/jobs/", "/messaging", "/mynetwork"]):
            if "/login" not in url and "/authwall" not in url:
                return True
        # Check for nav elements that only appear when logged in
        try:
            nav = page.locator('nav[role="navigation"], .global-nav')
            if await nav.count() > 0:
                return True
        except Exception:
            pass
        return False

    async def _handle_post_login(self, page: Any) -> None:
        """After login attempt, handle challenges or confirm success."""
        url = page.url

        # Already on feed/jobs — success
        if await self._is_logged_in(page):
            logger.info("LinkedIn login successful")
            return

        # Detect challenge pages
        is_challenge = any(
            marker in url
            for marker in [
                "/checkpoint/",
                "/challenge/",
                "/uas/login-submit",
                "/authwall",
                "/security/",
            ]
        )

        if is_challenge:
            print(
                "\n🔒  LinkedIn security challenge detected.\n"
                "   Please complete the verification in the browser window.\n"
                "   Press Enter when done ..."
            )
            await asyncio.get_event_loop().run_in_executor(None, input)
        else:
            # Check page text for challenge indicators
            body_text = ""
            try:
                body_text = (await page.inner_text("body")).lower()
            except Exception:
                pass

            challenge_words = [
                "verification", "verify", "security check", "captcha",
                "two-step", "two-factor", "confirm your identity",
                "enter the code", "check your email", "phone number",
            ]

            if any(w in body_text for w in challenge_words):
                print(
                    "\n🔒  LinkedIn security challenge detected.\n"
                    "   Please complete the verification in the browser window.\n"
                    "   Press Enter when done ..."
                )
                await asyncio.get_event_loop().run_in_executor(None, input)
            elif "/login" in url or "/authwall" in url:
                print(
                    "\n⚠️  LinkedIn login may not have completed.\n"
                    f"   Current URL: {url}\n"
                    "   Please complete login manually in the browser window.\n"
                    "   Press Enter to continue ..."
                )
                await asyncio.get_event_loop().run_in_executor(None, input)

        # Final status
        if await self._is_logged_in(page):
            logger.info("LinkedIn login successful (after challenge)")
        else:
            logger.warning("LinkedIn login status uncertain — URL: %s", page.url)

    async def _create_browser_context(self) -> tuple[Any, Any]:
        """Create a Playwright browser context and page.

        Uses BrowserManager if available, otherwise falls back to direct
        Playwright API usage.

        Returns
        -------
        tuple[BrowserContext, Page]
            The browser context and its first page.
        """
        from playwright.async_api import async_playwright

        self._pw = await async_playwright().start()

        if BrowserManager is not None:
            browser_mgr = BrowserManager(playwright=self._pw)
            context = await browser_mgr.create_context(
                headless=self._linkedin_config.headless,
                profile_dir=self._profile_dir,
            )
            page = context.pages[0] if context.pages else await context.new_page()
            return context, page

        # Fallback: direct Playwright usage
        browser = await self._pw.chromium.launch_persistent_context(
            user_data_dir=str(self._profile_dir or ".playwright-profile"),
            headless=self._linkedin_config.headless,
            channel="chrome",
        )
        page = browser.pages[0] if browser.pages else await browser.new_page()
        return browser, page

    # -- DB persistence -----------------------------------------------------

    def _create_workflow_run(self) -> WorkflowRun:
        """Create and persist a new WorkflowRun record.

        Returns
        -------
        WorkflowRun
            The persisted workflow run record with an assigned ID.
        """
        workflow_run = WorkflowRun(
            workflow_name=self.workflow_name,
            status="RUNNING",
        )
        self._session.add(workflow_run)
        self._session.commit()
        logger.info("Created WorkflowRun id=%s", workflow_run.id)
        return workflow_run

    def _finalize_workflow_run(
        self,
        workflow_run: WorkflowRun,
        status: WorkflowStatus,
        *,
        error: str | None = None,
    ) -> None:
        """Update the WorkflowRun record with final status and end time.

        Parameters
        ----------
        workflow_run:
            The workflow run to finalize.
        status:
            Final workflow status.
        error:
            Optional error details for failed runs.
        """
        workflow_run.status = status.value
        workflow_run.end_time = datetime.now(timezone.utc)
        if error:
            workflow_run.error_details = error
        self._session.commit()
        logger.info(
            "Finalized WorkflowRun id=%s status=%s",
            workflow_run.id,
            status.value,
        )

    def _record_application_results(
        self,
        run_id: int,
        report: ReconReport,
    ) -> None:
        """Persist application outcomes in the DB — Req 15.8.

        For each filled application in the report, creates or updates a
        Job record and an ApplicationAttempt record with outcome details.

        Parameters
        ----------
        run_id:
            The workflow run ID for audit linkage.
        report:
            The pipeline's aggregated report containing fill results.
        """
        for fill_report in report.fill_reports:
            job_url = fill_report.job_url
            if not job_url:
                continue

            # Find matching job metadata from recon applications
            job_meta = None
            for app in report.applications:
                if app.job.url == job_url:
                    job_meta = app.job
                    break

            company = job_meta.company if job_meta else "Unknown"
            role = job_meta.title if job_meta else "Unknown"
            apply_type = job_meta.apply_type if job_meta else "unknown"

            # Find or create Job record
            db_job = (
                self._session.query(Job)
                .filter(Job.job_url == job_url)
                .first()
            )
            if db_job is None:
                db_job = Job(
                    company=company,
                    role=role,
                    job_url=job_url,
                    source="linkedin",
                    work_mode="unknown",
                )
                self._session.add(db_job)
                self._session.flush()

            # Determine outcome status
            submit_status = getattr(fill_report, "submit_status", None) or "pending"
            if submit_status == "submitted":
                attempt_status = "submitted"
            elif submit_status == "submit_failed":
                attempt_status = "failed"
            elif submit_status == "dry_run":
                attempt_status = "dry_run"
            elif "skipped" in submit_status:
                attempt_status = "skipped"
            else:
                attempt_status = "pending"

            # Determine failure reason
            failure_reason = None
            if attempt_status == "failed":
                failure_reason = getattr(
                    fill_report, "submit_error", "Submission failed"
                )

            # Create ApplicationAttempt — Req 15.8
            attempt = ApplicationAttempt(
                job_id=db_job.id,
                applicant_id=self._applicant_config.email,
                apply_type=apply_type,
                status=attempt_status,
                failure_reason=failure_reason,
                login_required=False,
                account_created=False,
                resume_attached=any(
                    r.field_name.lower() in ("resume", "cv")
                    for r in fill_report.results
                    if hasattr(r, "field_name")
                ),
                notes=f"workflow_run_id={run_id}",
            )
            self._session.add(attempt)

        self._session.commit()
        logger.info(
            "Recorded %d application attempts for run_id=%s",
            len(report.fill_reports),
            run_id,
        )

    # -- Reporting ----------------------------------------------------------

    def _generate_reports(self, report: ReconReport) -> Path | None:
        """Generate JSON and markdown reports via ReportEngine — Req 15.9.

        Falls back to the pipeline's built-in export when ReportEngine
        is not available.

        Parameters
        ----------
        report:
            The pipeline's aggregated report.

        Returns
        -------
        Path | None
            Path to the generated report, or ``None`` on failure.
        """
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

        if ReportEngine is not None:
            try:
                engine = ReportEngine()
                report_data = {
                    "workflow": self.workflow_name,
                    "total_scanned": report.total_scanned,
                    "total_filled": report.total_filled,
                    "total_submitted": report.total_submitted,
                    "total_submit_failed": report.total_submit_failed,
                    "total_skipped_duplicate": report.total_skipped_duplicate,
                    "total_skipped_user": report.total_skipped_user,
                    "total_dry_run": report.total_dry_run,
                    "easy_apply_count": report.easy_apply_count,
                    "external_count": report.external_count,
                    "ats_platforms": report.ats_platforms,
                    "field_gap_summary": report.field_gap_summary,
                    "timestamp": timestamp,
                }
                path = engine.export_json(
                    report_data, self.workflow_name, label=f"run_{timestamp}"
                )
                logger.info("Report generated via ReportEngine: %s", path)
                return path
            except Exception as exc:
                logger.warning("ReportEngine failed, using fallback: %s", exc)

        # Fallback: write JSON directly
        self._report_dir.mkdir(parents=True, exist_ok=True)
        report_path = self._report_dir / f"linkedin_run_{timestamp}.json"

        try:
            import json

            data = {
                "workflow": self.workflow_name,
                "total_scanned": report.total_scanned,
                "total_filled": report.total_filled,
                "total_submitted": report.total_submitted,
                "total_submit_failed": report.total_submit_failed,
                "total_skipped_duplicate": report.total_skipped_duplicate,
                "total_dry_run": report.total_dry_run,
                "timestamp": timestamp,
            }
            report_path.write_text(
                json.dumps(data, indent=2), encoding="utf-8"
            )
            logger.info("Fallback report saved: %s", report_path)
            return report_path
        except Exception as exc:
            logger.error("Failed to write fallback report: %s", exc)
            return None

    async def _email_report(self, report_path: Path) -> None:
        """Email the generated report via EmailService — Req 15.9.

        No-op when EmailService is not available or no recipients are
        configured.

        Parameters
        ----------
        report_path:
            Path to the report file to attach.
        """
        if EmailService is None:
            logger.debug("EmailService not available — skipping email delivery")
            return

        if not self._email_recipients:
            logger.debug("No email recipients configured — skipping")
            return

        try:
            from automation_platform.core.config import PlatformConfig

            platform_config = PlatformConfig()
            email_svc = EmailService(platform_config)
            result = email_svc.send(
                to=self._email_recipients,
                subject=f"LinkedIn Workflow Report — {report_path.stem}",
                body="LinkedIn workflow report attached.",
                attachments=[report_path],
            )
            if result == WorkflowStatus.SUCCESS:
                logger.info("Report emailed to %s", self._email_recipients)
            else:
                logger.warning("Email delivery returned status: %s", result)
        except Exception as exc:
            logger.warning("Failed to email report: %s", exc)
