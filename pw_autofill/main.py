"""Main orchestrator: scrape career sites → find matching jobs → autofill applications.

Usage:
    python -m pw_autofill.main                    # scrape + autofill
    python -m pw_autofill.main --scrape-only      # just scrape, print matches
    python -m pw_autofill.main --url <job_url>    # autofill a single job URL

Context: LOCAL
Requires: playwright (python -m pip install playwright && playwright install chromium)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from playwright.async_api import async_playwright

from pw_autofill.config import ApplicantConfig, load_config
from pw_autofill.filler import fill_application
from pw_autofill.registry import get_applicant
from pw_autofill.report import FillReport, print_report, export_json
from pw_autofill.scraper import SITES, JobMatch, scrape_all_sites

logger = logging.getLogger(__name__)

# Non-US location indicators found in job titles — used by --us-only filter.
# Matches country names, regions, and common non-US city names.
_NON_US_LOCATIONS = re.compile(
    r"\b(?:"
    r"Spain|Germany|France|UK|United Kingdom|Ireland|Netherlands|Sweden|"
    r"Denmark|Norway|Finland|Poland|Czech|Austria|Switzerland|Belgium|"
    r"Italy|Portugal|Greece|Romania|Hungary|Croatia|Bulgaria|"
    r"Canada|Mexico|Brazil|Argentina|Colombia|Chile|"
    r"India|Japan|Korea|China|Singapore|Australia|New Zealand|Israel|"
    r"Dubai|UAE|Saudi|"
    r"London|Berlin|Paris|Amsterdam|Dublin|Stockholm|Copenhagen|Oslo|"
    r"Helsinki|Warsaw|Prague|Vienna|Zurich|Brussels|Milan|Lisbon|"
    r"Toronto|Vancouver|Montreal|Mumbai|Bangalore|Hyderabad|Tokyo|"
    r"Sydney|Melbourne|Tel Aviv|"
    r"EMEA|APAC|LATAM|DACH|Europe"
    r")\b",
    re.I,
)

# Positive US indicators — if title has these, it's US even if ambiguous
_US_LOCATIONS = re.compile(
    r"\b(?:US|USA|United States|Remote\s*[-/]?\s*US|"
    r"New York|San Francisco|Seattle|Austin|Denver|Chicago|Boston|"
    r"Atlanta|Dallas|Houston|Phoenix|Portland|Salt Lake|Raleigh|"
    r"California|Texas|Virginia|Colorado|Washington|Oregon|"
    r"NYC|SF|LA|"
    r"Remote$|Remote\))"  # bare "Remote" at end or in parens = assume US
    r"\b",
    re.I,
)


def _is_us_role(job: JobMatch) -> bool:
    """Return True if the job title/URL suggests a US or global-remote role."""
    text = f"{job.title} {job.url}"
    # If text explicitly mentions a non-US location, reject
    if _NON_US_LOCATIONS.search(text):
        # Unless it ALSO mentions US explicitly (e.g. "US & Spain")
        return bool(_US_LOCATIONS.search(text))
    # No non-US indicator found — accept (US, Remote, or unspecified)
    return True

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Scrape & autofill job applications")
    parser.add_argument("--resume", default="resume.md", help="Path to resume.md")
    parser.add_argument("--resume-pdf", default="DGOLDEN-SSWE-.pdf", help="Path to resume PDF for upload")
    parser.add_argument("--overrides", default="applicant_config.json", help="Path to JSON config overrides")
    parser.add_argument(
        "--applicant", default=None,
        help="Applicant name from registry (e.g. derrick, andre). "
             "Overrides --overrides and --resume-pdf.",
    )
    parser.add_argument("--scrape-only", action="store_true", help="Only scrape, don't autofill")
    parser.add_argument("--url", default=None, help="Single job URL to autofill")
    parser.add_argument("--site", default=None, help="Site name for single URL mode")
    parser.add_argument("--headless", action="store_true", help="Run browser headless")
    parser.add_argument("--report-dir", default="reports", help="Directory for JSON reports")
    parser.add_argument("--max-apply", type=int, default=5, help="Max applications per run")
    parser.add_argument("--us-only", action="store_true", help="Only apply to US/Remote roles")
    # LinkedIn pipeline flags
    parser.add_argument("--linkedin", action="store_true", default=False, help="Run LinkedIn recon & apply pipeline")
    parser.add_argument("--linkedin-recon-only", action="store_true", default=False, help="LinkedIn recon only, no filling")
    parser.add_argument("--linkedin-max-pages", type=int, default=3, help="Max LinkedIn result pages to scrape")
    parser.add_argument("--linkedin-max-scan", type=int, default=20, help="Max LinkedIn jobs to scan for fields")
    parser.add_argument("--linkedin-max-apply", type=int, default=5, help="Max LinkedIn jobs to auto-fill")
    # Submission flags
    parser.add_argument("--submit", action="store_true", default=False, help="Click Submit after filling (default: fill only)")
    parser.add_argument("--confirm", action="store_true", default=False, help="Enable per-job confirmation prompts in live mode")
    parser.add_argument("--no-confirm", action="store_true", default=False, help="Explicitly disable confirmation prompts")
    parser.add_argument("--max-submit", type=int, default=5, help="Max successful submissions per run")
    parser.add_argument("--ledger-path", default="reports/submission_ledger.json", help="Submission ledger file path")
    parser.add_argument("--submit-delay", type=float, default=5.0, help="Cooldown seconds between submissions")
    return parser.parse_args()


def resolve_applicant(args: argparse.Namespace) -> tuple[Path, Path, Path, frozenset[str]]:
    """Resolve applicant profile from CLI args.

    Returns (overrides_path, resume_pdf_path, profile_dir, exclude_companies).
    """
    if args.applicant:
        try:
            profile = get_applicant(args.applicant)
        except KeyError as exc:
            sys.exit(str(exc))
        overrides = Path(profile.config_path)
        resume_pdf = Path(profile.resume_pdf_path)
        profile_dir = Path(profile.profile_dir)
        exclude = profile.exclude_companies
        if not overrides.exists() or overrides.stat().st_size == 0:
            sys.exit(f"Error: Config file '{overrides}' is missing or empty.")
        return overrides, resume_pdf, profile_dir, exclude
    else:
        overrides = Path(args.overrides) if args.overrides else Path("applicant_config.json")
        resume_pdf = Path(args.resume_pdf)
        profile_dir = Path(".playwright-profile")
        return overrides, resume_pdf, profile_dir, frozenset()


async def run_scrape_only(
    config: ApplicantConfig,
    headless: bool,
    exclude_companies: frozenset[str] = frozenset(),
) -> dict[str, list[JobMatch]]:
    """Scrape all sites and print matching jobs."""
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=headless)
        context = await browser.new_context(user_agent=USER_AGENT)
        results = await scrape_all_sites(context, exclude_companies=exclude_companies)
        await browser.close()

    # Print summary
    total = sum(len(jobs) for jobs in results.values())
    print(f"\n{'=' * 70}")
    print(f"SCRAPE RESULTS: {total} matching jobs across {len(results)} sites")
    print(f"{'=' * 70}")

    for site_name, jobs in results.items():
        print(f"\n--- {site_name} ({len(jobs)} matches) ---")
        if not jobs:
            print("  (no matching roles)")
        for job in jobs:
            print(f"  [{job.keyword}] {job.title}")
            print(f"    → {job.url}")

    return results


async def run_single_url(
    config: ApplicantConfig,
    url: str,
    site_name: str,
    headless: bool,
    report_dir: Path,
    submit: bool = False,
) -> FillReport:
    """Autofill a single job application URL."""
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=headless)
        context = await browser.new_context(user_agent=USER_AGENT)
        page = await context.new_page()

        print(f"\n[>] Navigating to: {url}")
        await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(3000)

        report = await fill_application(page, config, url, site_name, submit=submit)
        print_report(report)

        # Save report
        report_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        report_path = report_dir / f"fill_{site_name}_{ts}.json"
        export_json(report, report_path)
        print(f"Report saved: {report_path}")

        # Keep browser open for manual review (skip in non-interactive)
        import sys
        if sys.stdin.isatty():
            print("\n[!] Browser left open for manual review. Press Enter to close...")
            await asyncio.get_event_loop().run_in_executor(None, input)

        await browser.close()

    return report


async def run_scrape_and_apply(
    config: ApplicantConfig,
    headless: bool,
    report_dir: Path,
    max_apply: int,
    us_only: bool = False,
    submit: bool = False,
    exclude_companies: frozenset[str] = frozenset(),
) -> list[FillReport]:
    """Scrape all sites, then iterate through matches and autofill."""
    reports: list[FillReport] = []

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=headless)
        context = await browser.new_context(user_agent=USER_AGENT)

        # Phase 1: Scrape
        print("\n" + "=" * 70)
        print("PHASE 1: SCRAPING CAREER SITES")
        print("=" * 70)
        all_matches = await scrape_all_sites(context, exclude_companies=exclude_companies)

        # Flatten all matches
        flat_jobs: list[JobMatch] = []
        for jobs in all_matches.values():
            flat_jobs.extend(jobs)

        total = len(flat_jobs)
        print(f"\nFound {total} matching jobs.", end="")

        if us_only:
            flat_jobs = [j for j in flat_jobs if _is_us_role(j)]
            skipped = total - len(flat_jobs)
            total = len(flat_jobs)
            print(f" Filtered to {total} US/Remote roles ({skipped} non-US skipped).", end="")

        print(f" Will attempt up to {max_apply} applications.")

        if not flat_jobs:
            print("No matching jobs found. Exiting.")
            await browser.close()
            return reports

        # Phase 2: Apply
        print("\n" + "=" * 70)
        print("PHASE 2: AUTOFILLING APPLICATIONS")
        print("=" * 70)

        applied = 0
        for job in flat_jobs:
            if applied >= max_apply:
                print(f"\nReached max applications ({max_apply}). Stopping.")
                break

            print(f"\n[{applied + 1}/{min(total, max_apply)}] {job.site}: {job.title}")
            print(f"  URL: {job.url}")

            page = await context.new_page()
            try:
                await page.goto(job.url, wait_until="domcontentloaded", timeout=30000)
                await page.wait_for_timeout(3000)

                # Check if this is actually an application page (has form fields)
                has_form = await page.evaluate("""() => {
                    const inputs = document.querySelectorAll('input, textarea, select');
                    return inputs.length > 2;
                }""")

                if not has_form:
                    print(f"  [skip] No application form detected on page")
                    await page.close()
                    continue

                report = await fill_application(page, config, job.url, job.site, submit=submit)
                print_report(report)
                reports.append(report)

                # Save individual report
                report_dir.mkdir(parents=True, exist_ok=True)
                ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
                safe_site = job.site.replace(" ", "_").replace("/", "_")
                report_path = report_dir / f"fill_{safe_site}_{ts}.json"
                export_json(report, report_path)

                applied += 1

                # Pause between applications
                print("  [pause] Waiting 3s before next application...")
                await asyncio.sleep(3)

            except Exception as exc:
                print(f"  [error] {exc}")
            finally:
                await page.close()

        await browser.close()

    # Summary
    print(f"\n{'=' * 70}")
    print(f"SUMMARY: Applied to {len(reports)} jobs")
    for r in reports:
        s = len(r.succeeded)
        f = len(r.failed)
        m = len(r.manual_attention)
        print(f"  {r.site_name}: {s} filled, {f} failed, {m} manual — {r.job_url}")
    print(f"{'=' * 70}")

    return reports

async def run_linkedin(
    config: ApplicantConfig,
    args: argparse.Namespace,
    profile_dir: Path,
    exclude_companies: frozenset[str] = frozenset(),
) -> None:
    """Run the LinkedIn recon & apply pipeline.

    Uses a persistent browser context so LinkedIn session cookies survive
    between runs.  On first launch you'll need to log in manually — after
    that the session is reused automatically.
    """
    from pw_autofill.linkedin import run_linkedin_pipeline

    # Persistent profile dir — keeps cookies/session across runs
    user_data_dir = profile_dir.resolve()
    user_data_dir.mkdir(parents=True, exist_ok=True)

    async with async_playwright() as pw:
        context = await pw.chromium.launch_persistent_context(
            str(user_data_dir),
            headless=args.headless,
            channel="chrome",
            user_agent=USER_AGENT,
            args=["--disable-blink-features=AutomationControlled"],
        )
        page = context.pages[0] if context.pages else await context.new_page()

        print("\n[>] Navigating to LinkedIn recommended jobs...")
        await page.goto(
            "https://www.linkedin.com/jobs/collections/recommended/",
            wait_until="domcontentloaded",
            timeout=30000,
        )
        await page.wait_for_timeout(5000)

        # Wait for network to settle — LinkedIn loads job cards via XHR
        try:
            await page.wait_for_load_state("networkidle", timeout=15000)
        except Exception:
            pass  # Proceed even if network doesn't fully settle

        # If not logged in, pause so user can log in manually
        if "login" in page.url or "signin" in page.url or "checkpoint" in page.url:
            applicant_name = config.first_name or "the selected applicant"
            print("\n⚠️  Not logged into LinkedIn.")
            print(f"Please log in as {applicant_name} in the browser window.")
            print("Press Enter here once you're on the jobs page...")
            await asyncio.get_event_loop().run_in_executor(None, input)
            # Re-navigate after login
            await page.goto(
                "https://www.linkedin.com/jobs/collections/recommended/",
                wait_until="domcontentloaded",
                timeout=30000,
            )
            await page.wait_for_timeout(3000)

        await run_linkedin_pipeline(
            page,
            context,
            config,
            max_pages=args.linkedin_max_pages,
            max_scan=args.linkedin_max_scan,
            max_apply=args.linkedin_max_apply,
            us_only=args.us_only,
            recon_only=args.linkedin_recon_only,
            report_dir=Path(args.report_dir),
            live_mode=args.live,
            confirm=args.confirm,
            max_submit=args.max_submit,
            ledger_path=Path(args.ledger_path),
            submit_delay=args.submit_delay,
            exclude_companies=exclude_companies,
        )

        # Keep browser open for manual review if interactive terminal
        if sys.stdin.isatty():
            print("\n[!] Browser left open for manual review. Press Enter to close...")
            await asyncio.get_event_loop().run_in_executor(None, input)

        await context.close()




def main() -> None:
    args = parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    # Resolve applicant profile from CLI args
    overrides_path, resume_pdf_path, profile_dir, exclude_companies = resolve_applicant(args)

    if args.applicant:
        print(f"Selected applicant: {args.applicant}")

    # Load config from resume using resolved overrides path
    resume_path = Path(args.resume)
    config = load_config(resume_path, overrides_path)

    # Set resume PDF path from resolved value
    config.resume_path = str(resume_pdf_path.resolve())

    print(f"Applicant: {config.first_name} {config.last_name}")
    print(f"Email: {config.email}")
    print(f"Phone: {config.phone}")
    print(f"Resume: {config.resume_path}")

    report_dir = Path(args.report_dir)

    if args.scrape_only:
        asyncio.run(run_scrape_only(config, args.headless, exclude_companies=exclude_companies))
    elif args.url:
        site = args.site or "Manual"
        asyncio.run(run_single_url(config, args.url, site, args.headless, report_dir, submit=args.submit))
    elif args.linkedin:
        asyncio.run(run_linkedin(config, args, profile_dir=profile_dir, exclude_companies=exclude_companies))
    else:
        asyncio.run(run_scrape_and_apply(config, args.headless, report_dir, args.max_apply, args.us_only, submit=args.submit, exclude_companies=exclude_companies))


if __name__ == "__main__":
    main()
