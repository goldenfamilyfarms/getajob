"""CLI entry point and orchestrator for the autofill_pw package.

Provides ``parse_args`` for CLI argument parsing and ``run`` for the main
orchestration loop: load config → load job queue → for each job: navigate →
find apply → scan-match-fill cycle (via multi-page handler) → generate
report → print batch summary.

Public API
----------
- :func:`parse_args` — parse ``--config``, ``--dry-run``, ``--easy-only``,
  ``--search-url``, ``--max-pages``, ``--external-only``
- :func:`run` — main orchestration entry point
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from urllib.parse import urlparse

from autofill_pw.config import ApplicantConfig, load_config, update_config_custom_answer
from autofill_pw.ats_registry import identify_platform
from autofill_pw.db_bridge import DBBridge
from autofill_pw.filler import fill_field
from autofill_pw.job_queue import (
    JobEntry,
    LiveJobEntry,
    ScrapedJobCard,
    build_live_queue,
    export_queue_summary,
    load_job_queue,
)
from autofill_pw.linkedin_scraper import resolve_external_url, scrape_linkedin_search
from autofill_pw.matcher import match_field
from autofill_pw.models import BatchSummary, FillAction, FillReport, FillResult
from autofill_pw.multipage import handle_multipage
from autofill_pw.navigator import find_and_click_apply_button, navigate_to_job
from autofill_pw.prompt import build_regex_pattern, prompt_for_field
from autofill_pw.report import (
    export_report_json,
    generate_report,
    print_batch_summary,
    print_report,
)
from autofill_pw.scanner import scan_form
from autofill_pw.scanner import FieldInventory
from autofill_pw.site_classifier import (
    PageClassification,
    attempt_sign_in,
    classify_external_page,
    detect_captcha,
    load_learned_actions,
    save_learned_actions,
)
from automation_platform.core.status_mapper import map_status_to_stage

logger = logging.getLogger(__name__)


# ── Browser protocol ───────────────────────────────────────────────────────

class BrowserAdapter(Protocol):
    """Minimal browser interface expected by the orchestrator.

    In production the Kiro agent supplies an adapter that calls the
    Playwright MCP tools.  In tests a lightweight fake is injected.

    This protocol is a superset of :class:`ScraperBrowserOps` and
    :class:`ClassifierBrowserOps`, so a single adapter instance can be
    passed to both the scraper and classifier modules.
    """

    def navigate(self, url: str) -> None: ...
    def click(self, ref: str) -> None: ...
    def type(self, ref: str, text: str) -> None: ...
    def select_option(self, ref: str, value: str) -> None: ...
    def snapshot(self) -> dict: ...
    def triple_click(self, ref: str) -> None: ...
    def wait_for(self, *, time: float) -> None: ...
    def get_tabs(self) -> list[dict]: ...
    def select_tab(self, index: int) -> None: ...
    def close_tab(self) -> None: ...


# ── Crawl data models ─────────────────────────────────────────────────────

@dataclass
class CrawlResult:
    """Result of crawling a single external job URL."""

    job_id: str
    title: str
    company: str
    domain: str
    external_url: str | None
    ats_platform: str | None  # Name from ATS_Registry or None
    classification: str  # PageClassification value
    field_count: int
    field_inventory: FieldInventory | None
    status: str  # "crawled", "timeout", "captcha_blocked", "error"


@dataclass
class CrawlSummary:
    """Aggregate summary of a crawl run."""

    total_entries: int
    crawled_count: int
    timeout_count: int
    captcha_blocked_count: int
    error_count: int
    new_ats_domains: list[str]
    results: list[CrawlResult]


# ── Crawl pipeline ─────────────────────────────────────────────────────────

def run_crawl(
    crawl_list_path: Path,
    *,
    browser: BrowserAdapter,
    timeout: int = 30,
) -> CrawlSummary:
    """Crawl external job URLs and produce structured results.

    Loads entries from a JSON crawl list file and processes each one:

    1. If ``externalUrl`` is empty, call :func:`resolve_external_url` to
       populate it from the LinkedIn job detail page.
    2. Call :func:`identify_platform` to check if the domain is a known
       ATS platform.
    3. Call :func:`classify_external_page` to classify the landing page.
    4. If the classification is ``direct_apply``, call :func:`scan_form`
       to capture the form field inventory.
    5. Record the entry as a :class:`CrawlResult`.

    Timeout and CAPTCHA conditions are caught and recorded without
    stopping the crawl.

    Parameters
    ----------
    crawl_list_path : Path
        Path to a JSON file containing crawl target entries.  Each entry
        must have keys: ``jobId``, ``title``, ``company``, ``domain``,
        ``externalUrl``, ``linkedinUrl``.
    browser : BrowserAdapter
        Browser adapter for Playwright MCP operations.
    timeout : int
        Maximum time in seconds to wait for external URL resolution
        (default 30).

    Returns
    -------
    CrawlSummary
        Aggregated crawl results with counts and new ATS domain list.
    """
    # Load entries from the crawl list JSON file
    raw = crawl_list_path.read_text(encoding="utf-8")
    entries = json.loads(raw)

    results: list[CrawlResult] = []
    crawled_count = 0
    timeout_count = 0
    captcha_blocked_count = 0
    error_count = 0
    new_ats_domains: list[str] = []

    for entry in entries:
        job_id = entry.get("jobId", "")
        title = entry.get("title", "")
        company = entry.get("company", "")
        domain = entry.get("domain", "unknown")
        external_url = entry.get("externalUrl", "")
        linkedin_url = entry.get("linkedinUrl", "")

        logger.info(
            "Crawling entry: %s — %s (domain=%s)", title, company, domain,
        )

        try:
            # Step 1: Resolve external URL if empty
            if not external_url:
                logger.info(
                    "External URL empty — resolving from LinkedIn: %s",
                    linkedin_url,
                )
                resolved_url = resolve_external_url(
                    linkedin_url,
                    browser=browser,
                    timeout=timeout * 1000,  # convert seconds to ms
                )
                if resolved_url:
                    external_url = resolved_url
                    # Update domain from the resolved URL
                    parsed = urlparse(external_url)
                    if parsed.hostname:
                        domain = parsed.hostname
                    logger.info("Resolved external URL: %s", external_url)
                else:
                    logger.warning(
                        "Could not resolve external URL for %s", title,
                    )
                    results.append(CrawlResult(
                        job_id=job_id,
                        title=title,
                        company=company,
                        domain=domain,
                        external_url=None,
                        ats_platform=None,
                        classification="unknown",
                        field_count=0,
                        field_inventory=None,
                        status="timeout",
                    ))
                    timeout_count += 1
                    continue

            # Step 2: Identify ATS platform from the URL
            platform = identify_platform(external_url)
            ats_platform_name = platform.name if platform else None

            if ats_platform_name:
                logger.info("Identified ATS platform: %s", ats_platform_name)
            else:
                logger.info("No known ATS platform for domain: %s", domain)
                if domain not in new_ats_domains and domain != "unknown":
                    new_ats_domains.append(domain)

            # Step 3: Classify the external page
            classification_result = classify_external_page(
                external_url,
                browser=browser,
            )
            classification = classification_result.classification

            # Check for CAPTCHA in classification signals
            if "CAPTCHA detected" in classification_result.signals:
                logger.warning(
                    "CAPTCHA blocked for %s (%s)", title, external_url,
                )
                results.append(CrawlResult(
                    job_id=job_id,
                    title=title,
                    company=company,
                    domain=domain,
                    external_url=external_url,
                    ats_platform=ats_platform_name,
                    classification=classification.value,
                    field_count=0,
                    field_inventory=None,
                    status="captcha_blocked",
                ))
                captcha_blocked_count += 1
                continue

            logger.info(
                "Classification: %s (confidence=%s)",
                classification.value,
                classification_result.confidence,
            )

            # Step 4: Scan form for direct_apply pages
            field_inventory: FieldInventory | None = None
            field_count = 0

            if classification == PageClassification.DIRECT_APPLY:
                snapshot = browser.snapshot()
                field_inventory = scan_form(snapshot)
                field_count = (
                    len(field_inventory.standard_fields)
                    + len(field_inventory.custom_questions)
                    + len(field_inventory.eeoc_fields)
                    + len(field_inventory.file_inputs)
                )
                logger.info("Scanned %d form fields", field_count)

            # Record successful crawl result
            results.append(CrawlResult(
                job_id=job_id,
                title=title,
                company=company,
                domain=domain,
                external_url=external_url,
                ats_platform=ats_platform_name,
                classification=classification.value,
                field_count=field_count,
                field_inventory=field_inventory,
                status="crawled",
            ))
            crawled_count += 1

        except TimeoutError:
            logger.warning("Timeout processing entry: %s", title)
            results.append(CrawlResult(
                job_id=job_id,
                title=title,
                company=company,
                domain=domain,
                external_url=external_url or None,
                ats_platform=None,
                classification="unknown",
                field_count=0,
                field_inventory=None,
                status="timeout",
            ))
            timeout_count += 1

        except Exception as exc:
            logger.error(
                "Error processing entry %s: %s", title, exc,
            )
            results.append(CrawlResult(
                job_id=job_id,
                title=title,
                company=company,
                domain=domain,
                external_url=external_url or None,
                ats_platform=None,
                classification="unknown",
                field_count=0,
                field_inventory=None,
                status="error",
            ))
            error_count += 1

    # Build and return the CrawlSummary
    summary = CrawlSummary(
        total_entries=len(entries),
        crawled_count=crawled_count,
        timeout_count=timeout_count,
        captcha_blocked_count=captcha_blocked_count,
        error_count=error_count,
        new_ats_domains=new_ats_domains,
        results=results,
    )

    logger.info(
        "Crawl complete: %d total, %d crawled, %d timeout, "
        "%d captcha_blocked, %d error, %d new ATS domains",
        summary.total_entries,
        summary.crawled_count,
        summary.timeout_count,
        summary.captcha_blocked_count,
        summary.error_count,
        len(summary.new_ats_domains),
    )

    return summary


# ── CLI argument parsing ───────────────────────────────────────────────────

def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for autofill and discovery modes.

    Supports the original autofill arguments (``--config``, ``--dry-run``,
    ``--easy-only``) as well as discovery-mode arguments (``--search-url``,
    ``--max-pages``, ``--external-only``).

    Parameters
    ----------
    argv : list[str] | None
        Argument list to parse.  Defaults to ``sys.argv[1:]``.

    Returns
    -------
    argparse.Namespace
        Parsed arguments with attributes ``config``, ``dry_run``,
        ``easy_only``, ``search_url``, ``max_pages``, ``external_only``.
    """
    parser = argparse.ArgumentParser(
        description="Auto-fill LinkedIn Easy Apply job applications via Playwright MCP.",
    )
    parser.add_argument(
        "--config",
        default="applicant_config.json",
        help="Path to applicant config file (default: applicant_config.json)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Scan and match fields without filling; output planned actions",
    )
    parser.add_argument(
        "--easy-only",
        action="store_true",
        default=False,
        help="Only process jobs where isEasy is true",
    )
    parser.add_argument(
        "--search-url",
        default=None,
        help="LinkedIn job search URL to scrape for discovery mode",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=3,
        help="Maximum number of search result pages to scrape (default: 3)",
    )
    parser.add_argument(
        "--external-only",
        action="store_true",
        default=False,
        help="Only process external (non-Easy Apply) jobs",
    )
    return parser.parse_args(argv)


