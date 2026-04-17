"""Scrape multiple career sites for remote dev roles using Playwright.

Navigates to each career page, extracts job listings with targeted
scrapers (handling lazy-loading, pagination, iframes), filters by
keywords, and returns a dictionary of {site_name: [matching_jobs]}.

Context: LOCAL
Requires: playwright (python -m pip install playwright && playwright install chromium)
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from playwright.async_api import Page, async_playwright

# ---------------------------------------------------------------------------
# Resume data extracted from resume.md
# ---------------------------------------------------------------------------
APPLICANT = {
    "first_name": "Derrick",
    "last_name": "Golden",
    "full_name": "Derrick Golden",
    "email": "[email]",
    "phone": "[phone_number]",
    "location": "Kyle, TX",
    "linkedin": "",
}


def load_resume_data(path: str = "resume.md") -> dict[str, str]:
    """Parse resume.md for key applicant fields. Returns APPLICANT dict."""
    # For now we use the hardcoded dict above.
    # Extend this to parse resume.md dynamically if needed.
    return APPLICANT.copy()


# ---------------------------------------------------------------------------
# Keywords to match (case-insensitive)
# ---------------------------------------------------------------------------
KEYWORDS: list[str] = [
    "Software Developer",
    "Senior Software Developer",
    "Software Engineer",
    "Senior Software Engineer",
    "Solutions Architect",
    "Senior Solutions Architect",
    "React Developer",
    "Senior React Developer",
    "Python Developer",
    "Senior Python Developer",
    "Full Stack Developer",
    "Senior Full Stack Developer",
    "Full Stack Software Engineer",
    "Senior Full Stack Software Engineer",
]

_KW_PATTERNS: list[re.Pattern[str]] = [
    re.compile(re.escape(kw), re.IGNORECASE) for kw in KEYWORDS
]


def _matches_keyword(title: str) -> str | None:
    """Return the first matching keyword or None."""
    for pattern, kw in zip(_KW_PATTERNS, KEYWORDS):
        if pattern.search(title):
            return kw
    return None


# ---------------------------------------------------------------------------
# Targeted scrapers — each returns list of (title, url) tuples
# ---------------------------------------------------------------------------

async def _scrape_grafana(page: Page) -> list[tuple[str, str]]:
    """Grafana Labs — Greenhouse board, all jobs on one page."""
    await page.wait_for_selector("a[href*='greenhouse.io']", timeout=15000)
    return [
        (l["text"], l["href"])
        for l in await page.eval_on_selector_all(
            "a[href*='greenhouse.io']",
            "els => els.map(el => ({text: el.textContent.trim(), href: el.href}))",
        )
    ]


async def _scrape_datadog(page: Page) -> list[tuple[str, str]]:
    """Datadog — paginated job cards with /detail/ links."""
    all_jobs: list[tuple[str, str]] = []
    while True:
        await page.wait_for_selector("a[href*='/detail/']", timeout=15000)
        jobs = await page.eval_on_selector_all(
            "a[href*='/detail/']",
            "els => els.map(el => ({text: el.textContent.trim(), href: el.href}))",
        )
        all_jobs.extend((j["text"], j["href"]) for j in jobs)
        # Check for next page button
        next_btn = page.locator("button[aria-label='Next'], a:has-text('Next')")
        if await next_btn.count() > 0 and await next_btn.first.is_enabled():
            await next_btn.first.click()
            await page.wait_for_timeout(2000)
        else:
            break
    return all_jobs


async def _scrape_elastic(page: Page) -> list[tuple[str, str]]:
    """Elastic — custom job board, needs scroll to load all."""
    await page.wait_for_timeout(5000)
    # Scroll to load lazy content
    for _ in range(5):
        await page.evaluate("window.scrollBy(0, window.innerHeight)")
        await page.wait_for_timeout(1000)
    return [
        (l["text"], l["href"])
        for l in await page.eval_on_selector_all(
            "a[href*='/jobs/']",
            "els => els.map(el => ({text: el.textContent.trim(), href: el.href})).filter(l => l.text.length > 5)",
        )
    ]


async def _scrape_snowflake(page: Page) -> list[tuple[str, str]]:
    """Snowflake — heavy JS, paginated. Scroll + wait for cards."""
    await page.wait_for_timeout(8000)
    all_jobs: list[tuple[str, str]] = []
    for _ in range(10):
        await page.evaluate("window.scrollBy(0, window.innerHeight)")
        await page.wait_for_timeout(1500)
    jobs = await page.eval_on_selector_all(
        "a[href*='/en/job']",
        "els => els.map(el => ({text: el.textContent.trim(), href: el.href})).filter(l => l.text.length > 5)",
    )
    all_jobs.extend((j["text"], j["href"]) for j in jobs)
    return all_jobs


async def _scrape_dynatrace(page: Page) -> list[tuple[str, str]]:
    """Dynatrace — Vue-rendered, paginated job cards."""
    all_jobs: list[tuple[str, str]] = []
    while True:
        await page.wait_for_selector("a[href*='/careers/jobs/']", timeout=10000)
        jobs = await page.eval_on_selector_all(
            "a[href*='/careers/jobs/'][href*='/1']",
            "els => els.map(el => ({text: el.textContent.trim(), href: el.href})).filter(l => l.text.length > 10)",
        )
        all_jobs.extend((j["text"], j["href"]) for j in jobs)
        next_link = page.locator("a:has-text('Next')")
        if await next_link.count() > 0:
            await next_link.first.click()
            await page.wait_for_timeout(2000)
        else:
            break
    return all_jobs


async def _scrape_coralogix(page: Page) -> list[tuple[str, str]]:
    """Coralogix — Comeet-powered, loads in iframe."""
    await page.wait_for_timeout(5000)
    # Comeet jobs may be in an iframe
    frames = page.frames
    target = page
    for f in frames:
        if "comeet" in (f.url or ""):
            target = f
            break
    links = await target.eval_on_selector_all(
        "a[href]",
        "els => els.map(el => ({text: el.textContent.trim(), href: el.href})).filter(l => l.text.length > 5)",
    )
    return [(l["text"], l["href"]) for l in links]


async def _scrape_ashby(page: Page) -> list[tuple[str, str]]:
    """Ashby-hosted boards (Dash0, Langfuse, HoneyHive)."""
    await page.wait_for_timeout(3000)
    # Ashby renders job links with data attributes
    return [
        (l["text"], l["href"])
        for l in await page.eval_on_selector_all(
            "a[href]",
            """els => els.map(el => ({text: el.textContent.trim(), href: el.href}))
               .filter(l => l.text.length > 5 && l.href.includes('/jobs/'))""",
        )
    ]


async def _scrape_generic(page: Page) -> list[tuple[str, str]]:
    """Generic fallback: extract all links with meaningful text."""
    await page.wait_for_timeout(5000)
    for _ in range(3):
        await page.evaluate("window.scrollBy(0, window.innerHeight)")
        await page.wait_for_timeout(800)
    return [
        (l["text"], l["href"])
        for l in await page.eval_on_selector_all(
            "a[href]",
            "els => els.map(el => ({text: el.textContent.trim(), href: el.href})).filter(l => l.text.length > 5)",
        )
    ]


# ---------------------------------------------------------------------------
# Site registry
# ---------------------------------------------------------------------------
SITES: list[dict] = [
    {"name": "Grafana Labs", "url": "https://grafana.com/about/careers/open-positions/", "scraper": _scrape_grafana, "ats": "greenhouse"},
    {"name": "Datadog", "url": "https://careers.datadoghq.com/all-jobs/", "scraper": _scrape_datadog, "ats": "greenhouse"},
    {"name": "Elastic", "url": "https://jobs.elastic.co/", "scraper": _scrape_elastic, "ats": "unknown"},
    {"name": "New Relic", "url": "https://newrelic.com/careers", "scraper": _scrape_generic, "ats": "unknown"},
    {"name": "Honeycomb", "url": "https://www.honeycomb.io/careers/open-roles", "scraper": _scrape_generic, "ats": "unknown"},
    {"name": "Snowflake", "url": "https://careers.snowflake.com/us/en", "scraper": _scrape_snowflake, "ats": "unknown"},
    {"name": "Observe Inc", "url": "https://www.observeinc.com/careers#jobs", "scraper": _scrape_generic, "ats": "unknown"},
    {"name": "Causely", "url": "https://www.causely.ai/careers", "scraper": _scrape_generic, "ats": "unknown"},
    {"name": "Dash0 (Ashby)", "url": "https://jobs.ashbyhq.com/dash0", "scraper": _scrape_ashby, "ats": "ashby"},
    {"name": "Braintrust", "url": "https://www.braintrust.dev/careers", "scraper": _scrape_generic, "ats": "unknown"},
    {"name": "HoneyHive", "url": "https://careers.honeyhive.ai/", "scraper": _scrape_ashby, "ats": "ashby"},
    {"name": "Langfuse (Ashby)", "url": "https://jobs.ashbyhq.com/langfuse", "scraper": _scrape_ashby, "ats": "ashby"},
    {"name": "Coralogix", "url": "https://coralogix.com/careers/#comeet-jobs", "scraper": _scrape_coralogix, "ats": "comeet"},
    {"name": "Dynatrace", "url": "https://www.dynatrace.com/careers/jobs/", "scraper": _scrape_dynatrace, "ats": "custom"},
]


# ---------------------------------------------------------------------------
# Autofill — fill basic fields on a job application page
# ---------------------------------------------------------------------------

async def _try_fill(page: Page, selector: str, value: str) -> bool:
    """Try to fill a single field. Returns True if successful."""
    try:
        locator = page.locator(selector).first
        if await locator.count() > 0 and await locator.is_visible():
            await locator.fill(value)
            return True
    except Exception:
        pass
    return False


async def _try_fill_by_label(page: Page, label: str, value: str) -> bool:
    """Try to fill a field by its associated label text."""
    try:
        locator = page.get_by_label(label, exact=False).first
        if await locator.count() > 0 and await locator.is_visible():
            await locator.fill(value)
            return True
    except Exception:
        pass
    return False


async def autofill_greenhouse(page: Page, data: dict[str, str]) -> dict[str, str]:
    """Fill basic fields on a Greenhouse application form.

    Greenhouse forms use predictable IDs: first_name, last_name, email, phone.
    Some are in iframes (Datadog), some are direct (Grafana).

    Returns dict of {field_name: status}.
    """
    results: dict[str, str] = {}

    # Check for iframe
    iframe_locator = page.frame_locator("#grnhse_iframe")
    try:
        # Test if iframe exists by checking for a known element
        if await page.locator("#grnhse_iframe").count() > 0:
            target = iframe_locator.locator("body")
            # Work inside iframe
            for field_id, value in [
                ("first_name", data["first_name"]),
                ("last_name", data["last_name"]),
                ("email", data["email"]),
                ("phone", data["phone"]),
            ]:
                try:
                    loc = iframe_locator.locator(f"#{field_id}")
                    if await loc.count() > 0:
                        await loc.fill(value)
                        results[field_id] = "filled"
                    else:
                        results[field_id] = "not_found"
                except Exception as exc:
                    results[field_id] = f"error: {exc}"
            return results
    except Exception:
        pass

    # Direct page (no iframe)
    field_strategies: list[tuple[str, list[str]]] = [
        ("first_name", ["#first_name", "input[name='first_name']", "input[autocomplete='given-name']"]),
        ("last_name", ["#last_name", "input[name='last_name']", "input[autocomplete='family-name']"]),
        ("email", ["#email", "input[name='email']", "input[type='email']", "input[autocomplete='email']"]),
        ("phone", ["#phone", "input[name='phone']", "input[type='tel']", "input[autocomplete='tel']"]),
    ]

    for field_name, selectors in field_strategies:
        value = data.get(field_name, "")
        if not value:
            results[field_name] = "no_value"
            continue
        filled = False
        for sel in selectors:
            if await _try_fill(page, sel, value):
                results[field_name] = "filled"
                filled = True
                break
        if not filled:
            # Try label-based fallback
            label_map = {
                "first_name": "First name",
                "last_name": "Last name",
                "email": "Email",
                "phone": "Phone",
            }
            if await _try_fill_by_label(page, label_map.get(field_name, field_name), value):
                results[field_name] = "filled_by_label"
            else:
                results[field_name] = "not_found"

    return results


async def autofill_ashby(page: Page, data: dict[str, str]) -> dict[str, str]:
    """Fill basic fields on an Ashby application form.

    Ashby forms use label-based inputs. Field names vary but labels
    are consistent: Name, Email, Phone, Resume, LinkedIn, etc.
    """
    results: dict[str, str] = {}

    ashby_fields: list[tuple[str, str, list[str]]] = [
        ("name", data["full_name"], ["Name", "Full Name", "Your Name"]),
        ("email", data["email"], ["Email", "Email Address"]),
        ("phone", data["phone"], ["Phone", "Phone Number"]),
        ("linkedin", data.get("linkedin", ""), ["LinkedIn", "LinkedIn URL", "LinkedIn Profile"]),
        ("location", data.get("location", ""), ["Location", "Current Location"]),
    ]

    for field_name, value, labels in ashby_fields:
        if not value:
            results[field_name] = "no_value"
            continue
        filled = False
        for label in labels:
            if await _try_fill_by_label(page, label, value):
                results[field_name] = "filled"
                filled = True
                break
        if not filled:
            results[field_name] = "not_found"

    return results


async def autofill_generic(page: Page, data: dict[str, str]) -> dict[str, str]:
    """Best-effort autofill using common field patterns."""
    results: dict[str, str] = {}

    generic_fields: list[tuple[str, str, list[str], list[str]]] = [
        ("first_name", data["first_name"],
         ["input[name*='first']", "input[id*='first']", "input[autocomplete='given-name']"],
         ["First Name", "First name"]),
        ("last_name", data["last_name"],
         ["input[name*='last']", "input[id*='last']", "input[autocomplete='family-name']"],
         ["Last Name", "Last name"]),
        ("email", data["email"],
         ["input[type='email']", "input[name*='email']", "input[id*='email']"],
         ["Email", "Email Address"]),
        ("phone", data["phone"],
         ["input[type='tel']", "input[name*='phone']", "input[id*='phone']"],
         ["Phone", "Phone Number"]),
        ("name", data["full_name"],
         ["input[name*='name']:not([name*='first']):not([name*='last'])"],
         ["Name", "Full Name", "Your Name"]),
    ]

    for field_name, value, selectors, labels in generic_fields:
        if not value:
            results[field_name] = "no_value"
            continue
        filled = False
        for sel in selectors:
            if await _try_fill(page, sel, value):
                results[field_name] = "filled"
                filled = True
                break
        if not filled:
            for label in labels:
                if await _try_fill_by_label(page, label, value):
                    results[field_name] = "filled_by_label"
                    filled = True
                    break
        if not filled:
            results[field_name] = "not_found"

    return results


# Map ATS type to autofill function
AUTOFILL_MAP = {
    "greenhouse": autofill_greenhouse,
    "ashby": autofill_ashby,
    "comeet": autofill_generic,
    "custom": autofill_generic,
    "unknown": autofill_generic,
}


# ---------------------------------------------------------------------------
# Main scraper + autofill orchestration
# ---------------------------------------------------------------------------

async def scrape_all_sites(*, headless: bool = False) -> dict[str, list[dict[str, str]]]:
    """Scrape all career sites and return keyword-matched jobs.

    Returns:
        dict mapping site_name -> list of {title, url, keyword}
    """
    results: dict[str, list[dict[str, str]]] = {}

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=headless)
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            )
        )

        for site in SITES:
            name = site["name"]
            url = site["url"]
            scraper = site["scraper"]
            print(f"\n[→] Scraping {name}: {url}")

            page = await context.new_page()
            matched_jobs: list[dict[str, str]] = []

            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=30000)
                raw_links = await scraper(page)

                seen: set[str] = set()
                for text, href in raw_links:
                    kw = _matches_keyword(text)
                    if kw and href not in seen:
                        seen.add(href)
                        matched_jobs.append({
                            "title": text.split("\n")[0].strip()[:120],
                            "url": href,
                            "keyword": kw,
                            "site": name,
                            "ats": site["ats"],
                        })

                results[name] = matched_jobs
                print(f"[✓] {name}: {len(matched_jobs)} matching jobs")

            except Exception as exc:
                results[name] = []
                print(f"[✗] {name}: error — {exc}")
            finally:
                await page.close()

        await browser.close()

    return results


async def autofill_jobs(
    jobs: list[dict[str, str]],
    *,
    headless: bool = False,
    max_jobs: int = 5,
    dry_run: bool = True,
) -> list[dict]:
    """Navigate to job application pages and fill basic fields.

    Args:
        jobs: List of job dicts from scrape_all_sites.
        headless: Run browser headless.
        max_jobs: Max number of jobs to attempt filling.
        dry_run: If True, fill fields but don't submit.

    Returns:
        List of {job, fill_results} dicts.
    """
    applicant = load_resume_data()
    fill_reports: list[dict] = []

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=headless)
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            )
        )

        for i, job in enumerate(jobs[:max_jobs]):
            print(f"\n[{i+1}/{min(max_jobs, len(jobs))}] Filling: {job['title']}")
            print(f"  URL: {job['url']}")

            page = await context.new_page()
            try:
                await page.goto(job["url"], wait_until="domcontentloaded", timeout=30000)
                await page.wait_for_timeout(3000)

                # Look for "Apply" button and click it if present
                apply_btn = page.locator(
                    "a:has-text('Apply'), button:has-text('Apply'), "
                    "a:has-text('Apply Now'), button:has-text('Apply Now'), "
                    "a:has-text('Apply for this job'), button:has-text('Apply for this job')"
                )
                if await apply_btn.count() > 0:
                    await apply_btn.first.click()
                    await page.wait_for_timeout(3000)

                # Select autofill strategy based on ATS type
                ats = job.get("ats", "unknown")
                filler = AUTOFILL_MAP.get(ats, autofill_generic)
                fill_results = await filler(page, applicant)

                report = {
                    "job": job,
                    "fill_results": fill_results,
                    "dry_run": dry_run,
                }
                fill_reports.append(report)

                filled_count = sum(1 for v in fill_results.values() if "filled" in v)
                total = len(fill_results)
                print(f"  [✓] Filled {filled_count}/{total} fields: {fill_results}")

                if dry_run:
                    print("  [DRY RUN] Not submitting — pausing 2s for review")
                    await page.wait_for_timeout(2000)

            except Exception as exc:
                print(f"  [✗] Error: {exc}")
                fill_reports.append({"job": job, "fill_results": {}, "error": str(exc)})
            finally:
                await page.close()

        await browser.close()

    return fill_reports


def main() -> None:
    import sys

    mode = sys.argv[1] if len(sys.argv) > 1 else "scrape"

    if mode == "scrape":
        results = asyncio.run(scrape_all_sites())
        _print_results(results)
        # Save results for autofill phase
        all_jobs = [job for jobs in results.values() for job in jobs]
        Path("scraped_jobs.json").write_text(json.dumps(all_jobs, indent=2))
        print(f"\nSaved {len(all_jobs)} jobs to scraped_jobs.json")

    elif mode == "fill":
        jobs_path = Path("scraped_jobs.json")
        if not jobs_path.exists():
            print("Run 'python search_multi_site_jobs.py scrape' first")
            sys.exit(1)
        jobs = json.loads(jobs_path.read_text())
        max_jobs = int(sys.argv[2]) if len(sys.argv) > 2 else 3
        reports = asyncio.run(autofill_jobs(jobs, max_jobs=max_jobs, dry_run=True))
        _print_fill_report(reports)

    elif mode == "both":
        results = asyncio.run(scrape_all_sites())
        _print_results(results)
        all_jobs = [job for jobs in results.values() for job in jobs]
        if all_jobs:
            max_jobs = int(sys.argv[2]) if len(sys.argv) > 2 else 3
            print(f"\n{'='*70}")
            print(f"AUTOFILL PHASE — attempting {min(max_jobs, len(all_jobs))} jobs")
            print(f"{'='*70}")
            reports = asyncio.run(autofill_jobs(all_jobs, max_jobs=max_jobs, dry_run=True))
            _print_fill_report(reports)
    else:
        print("Usage: python search_multi_site_jobs.py [scrape|fill|both] [max_jobs]")


def _print_results(results: dict[str, list[dict[str, str]]]) -> None:
    total = 0
    print(f"\n{'='*70}")
    print("SCRAPE RESULTS: Matching Dev Jobs by Site")
    print(f"{'='*70}")
    for site_name, jobs in results.items():
        print(f"\n--- {site_name} ({len(jobs)} matches) ---")
        if not jobs:
            print("  (no matching roles)")
        for job in jobs:
            print(f"  [{job['keyword']}] {job['title']}")
            print(f"    → {job['url']}")
            total += 1
    print(f"\n{'='*70}")
    print(f"Total: {total} matching jobs across {len(results)} sites")


def _print_fill_report(reports: list[dict]) -> None:
    print(f"\n{'='*70}")
    print("AUTOFILL REPORT")
    print(f"{'='*70}")
    for r in reports:
        job = r["job"]
        print(f"\n  {job['title']} @ {job.get('site', '?')}")
        print(f"  {job['url']}")
        if "error" in r:
            print(f"  ERROR: {r['error']}")
        else:
            for field, status in r["fill_results"].items():
                marker = "✓" if "filled" in status else "✗"
                print(f"    [{marker}] {field}: {status}")


if __name__ == "__main__":
    main()
