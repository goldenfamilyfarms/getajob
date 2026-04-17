"""Multi-site career page scraper with targeted scrapers for JS-heavy sites.

Each site has a dedicated scraper that handles its specific DOM structure,
including lazy-loading, infinite scroll, and JS-rendered content.

Context: LOCAL
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field

from playwright.async_api import Page, BrowserContext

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


@dataclass
class JobMatch:
    title: str
    url: str
    keyword: str
    site: str


def _matches_keyword(title: str) -> str | None:
    """Return first matching keyword or None."""
    for pattern, kw in zip(_KW_PATTERNS, KEYWORDS):
        if pattern.search(title):
            return kw
    return None


async def _extract_links(page: Page, selector: str) -> list[tuple[str, str]]:
    """Extract (text, href) from all matching <a> elements."""
    return await page.eval_on_selector_all(
        selector,
        "els => els.map(el => ({text: (el.textContent || '').trim(), href: el.href})).filter(l => l.text.length > 3)",
    )


async def _scroll_to_load_all(page: Page, max_scrolls: int = 20, delay: float = 1.0) -> None:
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

    # Use a subset of keywords to avoid excessive searches (Datadog has 433+ jobs)
    search_terms = [
        "Software Developer", "Software Engineer", "Solutions Architect",
        "React Developer", "Python Developer", "Full Stack",
    ]

    for term in search_terms:
        search_box = page.locator("input[type='search'], input[placeholder*='Search']")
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
    """Elastic — SPA with search via URL query params + pagination (5 results/page)."""
    all_links: list[tuple[str, str]] = []
    seen_urls: set[str] = set()
    base = "https://jobs.elastic.co/"

    search_terms = [
        "Software Developer", "Software Engineer", "Solutions Architect",
        "Full Stack",
    ]

    for term in search_terms:
        encoded = term.replace(" ", "%20")
        await page.goto(f"{base}?q={encoded}&size=n_5_n", wait_until="domcontentloaded")
        await page.wait_for_timeout(4000)

        # Paginate through results (max 5 pages per search)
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

            # Try next page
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
    raw = await _extract_links(page, "a[href*='greenhouse'], a[href*='careers'], a[href*='job']")
    if not raw:
        raw = await _extract_links(page, "a[href]")
    return [(r["text"], r["href"]) for r in raw]


async def scrape_honeycomb(page: Page) -> list[tuple[str, str]]:
    """Honeycomb — open roles page, typically Greenhouse or Lever."""
    await page.wait_for_timeout(5000)
    await _scroll_to_load_all(page, max_scrolls=10)
    raw = await _extract_links(page, "a[href*='greenhouse'], a[href*='lever'], a[href*='job']")
    if not raw:
        raw = await _extract_links(page, "a[href]")
    return [(r["text"], r["href"]) for r in raw]


async def scrape_snowflake(page: Page) -> list[tuple[str, str]]:
    """Snowflake — heavy JS SPA careers page. Needs aggressive scrolling."""
    await page.wait_for_timeout(8000)
    # Try clicking "Load More" buttons if present
    for _ in range(10):
        load_more = page.locator("button:has-text('Load More'), button:has-text('Show More')")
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
    # Check for iframes (Lever, Greenhouse embeds)
    iframes = page.frame_locator("iframe")
    raw = await _extract_links(page, "a[href*='job'], a[href*='lever'], a[href*='greenhouse']")
    if not raw:
        raw = await _extract_links(page, "a[href]")
    return [(r["text"], r["href"]) for r in raw]


async def scrape_causely(page: Page) -> list[tuple[str, str]]:
    """Causely — small startup, likely few listings."""
    await page.wait_for_timeout(5000)
    raw = await _extract_links(page, "a[href]")
    return [(r["text"], r["href"]) for r in raw]


async def scrape_ashby(page: Page) -> list[tuple[str, str]]:
    """Ashby-hosted boards (Dash0, Langfuse) — job links are relative /org/UUID paths."""
    await page.wait_for_timeout(5000)
    # Ashby boards render job links as <a> with heading children inside a list
    # Links point to relative paths like /dash0/UUID or /langfuse/UUID
    raw = await page.eval_on_selector_all(
        "a[href]",
        """els => els
            .filter(el => {
                const h = el.querySelector('h3');
                const href = el.getAttribute('href') || '';
                // Ashby job links have an h3 title and a relative /org/uuid path
                return h && href.match(/^\\/[\\w-]+\\/[0-9a-f-]{36}$/);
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
    raw = await _extract_links(page, "a[href*='job'], a[href*='career'], a[href*='lever'], a[href*='greenhouse']")
    if not raw:
        raw = await _extract_links(page, "a[href]")
    return [(r["text"], r["href"]) for r in raw]


async def scrape_honeyhive(page: Page) -> list[tuple[str, str]]:
    """HoneyHive — careers page, likely Ashby or Lever."""
    await page.wait_for_timeout(5000)
    raw = await _extract_links(page, "a[href*='job'], a[href*='ashby'], a[href*='lever']")
    if not raw:
        raw = await _extract_links(page, "a[href]")
    return [(r["text"], r["href"]) for r in raw]


async def scrape_coralogix(page: Page) -> list[tuple[str, str]]:
    """Coralogix — Comeet-powered, loads jobs in iframe/JS widget."""
    await page.wait_for_timeout(8000)
    # Comeet embeds jobs in an iframe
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
    # Click "Load More" or scroll
    for _ in range(15):
        load_more = page.locator("button:has-text('Load more'), button:has-text('Show more'), [class*='load-more']")
        if await load_more.count() > 0:
            try:
                await load_more.first.click()
                await page.wait_for_timeout(2000)
            except Exception:
                break
        else:
            break
    await _scroll_to_load_all(page, max_scrolls=20, delay=1.5)
    raw = await _extract_links(page, "a[href*='/job/'], a[href*='/jobs/'], a[href*='careers']")
    if not raw:
        raw = await _extract_links(page, "a[href]")
    return [(r["text"], r["href"]) for r in raw]


# ---------------------------------------------------------------------------
# Site registry
# ---------------------------------------------------------------------------

SITES: list[dict] = [
    {"name": "Grafana Labs", "url": "https://grafana.com/about/careers/open-positions/", "scraper": scrape_grafana},
    {"name": "Datadog", "url": "https://careers.datadoghq.com/all-jobs/", "scraper": scrape_datadog},
    {"name": "Elastic", "url": "https://jobs.elastic.co/", "scraper": scrape_elastic},
    {"name": "New Relic", "url": "https://newrelic.com/careers", "scraper": scrape_newrelic},
    {"name": "Honeycomb", "url": "https://www.honeycomb.io/careers/open-roles", "scraper": scrape_honeycomb},
    {"name": "Snowflake", "url": "https://careers.snowflake.com/us/en", "scraper": scrape_snowflake},
    {"name": "Observe Inc", "url": "https://www.observeinc.com/careers#jobs", "scraper": scrape_observe},
    {"name": "Causely", "url": "https://www.causely.ai/careers", "scraper": scrape_causely},
    {"name": "Dash0 (Ashby)", "url": "https://jobs.ashbyhq.com/dash0", "scraper": scrape_ashby},
    {"name": "Braintrust", "url": "https://www.braintrust.dev/careers", "scraper": scrape_braintrust},
    {"name": "HoneyHive", "url": "https://careers.honeyhive.ai/", "scraper": scrape_honeyhive},
    {"name": "Langfuse (Ashby)", "url": "https://jobs.ashbyhq.com/langfuse", "scraper": scrape_ashby},
    {"name": "Coralogix", "url": "https://coralogix.com/careers/#comeet-jobs", "scraper": scrape_coralogix},
    {"name": "Dynatrace", "url": "https://www.dynatrace.com/careers/jobs/", "scraper": scrape_dynatrace},
]


# ---------------------------------------------------------------------------
# Main scrape orchestrator
# ---------------------------------------------------------------------------

async def scrape_all_sites(
    context: BrowserContext,
    exclude_companies: frozenset[str] = frozenset(),
) -> dict[str, list[JobMatch]]:
    """Scrape all career sites, filter by keywords, return matches."""
    excluded_lower = {c.lower() for c in exclude_companies}
    all_results: dict[str, list[JobMatch]] = {}

    for site in SITES:
        name = site["name"]
        if name.lower() in excluded_lower:
            print(f"\n[⊘] Skipping {name} (excluded for this applicant)")
            continue
        url = site["url"]
        scraper = site["scraper"]
        print(f"\n[→] Scraping {name}: {url}")

        page = await context.new_page()
        matches: list[JobMatch] = []

        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            raw_links = await scraper(page)

            seen_urls: set[str] = set()
            for text, href in raw_links:
                kw = _matches_keyword(text)
                if kw and href not in seen_urls:
                    seen_urls.add(href)
                    matches.append(JobMatch(title=text, url=href, keyword=kw, site=name))

            all_results[name] = matches
            print(f"[✓] {name}: {len(matches)} matching jobs")

        except BaseException as exc:
            all_results[name] = []
            print(f"[✗] {name}: error — {exc}")

        finally:
            await page.close()

    return all_results