# ── Per-job processing ─────────────────────────────────────────────────────

def _process_job(
    job: JobEntry,
    config: ApplicantConfig,
    config_path: str,
    *,
    browser: BrowserAdapter,
    dry_run: bool = False,
) -> FillReport:
    """Process a single job application.

    Steps:
    1. Navigate to the job URL.
    2. Find and click the Apply button.
    3. Run the scan-match-fill cycle (placeholder — wired in Task 15.2).
    4. Generate and return a FillReport.

    In dry-run mode, navigation and apply-button clicks are skipped;
    only planned FillActions are collected.

    Unexpected errors are caught, recorded in the report, and do not
    propagate — the caller can continue to the next job.
    """
    results: list[FillResult] = []
    config_path_obj = Path(config_path)

    try:
        if dry_run:
            # In dry-run mode we still navigate and scan, but skip fill/click
            logger.info("[DRY-RUN] Processing job: %s — %s", job.title, job.url)
            nav_result = navigate_to_job(job.url, browser=browser)
            if isinstance(nav_result, FillResult):
                results.append(nav_result)
                return generate_report(job.url, job.title, config_path, results)

            snapshot = nav_result
            form_snapshot = find_and_click_apply_button(snapshot, browser=browser)
            if form_snapshot is None:
                results.append(
                    FillResult(
                        field_name="__navigation__",
                        status="skipped",
                        value_intended=job.url,
                        error="no apply button found",
                    )
                )
                return generate_report(job.url, job.title, config_path, results)

            # Dry-run: scan and match without filling
            def _dry_run_page(snap: dict) -> list[FillResult]:
                page_results: list[FillResult] = []
                inventory = scan_form(snap)
                all_fields = (
                    inventory.standard_fields
                    + inventory.custom_questions
                    + inventory.eeoc_fields
                )
                for fld in all_fields:
                    value, source = match_field(fld, config)
                    if value is not None:
                        page_results.append(
                            FillResult(
                                field_name=fld.name,
                                status="skipped",
                                value_intended=value,
                                ref_used=fld.ref,
                                source=source,
                                error="dry-run: fill skipped",
                            )
                        )
                    else:
                        page_results.append(
                            FillResult(
                                field_name=fld.name,
                                status="unmatched",
                                value_intended="",
                                ref_used=fld.ref,
                                source="unmatched",
                            )
                        )
                for fld in inventory.file_inputs:
                    page_results.append(
                        FillResult(
                            field_name=fld.name,
                            status="skipped",
                            value_intended=config.resume_path,
                            ref_used=fld.ref,
                            source="standard",
                            error="dry-run: file upload skipped",
                        )
                    )
                return page_results

            cycle_results = handle_multipage(
                _dry_run_page, browser=browser
            )
            results.extend(cycle_results)
        else:
            logger.info("Processing job: %s — %s", job.title, job.url)

            # Step 1: Navigate
            nav_result = navigate_to_job(job.url, browser=browser)
            if isinstance(nav_result, FillResult):
                results.append(nav_result)
                return generate_report(job.url, job.title, config_path, results)

            snapshot = nav_result

            # Step 2: Find and click Apply button
            form_snapshot = find_and_click_apply_button(snapshot, browser=browser)
            if form_snapshot is None:
                results.append(
                    FillResult(
                        field_name="__navigation__",
                        status="skipped",
                        value_intended=job.url,
                        error="no apply button found",
                    )
                )
                return generate_report(job.url, job.title, config_path, results)

            # Step 3: Scan-match-fill cycle via handle_multipage
            def _fill_page(snap: dict) -> list[FillResult]:
                page_results: list[FillResult] = []
                inventory = scan_form(snap)
                all_fields = (
                    inventory.standard_fields
                    + inventory.custom_questions
                    + inventory.eeoc_fields
                )
                for fld in all_fields:
                    value, source = match_field(fld, config)
                    if value is not None:
                        result = fill_field(
                            fld,
                            value,
                            browser=browser,
                            snapshot=snap,
                            retry_max=config.retry_max,
                            retry_backoff=config.retry_backoff,
                        )
                        result.source = source
                        page_results.append(result)
                    else:
                        # Unmatched — prompt the user
                        answer = prompt_for_field(fld, job.title)
                        if answer is not None:
                            result = fill_field(
                                fld,
                                answer,
                                browser=browser,
                                snapshot=snap,
                                retry_max=config.retry_max,
                                retry_backoff=config.retry_backoff,
                            )
                            result.source = "learned"
                            page_results.append(result)
                            # Learn the answer for future use
                            pattern = build_regex_pattern(fld.name)
                            update_config_custom_answer(
                                config_path_obj, pattern, answer
                            )
                            logger.info(
                                "Learned answer for %r → %r",
                                fld.name,
                                answer,
                            )
                        else:
                            page_results.append(
                                FillResult(
                                    field_name=fld.name,
                                    status="skipped",
                                    value_intended="",
                                    ref_used=fld.ref,
                                    source="manual",
                                )
                            )

                # Handle file inputs (resume upload)
                for fld in inventory.file_inputs:
                    result = fill_field(
                        fld,
                        config.resume_path,
                        browser=browser,
                        snapshot=snap,
                        retry_max=config.retry_max,
                        retry_backoff=config.retry_backoff,
                    )
                    result.source = "standard"
                    page_results.append(result)

                return page_results

            cycle_results = handle_multipage(
                _fill_page, browser=browser
            )
            results.extend(cycle_results)

    except Exception as exc:
        logger.error(
            "Unexpected error processing job %s (%s): %s",
            job.title,
            job.url,
            exc,
        )
        results.append(
            FillResult(
                field_name="__error__",
                status="failed",
                value_intended=job.url,
                error=f"unexpected error: {exc}",
            )
        )

    return generate_report(job.url, job.title, config_path, results)


