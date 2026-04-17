"""Career site scraping — multi-site career page scraper with targeted scrapers.

Migrated from pw_autofill/scraper.py. Each site has a dedicated scraper that
handles its specific DOM structure, including lazy-loading, infinite scroll,
and JS-rendered content.

Uses the platform's core BrowserManager for browser context creation and
structured logging via the standard ``logging`` module.

Validates: Requirements 1.4, 15.1
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Awaitable

from playwright.async_api import Page, BrowserContext

# Forward-compatible import — core/browser.py may not exist yet.
try:
    from automation_platform.core.browser import BrowserManager
except ImportError:  # pragma: no cover
    BrowserManager = None  # type: ignore[assignment,misc]

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


@dataclass
class SiteConfig:
    """Configuration for a single career site to scrape."""

    name: str
    careers_url: str
    keyword_patterns: list[re.Pattern[str]] = field(default_factory=list)
    scraper: Callable[[Page], Awaitable[list[tuple[str, str]]]] | None = None


@dataclass
class ScrapedJob:
    """A job posting discovered during scraping."""

    title: str
    url: str
    company: str
    source_site: str
    discovered_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


# ---------------------------------------------------------------------------
# Default keywords and compiled patterns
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


# ---------------------------------------------------------------------------
# Keyword matching
# ---------------------------------------------------------------------------


def _matches_keyword(title: str) -> str | None:
    """Return first matching keyword or ``None``."""
    for pattern, kw in zip(_KW_PATTERNS, KEYWORDS):
        if pattern.search(title):
            return kw
    return None


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


async def _extract_links(page: Page, selector: str) -> list[dict[str, str]]:
    """Extract ``{text, href}`` dicts from all matching ``<a>`` elements."""
    return await page.eval_on_selector_all(
        selector,
        "els => els.map(el => ({text: (el.textContent || '').trim(), href: el.href})).filter(l => l.text.length > 3)",
    )


async def _scroll_to_load_all(
    page: Page, max_scrolls: int = 20, delay: float = 1.0
) -> None:
    """Scroll to bottom repeatedly to trigger lazy loading."""
    for _ in range(max_scrolls):
        prev_height = await page.evaluate("document.body.scrollHeight")
        await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await asyncio.sleep(delay)
        new_height = await page.evaluate("document.body.scrollHeight")
        if new_height == prev_height:
            break


# ---------------------------------------------------------------------------
# Targeted scrapers per site
# ---------------------------------------------------------------------------


async def scrape_grafana(page: Page) -> list[tuple[str, str]]:
    """Grafana — Greenhouse board, all jobs on one page, no lazy load."""
    await page.wait_for_selector("a[href*='greenhouse.io']", timeout=15000)
    raw = await _extract_links(page, "a[href*='greenhouse.io']")
    return [(r["text"], r["href"]) for r in raw]


async def scrape_datadog(page: Page) -> list[tuple[str, str]]:
    """Datadog — paginated React app with search box. Search each keyword."""
    all_links: list[tuple[str, str]] = []
    seen_urls: set[str] = set()

    search_terms = [
        "Software Developer",
        "Software Engineer",
        "Solutions Architect",
        "React Developer",
        "Python Developer",
        "Full Stack",
    ]

    for term in search_terms:
        search_box = page.locator(
            "input[type='search'], input[placeholder*='Search']"
        )
        if await search_box.count() == 0:
            break

        await search_box.first.fill("")
        await search_box.first.fill(term)
        search_btn = page.locator("button:has-text('SEARCH')")
        if await search_btn.count() > 0:
            await search_btn.first.click(timeout=5000)
        else:
            await search_box.first.press("Enter")
        await page.wait_for_timeout(3000)

        raw = await _extract_links(page, "a[href*='/detail/']")
        for r in raw:
            if r["href"] not in seen_urls:
                seen_urls.add(r["href"])
                all_links.append((r["text"], r["href"]))

    return all_links


async def scrape_elastic(page: Page) -> list[tuple[str, str]]:
    """Elastic — SPA with search via URL query params + pagination."""
    all_links: list[tuple[str, str]] = []
    seen_urls: set[str] = set()
    base = "https://jobs.elastic.co/"

    search_terms = [
        "Software Developer",
        "Software Engineer",
        "Solutions Architect",
        "Full Stack",
    ]

    for term in search_terms:
        encoded = term.replace(" ", "%20")
        await page.goto(
            f"{base}?q={encoded}&size=n_5_n", wait_until="domcontentloaded"
        )
        await page.wait_for_timeout(4000)

        for _ in range(5):
            raw = await page.eval_on_selector_all(
                "a[href*='/jobs/']",
                """els => els
                    .filter(el => {
                        const h = el.querySelector('h5');
                        return h && h.textContent.trim().length > 5;
                    })
                    .map(el => ({
                        text: el.querySelector('h5').textContent.trim(),
                        href: el.href
                    }))
                """,
            )
            for r in raw:
                if r["href"] not in seen_urls:
                    seen_urls.add(r["href"])
                    all_links.append((r["text"], r["href"]))

            next_btn = page.locator("button:has-text('Go to next page')")
            if await next_btn.count() > 0 and await next_btn.first.is_enabled():
                await next_btn.first.click()
                await page.wait_for_timeout(2000)
            else:
                break

    return all_links


async def scrape_newrelic(page: Page) -> list[tuple[str, str]]:
    """New Relic — careers page, may redirect to Greenhouse or custom board."""
    await page.wait_for_timeout(5000)
    await _scroll_to_load_all(page, max_scrolls=10)
    raw = await _extract_links(
        page, "a[href*='greenhouse'], a[href*='careers'], a[href*='job']"
    )
    if not raw:
        raw = await _extract_links(page, "a[href]")
    return [(r["text"], r["href"]) for r in raw]


async def scrape_honeycomb(page: Page) -> list[tuple[str, str]]:
    """Honeycomb — open roles page, typically Greenhouse or Lever."""
    await page.wait_for_timeout(5000)
    await _scroll_to_load_all(page, max_scrolls=10)
    raw = await _extract_links(
        page, "a[href*='greenhouse'], a[href*='lever'], a[href*='job']"
    )
    if not raw:
        raw = await _extract_links(page, "a[href]")
    return [(r["text"], r["href"]) for r in raw]


async def scrape_snowflake(page: Page) -> list[tuple[str, str]]:
    """Snowflake — heavy JS SPA careers page. Needs aggressive scrolling."""
    await page.wait_for_timeout(8000)
    for _ in range(10):
        load_more = page.locator(
            "button:has-text('Load More'), button:has-text('Show More')"
        )
        if await load_more.count() > 0:
            try:
                await load_more.first.click()
                await page.wait_for_timeout(2000)
            except Exception:
                break
        else:
            break
    await _scroll_to_load_all(page, max_scrolls=30, delay=2.0)
    raw = await _extract_links(page, "a[href*='/job/'], a[href*='careers']")
    if not raw:
        raw = await _extract_links(page, "a[href]")
    return [(r["text"], r["href"]) for r in raw]


async def scrape_observe(page: Page) -> list[tuple[str, str]]:
    """Observe Inc — careers page with embedded job board."""
    await page.wait_for_timeout(5000)
    await _scroll_to_load_all(page, max_scrolls=10)
    raw = await _extract_links(
        page, "a[href*='job'], a[href*='lever'], a[href*='greenhouse']"
    )
    if not raw:
        raw = await _extract_links(page, "a[href]")
    return [(r["text"], r["href"]) for r in raw]


async def scrape_causely(page: Page) -> list[tuple[str, str]]:
    """Causely — small startup, likely few listings."""
    await page.wait_for_timeout(5000)
    raw = await _extract_links(page, "a[href]")
    return [(r["text"], r["href"]) for r in raw]


async def scrape_ashby(page: Page) -> list[tuple[str, str]]:
    """Ashby-hosted boards (Dash0, Langfuse) — relative /org/UUID paths."""
    await page.wait_for_timeout(5000)
    raw = await page.eval_on_selector_all(
        "a[href]",
        r"""els => els
            .filter(el => {
                const h = el.querySelector('h3');
                const href = el.getAttribute('href') || '';
                return h && href.match(/^\/[\w-]+\/[0-9a-f-]{36}$/);
            })
            .map(el => ({
                text: (el.querySelector('h3') || el).textContent.trim(),
                href: el.href
            }))
        """,
    )
    return [(r["text"], r["href"]) for r in raw]


async def scrape_braintrust(page: Page) -> list[tuple[str, str]]:
    """Braintrust — careers page."""
    await page.wait_for_timeout(5000)
    await _scroll_to_load_all(page, max_scrolls=10)
    raw = await _extract_links(
        page,
        "a[href*='job'], a[href*='career'], a[href*='lever'], a[href*='greenhouse']",
    )
    if not raw:
        raw = await _extract_links(page, "a[href]")
    return [(r["text"], r["href"]) for r in raw]


async def scrape_honeyhive(page: Page) -> list[tuple[str, str]]:
    """HoneyHive — careers page, likely Ashby or Lever."""
    await page.wait_for_timeout(5000)
    raw = await _extract_links(
        page, "a[href*='job'], a[href*='ashby'], a[href*='lever']"
    )
    if not raw:
        raw = await _extract_links(page, "a[href]")
    return [(r["text"], r["href"]) for r in raw]


async def scrape_coralogix(page: Page) -> list[tuple[str, str]]:
    """Coralogix — Comeet-powered, loads jobs in iframe/JS widget."""
    await page.wait_for_timeout(8000)
    frames = page.frames
    for frame in frames:
        if "comeet" in (frame.url or ""):
            raw = await frame.eval_on_selector_all(
                "a[href]",
                "els => els.map(el => ({text: el.textContent.trim(), href: el.href})).filter(l => l.text.length > 3)",
            )
            return [(r["text"], r["href"]) for r in raw]
    # Fallback: try main page
    await _scroll_to_load_all(page, max_scrolls=15, delay=2.0)
    raw = await _extract_links(page, "a[href*='comeet'], a[href*='job']")
    if not raw:
        raw = await _extract_links(page, "a[href]")
    return [(r["text"], r["href"]) for r in raw]


async def scrape_dynatrace(page: Page) -> list[tuple[str, str]]:
    """Dynatrace — heavy SPA careers page with lazy loading."""
    await page.wait_for_timeout(5000)
    for _ in range(15):
        load_more = page.locator(
            "button:has-text('Load more'), button:has-text('Show more'), [class*='load-more']"
        )
        if await load_more.count() > 0:
            try:
                await load_more.first.click()
                await page.wait_for_timeout(2000)
            except Exception:
                break
        else:
            break
    await _scroll_to_load_all(page, max_scrolls=20, delay=1.5)
    raw = await _extract_links(
        page, "a[href*='/job/'], a[href*='/jobs/'], a[href*='careers']"
    )
    if not raw:
        raw = await _extract_links(page, "a[href]")
    return [(r["text"], r["href"]) for r in raw]


# ---------------------------------------------------------------------------
# Site registry
# ---------------------------------------------------------------------------

SITES: list[SiteConfig] = [
    SiteConfig(name="Grafana Labs", careers_url="https://grafana.com/about/careers/open-positions/", scraper=scrape_grafana),
    SiteConfig(name="Datadog", careers_url="https://careers.datadoghq.com/all-jobs/", scraper=scrape_datadog),
    SiteConfig(name="Elastic", careers_url="https://jobs.elastic.co/", scraper=scrape_elastic),
    SiteConfig(name="New Relic", careers_url="https://newrelic.com/careers", scraper=scrape_newrelic),
    SiteConfig(name="Honeycomb", careers_url="https://www.honeycomb.io/careers/open-roles", scraper=scrape_honeycomb),
    SiteConfig(name="Snowflake", careers_url="https://careers.snowflake.com/us/en", scraper=scrape_snowflake),
    SiteConfig(name="Observe Inc", careers_url="https://www.observeinc.com/careers#jobs", scraper=scrape_observe),
    SiteConfig(name="Causely", careers_url="https://www.causely.ai/careers", scraper=scrape_causely),
    SiteConfig(name="Dash0 (Ashby)", careers_url="https://jobs.ashbyhq.com/dash0", scraper=scrape_ashby),
    SiteConfig(name="Braintrust", careers_url="https://www.braintrust.dev/careers", scraper=scrape_braintrust),
    SiteConfig(name="HoneyHive", careers_url="https://careers.honeyhive.ai/", scraper=scrape_honeyhive),
    SiteConfig(name="Langfuse (Ashby)", careers_url="https://jobs.ashbyhq.com/langfuse", scraper=scrape_ashby),
    SiteConfig(name="Coralogix", careers_url="https://coralogix.com/careers/#comeet-jobs", scraper=scrape_coralogix),
    SiteConfig(name="Dynatrace", careers_url="https://www.dynatrace.com/careers/jobs/", scraper=scrape_dynatrace),
]


# ---------------------------------------------------------------------------
# Legacy compatibility alias
# ---------------------------------------------------------------------------


@dataclass
class JobMatch:
    """A keyword-matched job posting (legacy alias kept for compatibility)."""

    title: str
    url: str
    keyword: str
    site: str


# ---------------------------------------------------------------------------
# Main scrape orchestrator
# ---------------------------------------------------------------------------


async def scrape_all_sites(
    context: BrowserContext | None = None,
    *,
    browser_manager: BrowserManager | None = None,
    headless: bool = False,
    exclude_companies: frozenset[str] = frozenset(),
) -> dict[str, list[JobMatch]]:
    """Scrape all career sites, filter by keywords, return matches.

    Parameters
    ----------
    context:
        An existing Playwright ``BrowserContext``. If provided, it is used
        directly (backward-compatible path).
    browser_manager:
        A core ``BrowserManager`` instance. If *context* is ``None`` and a
        *browser_manager* is supplied, a new context is created via
        ``browser_manager.create_context()``.
    headless:
        Passed to ``BrowserManager.create_context()`` when creating a new
        context.
    exclude_companies:
        Company names to skip during scraping.

    Returns
    -------
    dict[str, list[JobMatch]]
        Mapping of site name → list of keyword-matched job postings.
    """
    own_context = False
    if context is None and browser_manager is not None:
        context = await browser_manager.create_context(headless=headless)
        own_context = True
    elif context is None:
        raise ValueError(
            "Either 'context' or 'browser_manager' must be provided."
        )

    excluded_lower = {c.lower() for c in exclude_companies}
    all_results: dict[str, list[JobMatch]] = {}

    try:
        for site_cfg in SITES:
            name = site_cfg.name
            if name.lower() in excluded_lower:
                logger.info("Skipping %s (excluded for this applicant)", name)
                continue

            url = site_cfg.careers_url
            scraper_fn = site_cfg.scraper
            if scraper_fn is None:
                logger.warning("No scraper defined for %s — skipping", name)
                continue

            logger.info("Scraping %s: %s", name, url)
            page = await context.new_page()
            matches: list[JobMatch] = []

            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=30000)
                raw_links = await scraper_fn(page)

                seen_urls: set[str] = set()
                for text, href in raw_links:
                    kw = _matches_keyword(text)
                    if kw and href not in seen_urls:
                        seen_urls.add(href)
                        matches.append(
                            JobMatch(title=text, url=href, keyword=kw, site=name)
                        )

                all_results[name] = matches
                logger.info("%s: %d matching jobs", name, len(matches))

            except BaseException as exc:
                all_results[name] = []
                logger.error("%s: error — %s", name, exc)

            finally:
                await page.close()
    finally:
        if own_context and context is not None:
            await context.close()

    return all_results