# ── Main orchestration ─────────────────────────────────────────────────────

def run(
    argv: list[str] | None = None,
    *,
    browser: BrowserAdapter | None = None,
) -> None:
    """Main orchestration: load config → load queue → process each job.

    Parameters
    ----------
    argv : list[str] | None
        CLI arguments.  Defaults to ``sys.argv[1:]``.
    browser : BrowserAdapter | None
        Browser adapter for Playwright MCP operations.  In production this
        is provided by the Kiro agent; in tests a fake is injected.
        If ``None``, exits with an error (browser is required).
    """
    args = parse_args(argv)

    # --- Resolve Active_Config_Path to absolute path ---
    config_path = Path(args.config).resolve()
    active_config_path = str(config_path)

    # --- Log the Active_Config_Path ---
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logger.info("Active config path: %s", active_config_path)

    # --- Validate config file exists (Req 15.6) ---
    if not config_path.exists():
        sys.exit(
            f"Config error: file not found — {active_config_path}"
        )

    # --- Load config (passes Active_Config_Path to Config_Loader) ---
    config = load_config(config_path)

    # --- Reconfigure logging from config ---
    log_level = getattr(logging, config.log_level.upper(), logging.INFO)
    logging.getLogger().setLevel(log_level)
    logger.info("Config loaded successfully from %s", active_config_path)

    # --- Validate browser adapter ---
    if browser is None:
        sys.exit(
            "Browser adapter is required. In production, this is provided "
            "by the Kiro agent. In tests, inject a fake browser."
        )

    # --- Load job queue ---
    job_queue = load_job_queue(easy_only=args.easy_only)
    logger.info(
        "Job queue loaded: %d jobs%s",
        len(job_queue),
        " (easy-only filter applied)" if args.easy_only else "",
    )

    # --- Process each job sequentially ---
    reports: list[FillReport] = []
    succeeded_count = 0
    failed_count = 0
    skipped_count = 0

    for i, job in enumerate(job_queue, 1):
        logger.info(
            "--- Job %d/%d: %s ---", i, len(job_queue), job.title
        )

        report = _process_job(
            job,
            config,
            active_config_path,
            browser=browser,
            dry_run=args.dry_run,
        )
        reports.append(report)

        # --- Export individual report ---
        report_dir = Path("data/fill_reports")
        export_report_json(report, report_dir / f"{job.id}_report.json")

        # --- Print individual report ---
        print_report(report)

        # --- Tally outcomes ---
        if report.failed:
            failed_count += 1
        elif report.skipped and not report.succeeded:
            skipped_count += 1
        else:
            succeeded_count += 1

    # --- Generate and print batch summary ---
    summary = BatchSummary(
        total_jobs=len(job_queue),
        succeeded_jobs=succeeded_count,
        failed_jobs=failed_count,
        skipped_jobs=skipped_count,
        reports=reports,
    )
    print_batch_summary(summary)
    logger.info("Batch processing complete.")


# ── Discovery-mode orchestration ───────────────────────────────────────────

def print_discovery_summary(queue: list[LiveJobEntry]) -> None:
    """Print a summary table of the discovery run.

    Each row shows the job's title, company, apply type / classification,
    and current processing status.

    Parameters
    ----------
    queue : list[LiveJobEntry]
        The processed job queue.
    """
    print(f"\n{'=' * 80}")
    print("  Discovery Summary")
    print(f"{'=' * 80}")
    print(
        f"  {'Title':<30} {'Company':<20} {'Classification':<25} {'Status'}"
    )
    print(f"  {'-' * 30} {'-' * 20} {'-' * 25} {'-' * 15}")

    for job in queue:
        classification = job.apply_type
        title = job.title[:28] + ".." if len(job.title) > 30 else job.title
        company = job.company[:18] + ".." if len(job.company) > 20 else job.company
        print(
            f"  {title:<30} {company:<20} {classification:<25} {job.status}"
        )

    # Status counts
    status_counts: dict[str, int] = {}
    for job in queue:
        status_counts[job.status] = status_counts.get(job.status, 0) + 1

    print(f"\n  {'-' * 75}")
    print(f"  Total: {len(queue)} jobs")
    for status, count in sorted(status_counts.items()):
        print(f"    {status}: {count}")
    print(f"{'=' * 80}\n")


def _process_direct_apply_job(
    job: LiveJobEntry,
    config: ApplicantConfig,
    config_path: str,
    *,
    browser: BrowserAdapter,
    dry_run: bool = False,
) -> str:
    """Run the existing autofill pipeline on a direct-apply external page.

    Navigates to the external URL, scans the form, matches fields, and
    fills them using the standard autofill pipeline.

    Parameters
    ----------
    job : LiveJobEntry
        The job entry with ``external_url`` already resolved.
    config : ApplicantConfig
        The applicant configuration.
    config_path : str
        Path to the config file (for persisting learned answers).
    browser : BrowserAdapter
        Browser adapter.
    dry_run : bool
        If True, scan and match without filling.

    Returns
    -------
    str
        ``"direct_apply_completed"`` on success,
        ``"direct_apply_failed"`` on failure.
    """
    config_path_obj = Path(config_path)
    results: list[FillResult] = []

    try:
        # Navigate to the external application page
        logger.info("Running autofill pipeline on %s", job.external_url)
        browser.navigate(job.external_url)
        snapshot = browser.snapshot()

        if dry_run:
            # Dry-run: scan and match without filling
            def _dry_run_page(snap: dict) -> list[FillResult]:
                page_results: list[FillResult] = []
                inventory = scan_form(snap)
                all_fields = (
                    inventory.standard_fields
                    + inventory.custom_questions
                    + inventory.eeoc_fields
                )
                for fld in all_fields:
                    value, source = match_field(fld, config)
                    if value is not None:
                        page_results.append(
                            FillResult(
                                field_name=fld.name,
                                status="skipped",
                                value_intended=value,
                                ref_used=fld.ref,
                                source=source,
                                error="dry-run: fill skipped",
                            )
                        )
                    else:
                        page_results.append(
                            FillResult(
                                field_name=fld.name,
                                status="unmatched",
                                value_intended="",
                                ref_used=fld.ref,
                                source="unmatched",
                            )
                        )
                return page_results

            results = handle_multipage(_dry_run_page, browser=browser)
        else:
            # Full fill cycle
            def _fill_page(snap: dict) -> list[FillResult]:
                page_results: list[FillResult] = []
                inventory = scan_form(snap)
                all_fields = (
                    inventory.standard_fields
                    + inventory.custom_questions
                    + inventory.eeoc_fields
                )
                for fld in all_fields:
                    value, source = match_field(fld, config)
                    if value is not None:
                        result = fill_field(
                            fld,
                            value,
                            browser=browser,
                            snapshot=snap,
                            retry_max=config.retry_max,
                            retry_backoff=config.retry_backoff,
                        )
                        result.source = source
                        page_results.append(result)
                    else:
                        # Unmatched — prompt the user
                        answer = prompt_for_field(fld, job.title)
                        if answer is not None:
                            result = fill_field(
                                fld,
                                answer,
                                browser=browser,
                                snapshot=snap,
                                retry_max=config.retry_max,
                                retry_backoff=config.retry_backoff,
                            )
                            result.source = "learned"
                            page_results.append(result)
                            # Learn the answer for future use
                            pattern = build_regex_pattern(fld.name)
                            update_config_custom_answer(
                                config_path_obj, pattern, answer
                            )
                            logger.info(
                                "Learned answer for %r → %r",
                                fld.name,
                                answer,
                            )
                        else:
                            page_results.append(
                                FillResult(
                                    field_name=fld.name,
                                    status="skipped",
                                    value_intended="",
                                    ref_used=fld.ref,
                                    source="manual",
                                )
                            )

                # Handle file inputs (resume upload)
                for fld in inventory.file_inputs:
                    result = fill_field(
                        fld,
                        config.resume_path,
                        browser=browser,
                        snapshot=snap,
                        retry_max=config.retry_max,
                        retry_backoff=config.retry_backoff,
                    )
                    result.source = "standard"
                    page_results.append(result)

                return page_results

            results = handle_multipage(_fill_page, browser=browser)

        # Check for failures
        has_failure = any(r.status == "failed" for r in results)
        return "direct_apply_failed" if has_failure else "direct_apply_completed"

    except Exception as exc:
        logger.error(
            "Autofill pipeline error for %s: %s", job.external_url, exc
        )
        return "direct_apply_failed"


def run_discovery(
    argv: list[str] | None = None,
    *,
    browser: BrowserAdapter | None = None,
) -> None:
    """Discovery-mode orchestration: scrape → resolve → classify → fill/record.

    Orchestrates the full LinkedIn job discovery pipeline:

    1. Parse CLI arguments and validate ``--search-url`` is provided.
    2. Load applicant config from ``--config`` path.
    3. Scrape LinkedIn search results to discover job cards.
    4. Build a live job queue with optional filtering.
    5. For each external job: resolve the external URL, classify the
       landing page, and either run the autofill pipeline (direct apply)
       or record the classification status.
    6. Handle learned actions: persist new custom answers and navigation
       actions.
    7. Export a queue summary JSON at the end of the run.
    8. Print a discovery summary table.

    Parameters
    ----------
    argv : list[str] | None
        CLI arguments.  Defaults to ``sys.argv[1:]``.
    browser : BrowserAdapter | None
        Browser adapter for Playwright MCP operations.  If ``None``,
        exits with an error.
    """
    args = parse_args(argv)

    # --- Validate --search-url is provided ---
    if not args.search_url:
        sys.exit(
            "Discovery mode requires --search-url. "
            "Usage: --search-url <LinkedIn job search URL>"
        )

    # --- Resolve Active_Config_Path to absolute path ---
    config_path = Path(args.config).resolve()
    active_config_path = str(config_path)

    # --- Configure logging ---
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logger.info("Discovery mode — config: %s", active_config_path)

    # --- Validate config file exists ---
    if not config_path.exists():
        sys.exit(f"Config error: file not found — {active_config_path}")

    # --- Load config ---
    config = load_config(config_path)

    # --- Reconfigure logging from config ---
    log_level = getattr(logging, config.log_level.upper(), logging.INFO)
    logging.getLogger().setLevel(log_level)
    logger.info("Config loaded successfully from %s", active_config_path)

    # --- Validate browser adapter ---
    if browser is None:
        sys.exit(
            "Browser adapter is required. In production, this is provided "
            "by the Kiro agent. In tests, inject a fake browser."
        )

    # --- Initialize DB bridge (optional) ---
    bridge = DBBridge()  # No db_url = no-op mode by default

    # --- Step 1: Scrape LinkedIn search results ---
    logger.info("Scraping LinkedIn search: %s (max_pages=%d)", args.search_url, args.max_pages)
    cards: list[ScrapedJobCard] = scrape_linkedin_search(
        args.search_url,
        browser=browser,
        max_pages=args.max_pages,
    )
    logger.info("Discovered %d job cards", len(cards))

    # --- Step 2: Build live queue with filters ---
    queue: list[LiveJobEntry] = build_live_queue(
        cards,
        easy_only=args.easy_only,
        external_only=args.external_only,
    )
    logger.info(
        "Live queue: %d jobs%s%s",
        len(queue),
        " (easy-only)" if args.easy_only else "",
        " (external-only)" if args.external_only else "",
    )

    # --- Resolve learned actions path ---
    learned_actions_path = config_path.parent / "learned_actions.json"

    # --- Step 3: Process each job ---
    for i, job in enumerate(queue, 1):
        logger.info(
            "--- Job %d/%d: %s (%s) ---",
            i, len(queue), job.title, job.apply_type,
        )

        if job.apply_type == "easy_apply":
            # Easy Apply jobs are handled by the existing pipeline (run),
            # not by discovery mode. Skip them here.
            logger.info("Skipping Easy Apply job: %s", job.title)
            continue

        # --- External job: resolve URL ---
        try:
            external_url = resolve_external_url(
                job.linkedin_url,
                browser=browser,
            )
        except Exception as exc:
            logger.error(
                "Error resolving external URL for %s: %s", job.title, exc
            )
            job.status = "timeout"
            continue

        if not external_url:
            logger.warning("No Apply button found for %s", job.title)
            job.status = "no_apply_button"
            continue

        job.external_url = external_url
        logger.info("Resolved external URL: %s", external_url)

        # --- Upsert job to DB ---
        job_id = bridge.upsert_job(
            company=job.company,
            role=job.title,
            job_url=job.external_url or job.linkedin_url,
            source="linkedin",
            pipeline_stage="saved",
        )

        # --- Classify the external page ---
        try:
            classification_result = classify_external_page(
                external_url,
                browser=browser,
                learned_actions_path=learned_actions_path,
            )
        except Exception as exc:
            logger.error(
                "Error classifying %s: %s", external_url, exc
            )
            job.status = "unknown"
            continue

        classification = classification_result.classification
        logger.info(
            "Classification: %s (confidence=%s, signals=%s)",
            classification.value,
            classification_result.confidence,
            classification_result.signals,
        )

        # --- Handle based on classification ---
        if classification == PageClassification.DIRECT_APPLY:
            if args.dry_run:
                # Dry-run: classify but don't fill
                logger.info("[DRY-RUN] Would fill direct-apply form at %s", external_url)
                job.status = "direct_apply_completed"
            else:
                # Run the autofill pipeline
                status = _process_direct_apply_job(
                    job,
                    config,
                    active_config_path,
                    browser=browser,
                    dry_run=False,
                )
                job.status = status

        elif classification == PageClassification.SIGN_IN_REQUIRED:
            # Attempt sign-in if credentials are available
            gate_email = getattr(config, "gate_email", None)
            gate_password = getattr(config, "gate_password", None)

            if gate_email and gate_password:
                logger.info("Attempting sign-in for %s", external_url)
                snapshot = browser.snapshot()
                new_snapshot = attempt_sign_in(
                    snapshot,
                    browser=browser,
                    gate_email=gate_email,
                    gate_password=gate_password,
                )
                if new_snapshot is not None:
                    # Re-classify after sign-in
                    from autofill_pw.site_classifier import classify_page

                    re_result = classify_page(new_snapshot)
                    if re_result.classification == PageClassification.DIRECT_APPLY:
                        if not args.dry_run:
                            status = _process_direct_apply_job(
                                job,
                                config,
                                active_config_path,
                                browser=browser,
                                dry_run=False,
                            )
                            job.status = status
                        else:
                            job.status = "direct_apply_completed"
                    else:
                        job.status = "sign_in_required"
                else:
                    job.status = "sign_in_required"
            else:
                logger.info(
                    "No gate credentials available — recording as sign_in_required"
                )
                job.status = "sign_in_required"

        elif classification == PageClassification.ACCOUNT_CREATION_REQUIRED:
            job.status = "account_creation_required"

        else:
            # Unknown classification
            job.status = "unknown"

        logger.info("Job %s status: %s", job.title, job.status)

        # --- Record attempt to DB ---
        if job_id is not None:
            stage = map_status_to_stage(job.status)
            bridge.record_attempt(
                job_id=job_id,
                applicant_id="default",
                apply_type=job.apply_type,
                status=job.status,
            )
            # Update pipeline stage based on final status
            bridge.upsert_job(
                company=job.company,
                role=job.title,
                job_url=job.external_url or job.linkedin_url,
                source="linkedin",
                pipeline_stage=stage,
            )

    # --- Step 4: Export queue summary JSON ---
    summary_path = Path("data") / "discovery_summary.json"
    export_queue_summary(queue, args.search_url, summary_path)
    logger.info("Queue summary exported to %s", summary_path)

    # --- Step 5: Print discovery summary table ---
    print_discovery_summary(queue)
    logger.info("Discovery run complete.")

    # --- Close DB bridge ---
    bridge.close()
