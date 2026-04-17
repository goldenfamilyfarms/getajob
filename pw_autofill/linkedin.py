"""LinkedIn Jobs crawler — scrape recommended jobs, click Apply, scan fields.

Handles two application types:
1. Easy Apply: Multi-step modal (contact info → resume → custom questions → review)
2. External redirect: Navigate to ATS site, detect platform, scan fields

Produces a recon report of field types/labels per ATS platform + gap analysis.

Context: LOCAL
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from playwright.async_api import BrowserContext, Frame, Page

from pw_autofill.config import ApplicantConfig
from pw_autofill.fields import (
    FieldLocator,
    LocatorStrategy,
    fill_text_field,
    select_dropdown,
    upload_file,
)
from pw_autofill.filler import fill_application
from pw_autofill.ledger import SubmissionLedger
from pw_autofill.report import FillReport, FillResult

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------

@dataclass
class LinkedInJob:
    """A single job listing from LinkedIn."""
    title: str
    company: str
    location: str
    url: str
    apply_type: str = ""  # "easy_apply" | "external" | "unknown"
    external_url: str = ""
    ats_platform: str = ""  # "greenhouse", "lever", "workday", etc.


@dataclass
class FieldInfo:
    """Metadata about a single form field found on an application page."""
    tag: str
    field_type: str
    label: str = ""
    name: str = ""
    id: str = ""
    placeholder: str = ""
    aria_label: str = ""
    role: str = ""
    required: bool = False
    options: list[str] = field(default_factory=list)


@dataclass
class ApplicationRecon:
    """Recon data for a single job application page."""
    job: LinkedInJob
    fields: list[FieldInfo] = field(default_factory=list)
    matched_fields: list[str] = field(default_factory=list)
    unmatched_fields: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    timestamp: str = ""


@dataclass
class ReconReport:
    """Aggregated recon across all scanned applications."""
    total_jobs_found: int = 0
    total_scanned: int = 0
    easy_apply_count: int = 0
    external_count: int = 0
    applications: list[ApplicationRecon] = field(default_factory=list)
    ats_platforms: dict[str, int] = field(default_factory=dict)
    field_gap_summary: dict[str, int] = field(default_factory=dict)
    timestamp: str = ""
    fill_reports: list[FillReport] = field(default_factory=list)
    total_filled: int = 0
    total_submitted: int = 0
    total_submit_failed: int = 0
    total_skipped_duplicate: int = 0
    total_skipped_incomplete: int = 0
    total_skipped_user: int = 0
    total_dry_run: int = 0

# ---------------------------------------------------------------------------
# Easy Apply confirmation indicators
# ---------------------------------------------------------------------------

_EA_CONFIRM_SELECTORS: list[str] = [
    'text="Application submitted"',
    'text="Your application was sent"',
    '[class*="artdeco-toast"]',  # LinkedIn toast notification
]

# ---------------------------------------------------------------------------
# External ATS confirmation indicators
# ---------------------------------------------------------------------------

_EXT_CONFIRM_PATTERNS: list[str] = [
    "thank you",
    "application received",
    "application submitted",
    "successfully submitted",
    "we received your application",
]

# ---------------------------------------------------------------------------
# External ATS submit button selectors (by platform)
# ---------------------------------------------------------------------------

_EXT_SUBMIT_SELECTORS: dict[str, list[str]] = {
    "greenhouse": [
        'button:has-text("Submit Application")',
        'input[type="submit"][value*="Submit"]',
    ],
    "lever": [
        'button:has-text("Submit application")',
        'button[type="submit"]',
    ],
    "workday": [
        'button:has-text("Submit")',
        'button[data-automation-id="bottom-navigation-next-button"]',
    ],
    "_generic": [
        'button[type="submit"]',
        'input[type="submit"]',
        'button:has-text("Submit")',
        'button:has-text("Apply")',
    ],
}

# ---------------------------------------------------------------------------
# ATS platform detection
# ---------------------------------------------------------------------------

_ATS_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("greenhouse", re.compile(r"greenhouse\.io|boards\.greenhouse", re.I)),
    ("lever", re.compile(r"lever\.co|jobs\.lever", re.I)),
    ("workday", re.compile(r"myworkday|workday\.com|wd\d+\.myworkdayjobs", re.I)),
    ("icims", re.compile(r"icims\.com", re.I)),
    ("taleo", re.compile(r"taleo\.net", re.I)),
    ("oracle_hcm", re.compile(r"oraclecloud\.com/hcmUI|fa\.us\d+\.oraclecloud", re.I)),
    ("phenom", re.compile(r"phenom-feeds|\.phenom\.com", re.I)),
    ("ashby", re.compile(r"ashbyhq\.com|jobs\.ashby", re.I)),
    ("bamboohr", re.compile(r"bamboohr\.com", re.I)),
    ("smartrecruiters", re.compile(r"smartrecruiters\.com", re.I)),
    ("jobvite", re.compile(r"jobvite\.com", re.I)),
    ("breezy", re.compile(r"breezy\.hr", re.I)),
    ("jazz", re.compile(r"jazz\.co|applytojob\.com", re.I)),
    ("rippling", re.compile(r"rippling\.com", re.I)),
    ("wellfound", re.compile(r"wellfound\.com|angel\.co", re.I)),
    ("comeet", re.compile(r"comeet\.com", re.I)),
    ("eightfold", re.compile(r"eightfold\.ai", re.I)),
    ("company_careers", re.compile(
        r"careers\.amd\.com|careers\.cisco\.com|careers\.google\.com|"
        r"amazon\.jobs|jobs\.apple\.com|careers\.microsoft\.com",
        re.I,
    )),
]


def detect_ats_platform(url: str) -> str:
    """Detect ATS platform from URL. Returns platform name or 'unknown'."""
    for name, pattern in _ATS_PATTERNS:
        if pattern.search(url):
            return name
    return "unknown"


# ---------------------------------------------------------------------------
# Known field patterns for matching against applicant_config.json
# ---------------------------------------------------------------------------

_KNOWN_FIELD_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bfirst[\s_-]*name\b", re.I), "first_name"),
    (re.compile(r"\blast[\s_-]*name\b", re.I), "last_name"),
    (re.compile(r"\bfull[\s_-]*name\b", re.I), "full_name"),
    (re.compile(r"\be[\s_-]*mail\b", re.I), "email"),
    (re.compile(r"\bphone\b|\bmobile\b|\bcell\b", re.I), "phone"),
    (re.compile(r"\blinkedin\b", re.I), "linkedin"),
    (re.compile(r"\bcountry\b", re.I), "country"),
    (re.compile(r"\bcurrent[\s_-]*company\b|\bemployer\b", re.I), "current_company"),
    (re.compile(r"\bcurrent[\s_-]*title\b|\bjob[\s_-]*title\b", re.I), "current_title"),
    (re.compile(r"\blocation\b|\bcity\b|\baddress\b", re.I), "location"),
    (re.compile(r"\bresume\b|\bcv\b|\battach\b", re.I), "resume"),
    (re.compile(r"\bcover[\s_-]*letter\b", re.I), "cover_letter"),
]


def classify_field(label: str) -> str:
    """Match a field label to a known config key, or return 'UNKNOWN'."""
    for pattern, key in _KNOWN_FIELD_PATTERNS:
        if pattern.search(label):
            return key
    return "UNKNOWN"

# ---------------------------------------------------------------------------
# Account-creation gate detection patterns
# ---------------------------------------------------------------------------

_GATE_FIELD_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"create\s+password", re.I),
    re.compile(r"confirm\s+password", re.I),
    re.compile(r"create\s+account", re.I),
    re.compile(r"sign\s+up", re.I),
    re.compile(r"register", re.I),
]

_CAPTCHA_PATTERNS: list[str] = ["captcha", "recaptcha", "hcaptcha"]

# Common cookie-consent accept button selectors
_COOKIE_ACCEPT_SELECTORS: list[str] = [
    'button:has-text("Accept all")',
    'button:has-text("Accept All")',
    'button:has-text("Accept cookies")',
    'button:has-text("Accept Cookies")',
    'button:has-text("Accept")',
    'button:has-text("I agree")',
    'button:has-text("Agree")',
    'button:has-text("OK")',
    'button:has-text("Got it")',
    'button[id*="cookie" i][id*="accept" i]',
    'button[class*="cookie" i][class*="accept" i]',
    '[data-testid*="cookie-accept"]',
    '[data-testid*="accept-cookie"]',
]

# Sign-in link selectors for gate pages that show registration by default
_SIGN_IN_LINK_SELECTORS: list[str] = [
    'a:has-text("Sign in")',
    'a:has-text("Log in")',
    'a:has-text("Already have an account")',
    'button:has-text("Sign in")',
    'button:has-text("Log in")',
    'button:has-text("Already have an account")',
    'a:has-text("Sign In")',
    'a:has-text("Log In")',
]

# Application fields that indicate a real application form, not a gate
_APPLICATION_FIELD_KEYS: set[str] = {"resume", "cover_letter"}



# ---------------------------------------------------------------------------
# Field scanner — runs JS in page to extract all form field metadata
# ---------------------------------------------------------------------------

_SCAN_JS = """() => {
    const fields = [];

    function extractLabel(el) {
        let labelText = '';
        const id = el.id;
        if (id) {
            const label = document.querySelector(`label[for='${id}']`);
            if (label) labelText = label.textContent.trim();
        }
        if (!labelText) {
            const parent = el.closest('label');
            if (parent) labelText = parent.textContent.trim();
        }
        if (!labelText) {
            const labelledBy = el.getAttribute('aria-labelledby');
            if (labelledBy) {
                const labelEl = document.getElementById(labelledBy);
                if (labelEl) labelText = labelEl.textContent.trim();
            }
        }
        if (!labelText) {
            const ariaLabel = el.getAttribute('aria-label');
            if (ariaLabel) labelText = ariaLabel.trim();
        }
        if (!labelText) {
            const container = el.closest('[class*="field"]') || el.parentElement;
            if (container) {
                const lbl = container.querySelector(
                    '[class*="label"], legend, [class*="header"], h3, h4'
                );
                if (lbl) labelText = lbl.textContent.trim();
            }
        }
        if (!labelText) {
            let node = el.parentElement;
            for (let i = 0; i < 5 && node; i++) {
                for (const child of node.children) {
                    if (child === el || child.contains(el)) continue;
                    if (child.getAttribute('role') === 'combobox') continue;
                    const txt = child.textContent.trim();
                    if (txt.length > 3 && txt.length < 200) {
                        labelText = txt;
                        break;
                    }
                }
                if (labelText) break;
                node = node.parentElement;
            }
        }
        return labelText;
    }

    function getOptions(el) {
        if (el.tagName.toLowerCase() === 'select') {
            return Array.from(el.options).map(o => o.text.trim()).filter(t => t);
        }
        return [];
    }

    const nativeEls = document.querySelectorAll('input, select, textarea');
    nativeEls.forEach(el => {
        const type = (el.type || '').toLowerCase();
        if (type === 'hidden' || type === 'submit' || type === 'button') return;
        if (el.offsetParent === null && type !== 'file') return;

        fields.push({
            tag: el.tagName.toLowerCase(),
            id: el.id || '',
            name: el.name || '',
            type: type,
            placeholder: el.placeholder || '',
            label: extractLabel(el) || '',
            aria_label: el.getAttribute('aria-label') || '',
            role: el.getAttribute('role') || '',
            required: el.required || el.getAttribute('aria-required') === 'true',
            options: getOptions(el),
        });
    });

    const comboboxes = document.querySelectorAll('[role="combobox"]');
    comboboxes.forEach(el => {
        if (el.tagName.toLowerCase() === 'input') return;
        if (el.offsetParent === null) return;
        fields.push({
            tag: el.tagName.toLowerCase(),
            id: el.id || '',
            name: el.getAttribute('name') || '',
            type: 'combobox',
            placeholder: '',
            label: extractLabel(el) || '',
            aria_label: el.getAttribute('aria-label') || '',
            role: 'combobox',
            required: el.getAttribute('aria-required') === 'true',
            options: [],
        });
    });

    return fields;
}"""


async def scan_page_fields(page: Page | Frame) -> list[FieldInfo]:
    """Scan all visible form fields on the current page."""
    try:
        raw = await page.evaluate(_SCAN_JS)
    except Exception as exc:
        logger.warning("Field scan failed: %s", exc)
        return []

    return [
        FieldInfo(
            tag=f.get("tag", ""),
            field_type=f.get("type", ""),
            label=f.get("label", ""),
            name=f.get("name", ""),
            id=f.get("id", ""),
            placeholder=f.get("placeholder", ""),
            aria_label=f.get("aria_label", ""),
            role=f.get("role", ""),
            required=f.get("required", False),
            options=f.get("options", []),
        )
        for f in raw
    ]


# ---------------------------------------------------------------------------
# LinkedIn job card scraper
# ---------------------------------------------------------------------------

async def _get_content_frame(page: Page):
    """Return the Frame containing LinkedIn job content.

    With ``channel="chrome"`` (real Chrome), LinkedIn renders job cards
    directly in the main frame.  Bundled Chromium may still use an
    iframe, so we check the main frame first and fall back to child
    frames.
    """
    # Main frame first — this is the common case with real Chrome
    try:
        main_count = await page.main_frame.evaluate(
            "() => document.querySelectorAll('a[href*=\"/jobs/view/\"]').length"
        )
        if main_count > 0:
            logger.debug("Main frame has %d job links", main_count)
            return page.main_frame
    except Exception:
        pass

    # Fallback: search child frames (bundled Chromium / iframe layout)
    logger.debug("Searching %d child frames for job links", len(page.frames) - 1)
    for frame in page.frames:
        if frame == page.main_frame:
            continue
        try:
            count = await frame.evaluate(
                "() => document.querySelectorAll('a[href*=\"/jobs/view/\"]').length"
            )
            if count > 0:
                logger.debug("Frame %s: %d job links", frame.url[:80], count)
                return frame
        except Exception:
            continue

    logger.warning("No job links found in any frame")
    return page.main_frame


async def scrape_job_cards(page: Page) -> list[LinkedInJob]:
    """Extract job cards from the LinkedIn recommended jobs list page.

    Expects the page to be on /jobs/collections/recommended/.
    LinkedIn renders content inside a same-origin iframe, so we use
    page.frames to find the correct frame and run evaluate() on it.
    """
    frame = await _get_content_frame(page)

    raw = await frame.evaluate("""() => {
        const links = document.querySelectorAll('a[href*="/jobs/view/"]');
        const results = [];
        const seen = new Set();

        for (const a of links) {
            const href = a.getAttribute('href') || '';
            const match = href.match(/\\/jobs\\/view\\/(\\d+)/);
            if (!match) continue;
            const jobId = match[1];
            if (seen.has(jobId)) continue;
            seen.add(jobId);

            // Title from <strong> inside the link
            const strong = a.querySelector('strong');
            let title = strong ? strong.textContent.trim() : '';
            if (!title) title = a.textContent.trim().substring(0, 120);

            // Walk up to the card container (li) for company + location
            const li = a.closest('li');
            let company = '';
            let location = '';
            let isEasyApply = false;

            if (li) {
                // Check for "Easy Apply" text anywhere in the card
                const cardText = li.textContent || '';
                isEasyApply = cardText.includes('Easy Apply');

                // Company: sibling div after the link's parent container
                const linkParent = a.parentElement;
                if (linkParent) {
                    const nextSib = linkParent.nextElementSibling;
                    if (nextSib && !nextSib.querySelector('a[href*="/jobs/view/"]')) {
                        company = nextSib.textContent.trim();
                    }
                    // Location: first <ul> sibling after company
                    const lists = linkParent.parentElement
                        ? linkParent.parentElement.querySelectorAll('ul')
                        : [];
                    for (const ul of lists) {
                        const li0 = ul.querySelector('li');
                        if (li0) {
                            const txt = li0.textContent.trim();
                            // Location heuristic: contains comma or parens
                            if (txt.includes(',') || txt.includes('(')) {
                                location = txt;
                                break;
                            }
                        }
                    }
                }
            }

            results.push({ title, company, location, jobId, isEasyApply });
        }
        return results;
    }""")

    jobs: list[LinkedInJob] = []
    for r in raw:
        title = re.sub(r"\s+with verification$", "", r.get("title", "").strip())
        apply_type = "easy_apply" if r.get("isEasyApply") else ""
        jobs.append(LinkedInJob(
            title=title,
            company=r.get("company", "").strip(),
            location=r.get("location", "").strip(),
            url=f"https://www.linkedin.com/jobs/view/{r['jobId']}/",
            apply_type=apply_type,
        ))

    logger.info("Scraped %d unique job cards", len(jobs))
    return jobs


async def _scroll_job_list(page: Page, frame, max_scrolls: int = 25, delay: float = 1.5) -> int:
    """Scroll the job-list sidebar incrementally to force LinkedIn to render all lazy-loaded cards.

    Uses async pauses between each scroll step so the browser event loop
    can fire IntersectionObserver callbacks and fetch new card batches.

    Returns the final count of job links visible in the DOM.
    """
    # Identify the scrollable container — LinkedIn uses several class names
    container_js = """() => {
        const selectors = [
            '.scaffold-layout__list',
            '.jobs-search-results-list',
            '.scaffold-layout__list-container',
            '[class*="jobs-search-results"]',
            '.scaffold-layout__list-detail-inner',
        ];
        for (const sel of selectors) {
            const el = document.querySelector(sel);
            if (el && el.scrollHeight > el.clientHeight) return sel;
        }
        // Fallback: find any scrollable ancestor of a job link
        const link = document.querySelector('a[href*="/jobs/view/"]');
        if (!link) return null;
        let el = link.parentElement;
        while (el && el !== document.body) {
            if (el.scrollHeight > el.clientHeight + 50) {
                // Tag it so we can find it again
                el.setAttribute('data-kiro-scroll', '1');
                return '[data-kiro-scroll="1"]';
            }
            el = el.parentElement;
        }
        return null;
    }"""

    container_sel = await frame.evaluate(container_js)
    if not container_sel:
        logger.debug("No scrollable job list container found")
        count = await frame.evaluate(
            "() => document.querySelectorAll('a[href*=\"/jobs/view/\"]').length"
        )
        return count

    logger.debug("Scrolling container: %s", container_sel)

    prev_count = 0
    stale_rounds = 0

    for i in range(max_scrolls):
        # Scroll one viewport-height down inside the container
        await frame.evaluate(f"""() => {{
            const c = document.querySelector('{container_sel}');
            if (c) c.scrollTop += c.clientHeight;
        }}""")
        await asyncio.sleep(delay)

        current_count = await frame.evaluate(
            "() => document.querySelectorAll('a[href*=\"/jobs/view/\"]').length"
        )
        logger.debug("Scroll step %d: %d job links", i + 1, current_count)

        if current_count == prev_count:
            stale_rounds += 1
            if stale_rounds >= 3:
                logger.debug("No new cards after %d stale rounds, done scrolling", stale_rounds)
                break
        else:
            stale_rounds = 0
        prev_count = current_count

    # Final count
    final = await frame.evaluate(
        "() => document.querySelectorAll('a[href*=\"/jobs/view/\"]').length"
    )
    logger.info("After scrolling: %d job links", final)
    return final



async def _dump_page_debug(page: Page) -> None:
    """Log diagnostic info about the current page state for debugging."""
    logger.debug("Current URL: %s", page.url)
    logger.debug("Frame count: %d", len(page.frames))

    # Check main frame for any job-related elements
    diagnostics = await page.evaluate("""() => {
        const info = {};
        info.url = location.href;
        info.title = document.title;
        info.jobLinks = document.querySelectorAll('a[href*="/jobs/view/"]').length;
        info.scaffoldList = !!document.querySelector('.scaffold-layout__list');
        info.jobSearchResults = !!document.querySelector('.jobs-search-results-list');
        info.jobCards = document.querySelectorAll('[class*="job-card"]').length;
        info.jobCardContainers = document.querySelectorAll('[class*="job-card-container"]').length;
        info.allLinks = document.querySelectorAll('a[href*="/jobs/"]').length;
        info.listItems = document.querySelectorAll('.scaffold-layout__list li').length;
        // Check for "No results" or empty state
        const body = document.body.innerText.substring(0, 500);
        info.bodySnippet = body;
        return info;
    }""")
    logger.info("Page diagnostics: %s", {k: v for k, v in diagnostics.items() if k != "bodySnippet"})
    logger.debug("Body snippet: %s", diagnostics.get("bodySnippet", "")[:300])


async def scrape_all_pages(
    page: Page,
    max_pages: int = 5,
) -> list[LinkedInJob]:
    """Scrape job cards across multiple pages of LinkedIn results.

    Scrolls the job list sidebar to load lazy-rendered cards, then
    clicks the pagination "View next page" button to advance.
    """
    all_jobs: list[LinkedInJob] = []
    seen_urls: set[str] = set()

    for page_num in range(1, max_pages + 1):
        logger.info("Scraping LinkedIn jobs page %d", page_num)
        await page.wait_for_load_state("domcontentloaded")

        # Wait for network to settle — LinkedIn loads cards via XHR
        try:
            await page.wait_for_load_state("networkidle", timeout=10000)
        except Exception:
            logger.debug("Network idle timeout — proceeding anyway")

        # Dump diagnostics on first page for debugging
        if page_num == 1:
            await _dump_page_debug(page)

        # Wait for at least one job card to appear (up to 20s)
        frame = await _get_content_frame(page)
        found = False
        for attempt in range(10):
            await asyncio.sleep(2)
            # Re-check frame each attempt — LinkedIn may lazy-mount iframes
            frame = await _get_content_frame(page)
            try:
                count = await frame.evaluate(
                    "() => document.querySelectorAll('a[href*=\"/jobs/view/\"]').length"
                )
            except Exception:
                count = 0
            if count > 0:
                logger.info("Found %d job links after %ds", count, (attempt + 1) * 2)
                found = True
                break
            logger.debug("No job links yet, waiting... (attempt %d/10)", attempt + 1)

        if not found:
            logger.warning("No job links found after 20s on page %d", page_num)
            # Dump diagnostics to help debug
            await _dump_page_debug(page)

        # Scroll sidebar to load all lazy-rendered cards on this page
        loaded = await _scroll_job_list(page, frame)
        logger.info("After scroll: %d job links on page %d", loaded, page_num)

        page_jobs = await scrape_job_cards(page)
        new_count = 0
        for job in page_jobs:
            if job.url not in seen_urls:
                seen_urls.add(job.url)
                all_jobs.append(job)
                new_count += 1

        logger.info("Page %d: %d new jobs (total: %d)", page_num, new_count, len(all_jobs))

        if page_num < max_pages:
            # Pagination — try multiple selector patterns
            next_selectors = [
                'button[aria-label="View next page"]',
                'button[aria-label="Page {next}"]'.format(next=page_num + 1),
                'li.artdeco-pagination__indicator--number button',
            ]
            clicked = False
            for sel in next_selectors:
                btn = page.locator(sel)
                if sel.endswith("button") and "Page" not in sel:
                    # For generic pagination, find the next page number
                    btn = page.locator(
                        f'button[aria-label="Page {page_num + 1}"]'
                    )
                if await btn.count() > 0 and await btn.first.is_enabled():
                    await btn.first.click()
                    await asyncio.sleep(3)
                    clicked = True
                    break
            if not clicked:
                logger.info("No more pages available")
                break

    return all_jobs


# ---------------------------------------------------------------------------
# Apply button detection
# ---------------------------------------------------------------------------

async def _extract_external_url_from_dom(page: Page) -> str:
    """Extract external application URL from LinkedIn's detail panel HTML.

    LinkedIn embeds the external ATS link in the detail panel as an
    ``<a>`` tag with class ``jobs-apply-button`` or inside a
    ``data-job-id`` container.  This is a reliable fallback when the
    new-tab interception fails (popup blocker, timing, etc.).

    Strategy order:
    1. ``<a>`` with apply-button class pointing off-site
    2. ``<a>`` inside detail panel matching known ATS/careers domains
    3. LinkedIn tracking redirect links (``/redir/redirect?url=...``)
    4. ``data-*`` / ``onclick`` attributes on Apply buttons
    5. Any off-site ``<a>`` in the detail panel (broadest)
    """
    try:
        url = await page.evaluate("""() => {
            // Helper: check if a URL's hostname ends with linkedin.com
            function isLinkedIn(href) {
                try {
                    return new URL(href).hostname.endsWith('linkedin.com');
                } catch { return false; }
            }

            // Strategy 1: <a> with apply-button class pointing off-site
            const applyLinks = document.querySelectorAll(
                'a[class*="apply-button"], '
                'a[class*="jobs-apply-button"], '
                'a[data-tracking-control-name*="apply"]'
            );
            for (const a of applyLinks) {
                const href = a.href || '';
                if (href && !isLinkedIn(href)) return href;
            }

            // Strategy 2: any <a> inside the detail panel whose href
            // points to a known ATS or external careers domain
            const detailPanel = document.querySelector(
                '[class*="jobs-unified-top-card"], '
                '[class*="job-details"], '
                '[class*="jobs-details"]'
            );
            if (detailPanel) {
                const links = detailPanel.querySelectorAll('a[href]');
                for (const a of links) {
                    const href = a.href || '';
                    if (href && !isLinkedIn(href) &&
                        (href.includes('greenhouse') || href.includes('lever.co') ||
                         href.includes('workday') || href.includes('icims') ||
                         href.includes('taleo') || href.includes('ashby') ||
                         href.includes('bamboohr') || href.includes('smartrecruiters') ||
                         href.includes('jobvite') || href.includes('oraclecloud') ||
                         href.includes('phenom') || href.includes('rippling') ||
                         href.includes('careers') || href.includes('jobs') ||
                         href.includes('apply'))) {
                        return href;
                    }
                }
            }

            // Strategy 3: LinkedIn tracking redirect — extract encoded URL
            const redirectLinks = document.querySelectorAll(
                'a[href*="/redir/redirect"], a[href*="externalApply"]'
            );
            for (const a of redirectLinks) {
                const href = a.href || '';
                try {
                    const u = new URL(href);
                    const target = u.searchParams.get('url') || u.searchParams.get('redirectUrl') || '';
                    if (target && !isLinkedIn(target)) return decodeURIComponent(target);
                } catch {}
            }

            // Strategy 4: check onclick/data attributes on Apply buttons
            const buttons = document.querySelectorAll(
                'button[class*="apply"], [class*="jobs-apply-button"]'
            );
            for (const btn of buttons) {
                for (const attr of btn.attributes) {
                    const val = attr.value || '';
                    if (val.startsWith('http') && !isLinkedIn(val)) {
                        return val;
                    }
                }
            }

            // Strategy 5: broadest — any off-site link in the detail panel
            if (detailPanel) {
                const allLinks = detailPanel.querySelectorAll('a[href]');
                for (const a of allLinks) {
                    const href = a.href || '';
                    if (href && href.startsWith('http') && !isLinkedIn(href)) {
                        return href;
                    }
                }
            }

            return '';
        }""")
        return url or ""
    except Exception as exc:
        logger.debug("DOM URL extraction failed: %s", exc)
        return ""

async def _close_extra_tabs(context: BrowserContext, main_page: Page) -> int:
    """Close all tabs except the main LinkedIn page.

    Returns the number of tabs closed.  Called between job scans to
    prevent stale tabs from being picked up by ``expect_page`` in the
    next ``detect_apply_type`` call.
    """
    closed = 0
    for p in context.pages:
        if p != main_page:
            try:
                await p.close()
                closed += 1
            except Exception:
                pass
    if closed:
        logger.info("Closed %d stale tab(s)", closed)
    return closed



async def _close_extra_tabs(context: BrowserContext, main_page: Page) -> int:
    """Close all tabs except the main LinkedIn page.

    Returns the number of tabs closed.  Called between job scans to
    prevent stale tabs from being picked up by ``expect_page`` in the
    next ``detect_apply_type`` call.
    """
    closed = 0
    for p in context.pages:
        if p != main_page:
            try:
                await p.close()
                closed += 1
            except Exception:
                pass
    if closed:
        logger.info("Closed %d stale tab(s)", closed)
    return closed


async def detect_apply_type(page: Page, job: LinkedInJob) -> LinkedInJob:
    """Detect whether a job is Easy Apply or external from the detail panel.

    If the job already has ``apply_type == "easy_apply"`` from card
    scraping, that is trusted.  Otherwise clicks the Apply button and
    captures the external URL from the resulting new tab.

    Fallback chain (each step only runs if previous failed):
    1. New-tab interception (with retry)
    2. Same-tab navigation detection
    3. href extraction from the Apply button element
    4. DOM scraping of the detail panel for external links
    """
    # Trust card-level Easy Apply detection
    if job.apply_type == "easy_apply":
        logger.info("Card-level Easy Apply for %s", job.title)
        return job

    # Close any stale tabs left over from previous job scans
    await _close_extra_tabs(page.context, page)

    # Search both frames for the Apply button
    frames_to_check = [page.main_frame]
    content_frame = await _get_content_frame(page)
    if content_frame != page.main_frame:
        frames_to_check.append(content_frame)

    for frame in frames_to_check:
        # Explicit Easy Apply button check
        easy_apply = frame.locator(
            'button:has-text("Easy Apply"), '
            'button[aria-label*="Easy Apply"], '
            '[class*="jobs-apply-button"]:has-text("Easy Apply")'
        )
        if await easy_apply.count() > 0:
            job.apply_type = "easy_apply"
            logger.info("Detected Easy Apply button for %s", job.title)
            return job

    # Not Easy Apply — find and click the Apply button to get external URL
    for frame in frames_to_check:
        apply_btn = frame.locator(
            'button:has-text("Apply"), '
            'a:has-text("Apply"), '
            '[class*="jobs-apply-button"]'
        )
        if await apply_btn.count() == 0:
            continue

        job.apply_type = "external"

        # --- Strategy 1: new-tab interception with retry ---
        for attempt in range(1, 3):
            try:
                async with page.context.expect_page(timeout=15000) as new_page_info:
                    await apply_btn.first.click()
                new_page = await new_page_info.value
                # Wait for redirects to settle — LinkedIn often opens a
                # redirect URL (linkedin.com/redir/...) that 302s to the
                # real ATS.  domcontentloaded fires on the redirect page
                # before the final destination loads.
                try:
                    await new_page.wait_for_load_state("networkidle", timeout=15000)
                except Exception:
                    # networkidle can be flaky; fall back to domcontentloaded
                    try:
                        await new_page.wait_for_load_state("domcontentloaded", timeout=5000)
                    except Exception:
                        pass
                captured = new_page.url
                # Reject blank pages or pages still on LinkedIn's domain.
                # Check the hostname only — UTM params like utm_source=linkedin.com
                # must not trigger a false rejection.
                is_blank = "about:blank" in captured
                _host = urlparse(captured).hostname or ""
                is_linkedin = _host.endswith("linkedin.com")
                if captured and not is_blank and not is_linkedin:
                    job.external_url = captured
                    job.ats_platform = detect_ats_platform(captured)
                    logger.info("External apply [new-tab, attempt %d]: %s", attempt, captured[:120])
                    await new_page.close()
                    break
                logger.info(
                    "New-tab rejected on attempt %d (blank=%s, linkedin=%s): %s",
                    attempt, is_blank, is_linkedin, captured[:120],
                )
                await new_page.close()
            except Exception as exc:
                logger.info(
                    "New-tab capture attempt %d failed for %s (%s)",
                    attempt, job.title[:50], type(exc).__name__,
                )
            # Clean up any leaked tabs before retry
            await _close_extra_tabs(page.context, page)
            if attempt < 2:
                await asyncio.sleep(2)

        # --- Strategy 2: same-tab navigation ---
        if not job.external_url:
            await asyncio.sleep(2)
            current_url = page.url
            if "/jobs/" not in current_url and current_url != "about:blank":
                job.external_url = current_url
                job.ats_platform = detect_ats_platform(current_url)
                logger.info("External apply [same-tab]: %s", current_url[:120])
                await page.go_back()
                await asyncio.sleep(2)

        # --- Strategy 3: href on the Apply button element ---
        if not job.external_url:
            try:
                href = await apply_btn.first.evaluate(
                    """el => {
                        if (el.href) return el.href;
                        const a = el.querySelector('a');
                        if (a && a.href) return a.href;
                        const pa = el.closest('a');
                        if (pa && pa.href) return pa.href;
                        return '';
                    }"""
                )
                _href_host = urlparse(href).hostname or "" if href else ""
                if href and not _href_host.endswith("linkedin.com"):
                    job.external_url = href
                    job.ats_platform = detect_ats_platform(href)
                    logger.info("External apply [href]: %s", href[:120])
            except Exception:
                pass

        # --- Strategy 4: scrape external URL from detail panel DOM ---
        if not job.external_url:
            dom_url = await _extract_external_url_from_dom(page)
            if dom_url:
                job.external_url = dom_url
                job.ats_platform = detect_ats_platform(dom_url)
                logger.info("External apply [DOM]: %s", dom_url[:120])

        if not job.external_url:
            logger.warning(
                "All URL capture methods failed for %s — external_url empty",
                job.title[:60],
            )

        return job

    logger.warning("No Apply button found for %s", job.title)
    job.apply_type = "unknown"
    return job



# ---------------------------------------------------------------------------
# Easy Apply modal scanner
# ---------------------------------------------------------------------------

async def scan_easy_apply_modal(page: Page) -> list[FieldInfo]:
    """Click Easy Apply, scan each step of the modal, collect all fields.

    Navigates through multi-step Easy Apply modals by clicking Next/Review/etc.
    Does NOT submit — stops before the final Submit button.
    LinkedIn renders inside an iframe.
    """
    all_fields: list[FieldInfo] = []
    frame = await _get_content_frame(page)

    # Click Easy Apply to open modal
    easy_btn = frame.locator(
        'button:has-text("Easy Apply"), '
        'button[aria-label*="Easy Apply"]'
    )
    if await easy_btn.count() == 0:
        return all_fields

    await easy_btn.first.click()
    await asyncio.sleep(2)

    # Scan up to 10 steps (most Easy Apply forms have 3-5)
    for step in range(10):
        # Scan fields — evaluate inside the content frame
        step_fields = await scan_page_fields(frame)
        all_fields.extend(step_fields)
        logger.info("Easy Apply step %d: %d fields", step + 1, len(step_fields))

        # Look for Next / Review / Continue button (NOT Submit) — inside iframe
        next_btn = frame.locator(
            'button[aria-label="Continue to next step"], '
            'button:has-text("Next"), '
            'button:has-text("Review"), '
            'button:has-text("Continue")'
        )
        submit_btn = frame.locator(
            'button:has-text("Submit application"), '
            'button[aria-label="Submit application"]'
        )

        # If we see Submit, we're done — don't click it
        if await submit_btn.count() > 0:
            logger.info("Reached Submit step — stopping scan")
            break

        if await next_btn.count() > 0:
            await next_btn.first.click()
            await asyncio.sleep(2)
        else:
            # No next button and no submit — we're done
            break

    # Close the modal
    dismiss = frame.locator(
        'button[aria-label="Dismiss"], '
        'button[aria-label="Discard"], '
        'button:has-text("Discard")'
    )
    if await dismiss.count() > 0:
        await dismiss.first.click()
        await asyncio.sleep(1)
        # Confirm discard if prompted
        confirm = frame.locator('button:has-text("Discard")')
        if await confirm.count() > 0:
            await confirm.first.click()
            await asyncio.sleep(1)

    return all_fields


# ---------------------------------------------------------------------------
# Easy Apply form filler
# ---------------------------------------------------------------------------


def _get_config_value(config: ApplicantConfig, attr: str) -> str | None:
    """Resolve an ApplicantConfig attribute name to its value."""
    if attr == "full_name":
        return f"{config.first_name} {config.last_name}"
    if attr == "resume":
        return config.resume_path
    return getattr(config, attr, None) or None


def _best_label(f: FieldInfo) -> str:
    """Extract the best available label from a FieldInfo, priority ordered."""
    return f.label or f.aria_label or f.placeholder or f.name or f.id or ""


def _build_field_locator(f: FieldInfo) -> FieldLocator:
    """Build a FieldLocator from FieldInfo metadata for fill primitives."""
    strategies: list[LocatorStrategy] = []
    label = _best_label(f)

    if f.id:
        strategies.append(LocatorStrategy(method="id", value=f.id))
    if f.name:
        strategies.append(LocatorStrategy(method="name", value=f.name))
    if f.label:
        strategies.append(LocatorStrategy(method="label", value=f.label))
    if f.placeholder:
        strategies.append(LocatorStrategy(method="placeholder", value=f.placeholder))
    if f.aria_label:
        strategies.append(LocatorStrategy(method="label", value=f.aria_label))

    return FieldLocator(
        field_name=label or "<unknown>",
        required=f.required,
        strategies=strategies,
    )


async def fill_easy_apply(
    page: Page,
    context: BrowserContext,
    job: LinkedInJob,
    config: ApplicantConfig,
) -> FillReport:
    """Fill an Easy Apply modal step-by-step without submitting.

    Opens the Easy Apply modal, iterates through each step scanning and
    filling fields, then stops when the Submit button is detected.
    The modal is left open for user review.

    Returns a FillReport with per-field results.
    """
    timestamp = datetime.now(timezone.utc).isoformat()
    report = FillReport(
        job_url=job.url,
        site_name="linkedin_easy_apply",
        timestamp=timestamp,
    )

    frame = await _get_content_frame(page)

    # Click Easy Apply to open modal
    easy_btn = frame.locator(
        'button:has-text("Easy Apply"), '
        'button[aria-label*="Easy Apply"]'
    )
    if await easy_btn.count() == 0:
        logger.warning("No Easy Apply button found for %s", job.url)
        return report

    await easy_btn.first.click()
    await asyncio.sleep(2)

    # Walk through up to 10 modal steps (most have 3-5)
    for step in range(10):
        step_fields = await scan_page_fields(frame)
        logger.info(
            "Easy Apply fill step %d: %d fields", step + 1, len(step_fields)
        )

        for f in step_fields:
            result = await _fill_single_field(frame, f, config)
            report.results.append(result)

        # Check for Submit — stop here, do NOT click
        submit_btn = frame.locator(
            'button:has-text("Submit application"), '
            'button[aria-label="Submit application"]'
        )
        if await submit_btn.count() > 0:
            logger.info("Reached Submit step — stopping fill (not submitting)")
            break

        # Advance to next step
        next_btn = frame.locator(
            'button[aria-label="Continue to next step"], '
            'button:has-text("Next"), '
            'button:has-text("Review"), '
            'button:has-text("Continue")'
        )
        if await next_btn.count() > 0:
            await next_btn.first.click()
            await asyncio.sleep(2)
        else:
            # No next button and no submit — done
            break

    return report


async def submit_easy_apply(
    page: Page,
    context: BrowserContext,
    job: LinkedInJob,
    fill_report: FillReport,
    config: ApplicantConfig,
) -> str:
    """Click Submit on Easy Apply modal. Returns submit_status string.

    Checks fill_report for incomplete fields before attempting submission.
    Locates the Submit button, clicks it, and waits up to 10 seconds for
    a confirmation indicator.

    Returns one of: "submitted", "submit_failed", "submit_skipped_incomplete".
    """
    # 1. Check fill_report for incomplete fields
    if fill_report.failed or fill_report.manual_attention:
        logger.info(
            "Skipping submit for %s — %d failed, %d manual_attention",
            job.url,
            len(fill_report.failed),
            len(fill_report.manual_attention),
        )
        return "submit_skipped_incomplete"

    # 2. Locate Submit button
    frame = await _get_content_frame(page)
    submit_btn = frame.locator(
        'button:has-text("Submit application"), '
        'button[aria-label="Submit application"]'
    )
    if await submit_btn.count() == 0:
        logger.warning("No Submit button found for %s", job.url)
        return "submit_failed"

    # 3. Click Submit
    await submit_btn.first.click()

    # 4. Wait for confirmation (up to 10s)
    for selector in _EA_CONFIRM_SELECTORS:
        try:
            await frame.locator(selector).wait_for(timeout=10_000)
            logger.info(
                "Easy Apply submitted: %s at %s", job.title, job.company
            )
            return "submitted"
        except Exception:
            continue

    logger.warning("No confirmation detected for %s", job.url)
    return "submit_failed"


async def _fill_single_field(
    frame: Page | Frame,
    f: FieldInfo,
    config: ApplicantConfig,
) -> FillResult:
    """Classify and fill a single field, returning the FillResult."""
    label = _best_label(f)
    if not label:
        return FillResult(
            field_name="<unlabeled>",
            status="manual_attention",
            error="No label found for field",
        )

    # 1. Try classify_field against known patterns
    attr = classify_field(label)

    # 2. Handle file uploads for resume/cv
    if attr in ("resume", "cover_letter") and f.field_type == "file":
        file_path = _get_config_value(config, attr)
        if file_path:
            try:
                return await upload_file(frame, file_path)
            except Exception as exc:
                return FillResult(
                    field_name=label,
                    status="failed",
                    value_intended=file_path,
                    error=str(exc),
                )
        return FillResult(
            field_name=label,
            status="manual_attention",
            error=f"No file path configured for {attr}",
        )

    # 3. Handle dropdowns/combobox
    if f.field_type in ("select", "combobox") or f.tag == "select":
        value = None
        if attr != "UNKNOWN":
            value = _get_config_value(config, attr)
        if value is None and _match_custom(label, config.custom_answers):
            value = _get_custom_value(label, config.custom_answers)
        if value is None:
            # Try dropdown_answers as fallback
            value = config.dropdown_answers.get(label)

        if value:
            locator = _build_dropdown_locator(frame, f)
            try:
                return await select_dropdown(frame, locator, value)
            except Exception as exc:
                return FillResult(
                    field_name=label,
                    status="failed",
                    value_intended=value,
                    error=str(exc),
                )
        return FillResult(
            field_name=label,
            status="manual_attention",
            error="No matching value for dropdown",
        )

    # 4. Handle text inputs
    if attr != "UNKNOWN":
        value = _get_config_value(config, attr)
        if value:
            locator_info = _build_field_locator(f)
            try:
                return await fill_text_field(frame, value, locator_info)
            except Exception as exc:
                return FillResult(
                    field_name=label,
                    status="failed",
                    value_intended=value,
                    error=str(exc),
                )

    # 5. Try custom_answers regex match
    if _match_custom(label, config.custom_answers):
        value = _get_custom_value(label, config.custom_answers)
        if value:
            locator_info = _build_field_locator(f)
            try:
                return await fill_text_field(frame, value, locator_info)
            except Exception as exc:
                return FillResult(
                    field_name=label,
                    status="failed",
                    value_intended=value,
                    error=str(exc),
                )

    # 6. No match — record as manual_attention
    return FillResult(
        field_name=label,
        status="manual_attention",
        error="No matching config attribute or custom answer",
    )


def _get_custom_value(label: str, custom_answers: dict[str, str]) -> str | None:
    """Find the first custom_answers value whose regex key matches the label."""
    for pattern, answer in custom_answers.items():
        try:
            if re.search(pattern, label, re.IGNORECASE):
                return answer
        except re.error:
            logger.warning("Invalid regex in custom_answers: %s", pattern)
            continue
    return None


def _build_dropdown_locator(frame: Page | Frame, f: FieldInfo):
    """Build a Playwright Locator for a dropdown field."""
    if f.id:
        return frame.locator(f"#{f.id}")
    if f.name:
        return frame.locator(f"[name='{f.name}']")
    if f.label:
        return frame.get_by_label(f.label)
    if f.aria_label:
        return frame.get_by_label(f.aria_label)
    # Fallback: try by role
    return frame.locator("select").first


# ---------------------------------------------------------------------------
# External application filler
# ---------------------------------------------------------------------------


async def fill_external(
    context: BrowserContext,
    job: LinkedInJob,
    config: ApplicantConfig,
) -> FillReport:
    """Open external URL in new tab, handle gates, fill via filler.py.

    The tab is left open after filling so the user can review before
    submitting manually.
    """
    url = job.external_url
    if not url:
        logger.warning("fill_external called with no external_url for %s", job.title)
        return FillReport(
            job_url=job.url,
            site_name=job.ats_platform or "unknown",
            timestamp=datetime.now(timezone.utc).isoformat(),
            results=[],
        )

    page = await context.new_page()
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=config.timeout)
        await asyncio.sleep(3)

        # Update ATS platform from final URL (may have redirected)
        job.ats_platform = detect_ats_platform(page.url)

        # Check for account-creation gate
        if await detect_account_gate(page):
            result = await handle_account_gate(page, config)
            if result == "skipped":
                logger.info("Account gate skipped for %s", url)
                return FillReport(
                    job_url=url,
                    site_name=job.ats_platform or "unknown",
                    timestamp=datetime.now(timezone.utc).isoformat(),
                    results=[],
                )

        # Delegate to filler.py for the actual form filling
        report = await fill_application(page, config, url, job.ats_platform or "unknown")
        return report

    except Exception as exc:
        logger.error("fill_external failed for %s: %s", url, exc)
        return FillReport(
            job_url=url,
            site_name=job.ats_platform or "unknown",
            timestamp=datetime.now(timezone.utc).isoformat(),
            results=[],
        )
    # NOTE: page is intentionally NOT closed — user reviews manually.


# ---------------------------------------------------------------------------
# External ATS submission
# ---------------------------------------------------------------------------


async def submit_external(
    page: Page,
    job: LinkedInJob,
    fill_report: FillReport,
) -> str:
    """Click Submit on external ATS form. Returns submit_status string."""
    # 1. Check fill_report for failed fields
    if fill_report.failed:
        logger.info(
            "Skipping external submit (incomplete fill) for %s at %s",
            job.title, job.company,
        )
        return "submit_skipped_incomplete"

    # 2. Get platform-specific selectors, fall back to generic
    platform = job.ats_platform or "_generic"
    selectors = _EXT_SUBMIT_SELECTORS.get(platform, _EXT_SUBMIT_SELECTORS["_generic"])

    # 3. Locate submit button
    submit_btn = None
    for sel in selectors:
        loc = page.locator(sel)
        if await loc.count() > 0:
            submit_btn = loc.first
            break

    # Fall back to generic if platform-specific didn't match
    if submit_btn is None and platform != "_generic":
        for sel in _EXT_SUBMIT_SELECTORS["_generic"]:
            loc = page.locator(sel)
            if await loc.count() > 0:
                submit_btn = loc.first
                break

    if submit_btn is None:
        logger.warning("No submit button found for %s", job.url)
        return "submit_failed"

    # 4. Capture current URL for change detection
    url_before = page.url

    # 5. Click Submit
    await submit_btn.click()

    # 6. Wait for confirmation (up to 15s)
    await asyncio.sleep(2)  # Brief wait for page transition

    # Check URL change (thank-you / confirmation page)
    if page.url != url_before:
        lower_url = page.url.lower()
        if any(kw in lower_url for kw in ("thank", "confirm", "success", "submitted")):
            logger.info(
                "External submitted (URL change): %s at %s",
                job.title, job.company,
            )
            return "submitted"

    # Check page text for confirmation patterns
    try:
        page_text = (await page.text_content("body") or "").lower()
        for pattern in _EXT_CONFIRM_PATTERNS:
            if pattern in page_text:
                logger.info(
                    "External submitted (text match): %s at %s",
                    job.title, job.company,
                )
                return "submitted"
    except Exception:
        pass

    # Wait remaining time and check again
    await asyncio.sleep(13)

    if page.url != url_before:
        logger.info(
            "External submitted (delayed URL change): %s at %s",
            job.title, job.company,
        )
        return "submitted"

    try:
        page_text = (await page.text_content("body") or "").lower()
        for pattern in _EXT_CONFIRM_PATTERNS:
            if pattern in page_text:
                logger.info(
                    "External submitted (delayed text): %s at %s",
                    job.title, job.company,
                )
                return "submitted"
    except Exception:
        pass

    logger.warning("No confirmation detected for external %s", job.url)
    return "submit_failed"

def prompt_user_confirm(job: LinkedInJob, fill_report: FillReport) -> str:
    """Show job details and prompt for y/n/abort. Returns 'y', 'n', or 'abort'."""
    total = len(fill_report.results)
    success = len(fill_report.succeeded)
    rate = f"{success}/{total} ({100 * success // total}%)" if total else "0/0 (0%)"

    print(f"\n{'─' * 37}")
    print(f"Submit: {job.title} at {job.company} ({job.apply_type})")
    print(f"Fill success: {rate}")

    while True:
        answer = input("Proceed? [y]es / [n]o / [a]bort: ").strip().lower()
        if answer in ("y", "yes"):
            return "y"
        if answer in ("n", "no"):
            return "n"
        if answer in ("a", "abort"):
            return "abort"
        print("Invalid input. Please enter y, n, or a.")



# ---------------------------------------------------------------------------
# External application scanner
# ---------------------------------------------------------------------------

_APPLY_BUTTON_SELECTORS: list[str] = [
    'a:has-text("Apply now")',
    'button:has-text("Apply now")',
    'a:has-text("Apply for this job")',
    'button:has-text("Apply for this job")',
    'a:has-text("Apply on company site")',
    'a[class*="apply"]:visible',
    'button[class*="apply"]:visible',
    '[data-testid*="apply"]',
]


async def _click_through_apply_button(
    page: Page,
    config: ApplicantConfig | None,
    existing_fields: list[FieldInfo],
) -> list[FieldInfo]:
    """Click an 'Apply Now' button on a job landing page to reach the real form.

    Company career sites (amazon.jobs, careers.amd.com, etc.) often show
    a job description page first.  The actual application form is behind
    an "Apply Now" button.  This function clicks through and scans the
    resulting page.

    Returns the new fields if more were found, otherwise the original list.
    """
    url_before = page.url

    for sel in _APPLY_BUTTON_SELECTORS:
        btn = page.locator(sel)
        if await btn.count() > 0 and await btn.first.is_visible():
            try:
                await btn.first.click()
                logger.info("Clicked apply button (%s) on %s", sel, url_before[:80])
                break
            except Exception:
                continue
    else:
        # No apply button found — return what we have
        return existing_fields

    # Wait for navigation or SPA transition
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=10000)
    except Exception:
        pass
    await asyncio.sleep(3)

    # Dismiss cookie banners on the new page
    await _dismiss_cookie_banner(page)

    # Handle gate if we landed on an account creation page
    if config and await detect_account_gate(page):
        logger.info("Gate detected after apply click — attempting auto-fill")
        gate_cleared = await _try_clear_gate_for_recon(page, config)
        if gate_cleared:
            logger.info("Gate cleared after apply click — scanning fields")
        else:
            logger.info("Gate not cleared after apply click — scanning visible fields")

    new_fields = await scan_page_fields(page)
    if len(new_fields) > len(existing_fields):
        logger.info(
            "Apply click-through found %d fields (was %d)",
            len(new_fields), len(existing_fields),
        )
        return new_fields

    return existing_fields


async def scan_external_application(
    context: BrowserContext,
    job: LinkedInJob,
    config: ApplicantConfig | None = None,
) -> list[FieldInfo]:
    """Open external application URL in new tab, handle gates, scan fields, close tab.

    If the landing page is a registration/login gate (detected via
    ``detect_account_gate``), attempts to auto-fill and submit the gate
    form to reach the real application page behind it.  Falls back to
    scanning whatever page is visible if the gate can't be cleared
    automatically (e.g. CAPTCHA, email verification).

    Args:
        context: Browser context for opening new tabs.
        job: The job whose external_url to scan.
        config: Applicant config for auto-filling gate fields.  When
            ``None``, gate handling is skipped and only the landing page
            is scanned.
    """
    url = job.external_url
    if not url:
        return []

    page = await context.new_page()
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        await asyncio.sleep(3)

        # Dismiss cookie banners before interacting with the page
        await _dismiss_cookie_banner(page)

        # Update ATS platform from final URL (may have redirected)
        final_url = page.url
        if job.ats_platform == "unknown":
            job.ats_platform = detect_ats_platform(final_url)

        # --- Gate handling during recon ---
        if config and await detect_account_gate(page):
            logger.info("Gate detected on %s — attempting auto-fill", final_url)
            gate_cleared = await _try_clear_gate_for_recon(page, config)
            if gate_cleared:
                logger.info("Gate cleared — scanning application fields")
            else:
                logger.info("Gate not fully cleared — scanning visible fields")

        fields = await scan_page_fields(page)

        # --- Click-through for landing pages (e.g. amazon.jobs) ---
        # Company career pages often show a job description first with
        # an "Apply Now" button that leads to the actual form.  If we
        # found few/no fields, try clicking through.
        if len(fields) <= 2:
            fields = await _click_through_apply_button(page, config, fields)

        return fields

    except Exception as exc:
        logger.warning("External scan failed for %s: %s", url, exc)
        return []
    finally:
        await page.close()


async def _dismiss_cookie_banner(page: Page) -> None:
    """Best-effort click on common cookie-consent accept buttons.

    Silently ignores failures — cookie banners vary wildly across ATS
    sites and missing one is not fatal.
    """
    for sel in _COOKIE_ACCEPT_SELECTORS:
        try:
            btn = page.locator(sel).first
            if await btn.count() and await btn.is_visible():
                await btn.click(timeout=2000)
                logger.info("Dismissed cookie banner via %s", sel)
                await asyncio.sleep(0.5)
                return
        except Exception:
            continue


async def _try_sign_in_on_gate(page: Page) -> bool:
    """If the gate page shows a 'Sign in' / 'Log in' link, click it.

    Many ATS sites default to the registration form.  If the user already
    has an account we want to sign in instead.  Returns ``True`` if a
    sign-in link was found and clicked.
    """
    for sel in _SIGN_IN_LINK_SELECTORS:
        try:
            link = page.locator(sel).first
            if await link.count() and await link.is_visible():
                await link.click()
                logger.info("Clicked sign-in link: %s", sel)
                try:
                    await page.wait_for_load_state("domcontentloaded", timeout=8000)
                except Exception:
                    pass
                await asyncio.sleep(2)
                return True
        except Exception:
            continue
    return False


async def _try_clear_gate_for_recon(page: Page, config: ApplicantConfig) -> bool:
    """Best-effort gate clearing for recon — no user interaction.

    Uses dedicated gate credentials (``config.gate_email`` /
    ``config.gate_password``) when available, falling back to the
    primary email and a random password.

    If the page looks like a registration form and a "Sign in" link is
    visible, clicks it first to switch to the login form.

    Returns ``True`` if the page navigated or changed significantly
    (indicating the gate was cleared), ``False`` otherwise (CAPTCHA,
    email verification, or submit failed).
    """
    url_before = page.url

    gate_email = config.gate_email or config.email
    gate_password = config.gate_password or secrets.token_urlsafe(16)

    # --- Try signing in if a link is available ---
    await _try_sign_in_on_gate(page)

    # Fill email
    for sel in ['input[type="email"]', 'input[name*="email"]', 'input[id*="email"]']:
        loc = page.locator(sel).first
        if await loc.count():
            await loc.fill(gate_email)
            break

    # Fill first name (only visible on registration forms)
    for sel in ['input[name*="first"]', 'input[id*="first"]',
                'input[name*="fname"]', 'input[id*="fname"]']:
        loc = page.locator(sel).first
        if await loc.count() and await loc.is_visible():
            await loc.fill(config.first_name)
            break

    # Fill last name (only visible on registration forms)
    for sel in ['input[name*="last"]', 'input[id*="last"]',
                'input[name*="lname"]', 'input[id*="lname"]']:
        loc = page.locator(sel).first
        if await loc.count() and await loc.is_visible():
            await loc.fill(config.last_name)
            break

    # Fill password fields with dedicated gate password
    pw_locs = page.locator('input[type="password"]')
    pw_count = await pw_locs.count()
    for i in range(pw_count):
        await pw_locs.nth(i).fill(gate_password)

    # Check for CAPTCHA before attempting submit — bail if present
    iframes = page.locator("iframe")
    iframe_count = await iframes.count()
    for i in range(iframe_count):
        src = await iframes.nth(i).get_attribute("src") or ""
        if any(pat in src.lower() for pat in _CAPTCHA_PATTERNS):
            logger.info("CAPTCHA detected during recon gate — skipping submit")
            return False

    # Click the most likely submit/continue button
    submit_selectors = [
        'button[type="submit"]',
        'input[type="submit"]',
        'button:has-text("Sign in")',
        'button:has-text("Log in")',
        'button:has-text("Create account")',
        'button:has-text("Sign up")',
        'button:has-text("Register")',
        'button:has-text("Continue")',
        'button:has-text("Next")',
    ]
    clicked = False
    for sel in submit_selectors:
        btn = page.locator(sel)
        if await btn.count() > 0 and await btn.first.is_visible():
            try:
                await btn.first.click()
                clicked = True
                break
            except Exception:
                continue

    if not clicked:
        logger.debug("No submit button found on gate page")
        return False

    # Wait for navigation or page change
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=10000)
    except Exception:
        pass
    await asyncio.sleep(3)

    # Check if we moved past the gate
    url_after = page.url
    if url_after != url_before:
        return True

    # URL didn't change — check if the page content changed (SPA gate)
    still_gated = await detect_account_gate(page)
    return not still_gated


# ---------------------------------------------------------------------------
# Account-creation gate detection
# ---------------------------------------------------------------------------


async def detect_account_gate(page: Page) -> bool:
    """Detect if the current page is a registration/login wall.

    Returns ``True`` when at least one field label matches a gate pattern
    (e.g. "create password", "sign up") **and** no typical application
    fields (resume upload, cover letter) are present.
    """
    fields = await scan_page_fields(page)

    has_gate_field = False
    has_app_field = False

    for f in fields:
        # Best label: label > aria_label > placeholder > name > id
        best_label = f.label or f.aria_label or f.placeholder or f.name or f.id
        if not best_label:
            continue

        # Check for registration-specific patterns
        if not has_gate_field:
            for pat in _GATE_FIELD_PATTERNS:
                if pat.search(best_label):
                    has_gate_field = True
                    break

        # Check for typical application fields
        if not has_app_field:
            key = classify_field(best_label)
            if key in _APPLICATION_FIELD_KEYS:
                has_app_field = True

    return has_gate_field and not has_app_field


async def handle_account_gate(page: Page, config: ApplicantConfig) -> str:
    """Auto-fill registration fields and pause for CAPTCHA / email verification.

    Returns ``"cleared"`` when the user signals the gate is passed, or
    ``"skipped"`` if the user chooses to skip.
    """
    loop = asyncio.get_event_loop()

    # --- Fill registration fields -------------------------------------------
    gate_email = config.gate_email or config.email
    gate_password = config.gate_password or secrets.token_urlsafe(16)

    # Try switching to sign-in form if available
    await _try_sign_in_on_gate(page)

    # Dismiss cookie banners
    await _dismiss_cookie_banner(page)

    # Email
    for sel in ['input[type="email"]', 'input[name*="email"]', 'input[id*="email"]']:
        loc = page.locator(sel).first
        if await loc.count():
            await loc.fill(gate_email)
            logger.info("Gate: filled email")
            break

    # First name (only on registration forms)
    for sel in [
        'input[name*="first"]', 'input[id*="first"]',
        'input[name*="fname"]', 'input[id*="fname"]',
    ]:
        loc = page.locator(sel).first
        if await loc.count() and await loc.is_visible():
            await loc.fill(config.first_name)
            logger.info("Gate: filled first name")
            break

    # Last name (only on registration forms)
    for sel in [
        'input[name*="last"]', 'input[id*="last"]',
        'input[name*="lname"]', 'input[id*="lname"]',
    ]:
        loc = page.locator(sel).first
        if await loc.count() and await loc.is_visible():
            await loc.fill(config.last_name)
            logger.info("Gate: filled last name")
            break

    # Password — use dedicated gate password
    for sel in ['input[type="password"]']:
        locs = page.locator(sel)
        count = await locs.count()
        for i in range(count):
            await locs.nth(i).fill(gate_password)
        if count:
            logger.info("Gate: filled %d password field(s)", count)

    # --- CAPTCHA detection ---------------------------------------------------
    iframes = page.locator("iframe")
    iframe_count = await iframes.count()
    for i in range(iframe_count):
        src = await iframes.nth(i).get_attribute("src") or ""
        if any(pat in src.lower() for pat in _CAPTCHA_PATTERNS):
            print("\n⚠️  CAPTCHA detected — please solve it in the browser.")
            print("Type 'done' when finished, or 'skip' to skip this site.")
            response = await loop.run_in_executor(None, input, "> ")
            if response.strip().lower() == "skip":
                return "skipped"
            break

    # --- Email verification detection ----------------------------------------
    body_text = await page.inner_text("body")
    body_lower = body_text.lower()
    if "verify your email" in body_lower or "check your inbox" in body_lower:
        print("\n📧  Email verification required — complete it in your inbox.")
        print("Type 'done' when finished, or 'skip' to skip this site.")
        response = await loop.run_in_executor(None, input, "> ")
        if response.strip().lower() == "skip":
            return "skipped"

    return "cleared"


# ---------------------------------------------------------------------------
# Main recon orchestrator
# ---------------------------------------------------------------------------

async def run_linkedin_recon(
    page: Page,
    context: BrowserContext,
    config: ApplicantConfig | None = None,
    max_pages: int = 3,
    max_scan: int = 20,
    us_only: bool = True,
    custom_answers: dict[str, str] | None = None,
) -> ReconReport:
    """Full LinkedIn recon: scrape jobs → detect apply type → scan fields.

    Args:
        page: LinkedIn jobs page (already authenticated)
        context: Browser context for opening new tabs
        config: Applicant config for gate auto-fill during external scans
        max_pages: Max pagination pages to scrape
        max_scan: Max jobs to scan for fields
        us_only: Filter to US/Remote roles only
        custom_answers: From applicant_config.json for gap analysis
    """
    report = ReconReport(
        timestamp=datetime.now(timezone.utc).isoformat(),
    )

    # Phase 1: Scrape job cards
    print("\n" + "=" * 70)
    print("PHASE 1: SCRAPING LINKEDIN JOB CARDS")
    print("=" * 70)

    all_jobs = await scrape_all_pages(page, max_pages=max_pages)
    report.total_jobs_found = len(all_jobs)
    print(f"Found {len(all_jobs)} jobs across {max_pages} pages")

    if us_only:
        all_jobs = [j for j in all_jobs if _is_us_role(j)]
        print(f"Filtered to {len(all_jobs)} US/Remote roles")

    # Phase 2: Scan each job
    print("\n" + "=" * 70)
    print("PHASE 2: SCANNING APPLICATION FIELDS")
    print("=" * 70)

    scanned = 0
    for job in all_jobs:
        if scanned >= max_scan:
            print(f"\nReached max scan limit ({max_scan}). Stopping.")
            break

        print(f"\n[{scanned + 1}/{min(len(all_jobs), max_scan)}] {job.company}: {job.title}")

        try:
            # Click the job card to load details in right panel
            frame = await _get_content_frame(page)
            job_id = _extract_job_id(job.url)
            job_link = frame.locator(f'a[href*="{job_id}"]')
            link_count = await job_link.count()
            logger.info("Job %s: found %d links with id %s", job.title[:40], link_count, job_id)

            if link_count > 0:
                # Scroll the job card into view before clicking
                try:
                    await job_link.first.scroll_into_view_if_needed()
                    await asyncio.sleep(0.5)
                except Exception:
                    pass
                await job_link.first.click()
                await asyncio.sleep(3)

                # Wait for detail panel to load — look for Apply button
                apply_visible = page.locator(
                    'button:has-text("Apply"), '
                    'a:has-text("Apply"), '
                    '[class*="jobs-apply-button"]'
                )
                try:
                    await apply_visible.first.wait_for(state="visible", timeout=5000)
                except Exception:
                    logger.debug("Apply button not visible after 5s for %s", job.title)
                    # Debug: dump what's in the detail panel
                    try:
                        detail_info = await page.evaluate("""() => {
                            const info = {};
                            info.applyButtons = document.querySelectorAll('button:has([class*="apply"]), [class*="apply-button"]').length;
                            info.allButtons = document.querySelectorAll('button').length;
                            info.applyLinks = document.querySelectorAll('a[href*="apply"]').length;
                            // Check for the jobs-unified-top-card (detail panel header)
                            info.topCard = !!document.querySelector('[class*="jobs-unified-top-card"], [class*="job-details"]');
                            // Get text of any element with "apply" in class
                            const applyEls = document.querySelectorAll('[class*="apply"]');
                            info.applyClassElements = Array.from(applyEls).map(e => ({
                                tag: e.tagName, text: e.textContent.trim().substring(0, 50),
                                classes: e.className.substring(0, 80)
                            })).slice(0, 5);
                            return info;
                        }""")
                        logger.info("Detail panel debug: %s", detail_info)
                    except Exception:
                        pass
            else:
                logger.warning("No link found for job_id %s — skipping click", job_id)

            # Detect apply type
            job = await detect_apply_type(page, job)
            print(f"  Apply type: {job.apply_type}", end="")
            if job.ats_platform:
                print(f" ({job.ats_platform})", end="")
            print()

            # Scan fields based on apply type
            fields: list[FieldInfo] = []
            if job.apply_type == "easy_apply":
                fields = await scan_easy_apply_modal(page)
                report.easy_apply_count += 1
            elif job.apply_type == "external":
                fields = await scan_external_application(context, job, config)
                report.external_count += 1
                # Track ATS platforms
                platform = job.ats_platform or "unknown"
                report.ats_platforms[platform] = report.ats_platforms.get(platform, 0) + 1

            # Classify fields
            matched: list[str] = []
            unmatched: list[str] = []
            for f in fields:
                best_label = f.label or f.aria_label or f.placeholder or f.name or f.id
                if not best_label:
                    continue
                config_key = classify_field(best_label)
                if config_key != "UNKNOWN":
                    matched.append(f"{config_key} ({best_label})")
                else:
                    # Check against custom_answers
                    if custom_answers and _match_custom(best_label, custom_answers):
                        matched.append(f"custom ({best_label})")
                    else:
                        unmatched.append(best_label)
                        report.field_gap_summary[best_label] = (
                            report.field_gap_summary.get(best_label, 0) + 1
                        )

            recon = ApplicationRecon(
                job=job,
                fields=fields,
                matched_fields=matched,
                unmatched_fields=unmatched,
                timestamp=datetime.now(timezone.utc).isoformat(),
            )
            report.applications.append(recon)
            scanned += 1
            report.total_scanned = scanned

            print(f"  Fields: {len(fields)} total, {len(matched)} matched, {len(unmatched)} gaps")
            if unmatched:
                for gap in unmatched[:5]:
                    print(f"    GAP: {gap}")
                if len(unmatched) > 5:
                    print(f"    ... and {len(unmatched) - 5} more")

        except Exception as exc:
            logger.warning("Error scanning %s: %s", job.title, exc)
            print(f"  [error] {exc}")

        # Close any stale tabs before moving to the next job
        await _close_extra_tabs(context, page)

        # Brief pause between jobs
        await asyncio.sleep(1)

    # Summary
    print(f"\n{'=' * 70}")
    print(f"RECON SUMMARY")
    print(f"{'=' * 70}")
    print(f"Jobs found: {report.total_jobs_found}")
    print(f"Jobs scanned: {report.total_scanned}")
    print(f"Easy Apply: {report.easy_apply_count}")
    print(f"External: {report.external_count}")
    if report.ats_platforms:
        print(f"ATS platforms: {report.ats_platforms}")
    if report.field_gap_summary:
        print(f"\nTop field gaps (unmatched labels):")
        sorted_gaps = sorted(
            report.field_gap_summary.items(), key=lambda x: x[1], reverse=True
        )
        for label, count in sorted_gaps[:15]:
            print(f"  {count}x  {label}")
    print(f"{'=' * 70}")

    return report


# ---------------------------------------------------------------------------
# Pipeline orchestrator
# ---------------------------------------------------------------------------


async def run_linkedin_pipeline(
    page: Page,
    context: BrowserContext,
    config: ApplicantConfig,
    max_pages: int = 3,
    max_scan: int = 20,
    max_apply: int = 5,
    us_only: bool = True,
    recon_only: bool = False,
    report_dir: Path = Path("reports"),
    # --- Submission parameters ---
    live_mode: bool = False,
    confirm: bool = False,
    max_submit: int = 5,
    ledger_path: Path = Path("reports/submission_ledger.json"),
    submit_delay: float = 5.0,
    exclude_companies: frozenset[str] = frozenset(),
) -> ReconReport:
    """Top-level orchestrator: recon → fill → gap analysis → export.

    Coordinates the full LinkedIn pipeline. Runs recon first, optionally
    fills up to *max_apply* applications, analyses field gaps, and exports
    the report as JSON.
    """
    # Phase 1: Recon
    report = await run_linkedin_recon(
        page,
        context,
        config=config,
        max_pages=max_pages,
        max_scan=max_scan,
        us_only=us_only,
        custom_answers=config.custom_answers,
    )

    # Filter out jobs from excluded companies
    if exclude_companies:
        before = len(report.applications)
        report.applications = [
            app for app in report.applications
            if not _is_excluded_company(app.job.company, exclude_companies)
        ]
        excluded = before - len(report.applications)
        if excluded:
            print(f"Excluded {excluded} jobs from excluded companies")

    # Phase 2: Fill (unless recon-only)
    if not recon_only:
        filled = 0
        print("\n" + "=" * 70)
        print("PHASE 3: FILLING APPLICATIONS")
        print("=" * 70)

        for app in report.applications:
            if filled >= max_apply:
                print(f"\nReached max apply limit ({max_apply}). Stopping.")
                break

            job = app.job
            print(f"\n[{filled + 1}/{max_apply}] {job.company}: {job.title} ({job.apply_type})")

            try:
                if job.apply_type == "easy_apply":
                    fill_report = await fill_easy_apply(page, context, job, config)
                elif job.apply_type == "external":
                    fill_report = await fill_external(context, job, config)
                else:
                    logger.info("Skipping %s — unknown apply type", job.title)
                    continue

                report.fill_reports.append(fill_report)
                report.total_filled += 1
                filled += 1
                print(f"  Filled {len(fill_report.results)} fields")
            except Exception as exc:
                logger.warning("Error filling %s: %s", job.title, exc)
                print(f"  [error] {exc}")

        print(f"\nTotal filled: {report.total_filled}")

    # Phase 3: Submit (unless recon-only)
    if not recon_only and report.fill_reports:
        ledger = SubmissionLedger(ledger_path)
        submitted_count = 0

        print("\n" + "=" * 70)
        print("PHASE 4: SUBMISSION")
        print("=" * 70)

        for fill_report in report.fill_reports:
            job_id = _extract_job_id(fill_report.job_url)

            # Find matching job from applications
            job = None
            for app in report.applications:
                if app.job.url == fill_report.job_url:
                    job = app.job
                    break
            if job is None:
                logger.warning("No matching job for %s", fill_report.job_url)
                continue

            # Duplicate check
            if ledger.contains(job_id):
                fill_report.submit_status = "submit_skipped_duplicate"
                fill_report.submit_timestamp = datetime.now(timezone.utc).isoformat()
                report.total_skipped_duplicate += 1
                print(f"  [skip] {job.title} at {job.company} — already in ledger")
                continue

            # Dry-run check
            if not live_mode:
                fill_report.submit_status = "dry_run"
                fill_report.submit_timestamp = datetime.now(timezone.utc).isoformat()
                report.total_dry_run += 1
                print(f"  DRY RUN: would submit {job.title} at {job.company}")
                continue

            # Confirmation prompt
            if confirm:
                answer = prompt_user_confirm(job, fill_report)
                if answer == "n":
                    fill_report.submit_status = "submit_skipped_user"
                    fill_report.submit_timestamp = datetime.now(timezone.utc).isoformat()
                    report.total_skipped_user += 1
                    print(f"  [skip] User skipped {job.title}")
                    continue
                if answer == "abort":
                    print("  [abort] User aborted — stopping submissions.")
                    break

            # Log submission attempt
            print(f"  [{submitted_count + 1}/{max_submit}] Submitting {job.title} at {job.company}...")

            # Submit based on apply type
            fill_report.submit_timestamp = datetime.now(timezone.utc).isoformat()
            if job.apply_type == "easy_apply":
                status = await submit_easy_apply(page, context, job, fill_report, config)
            elif job.apply_type == "external":
                # Get the external page (last page in context)
                pages = context.pages
                ext_page = pages[-1] if len(pages) > 1 else page
                status = await submit_external(ext_page, job, fill_report)
            else:
                logger.info("Unknown apply type for %s — skipping submit", job.title)
                continue

            fill_report.submit_status = status

            if status == "submitted":
                ledger.record(job_id, job.title, job.company, job.apply_type, job.url)
                report.total_submitted += 1
                submitted_count += 1
                print(f"  [ok] Submitted {job.title} at {job.company}")
            elif status == "submit_failed":
                report.total_submit_failed += 1
                print(f"  [fail] Submit failed for {job.title} at {job.company}")
            elif status == "submit_skipped_incomplete":
                report.total_skipped_incomplete += 1
                print(f"  [skip] Incomplete fill for {job.title}")

            # Cooldown after actual submit attempt (success or failure)
            if status in ("submitted", "submit_failed"):
                print(f"  Cooling down {submit_delay}s before next submission...")
                await asyncio.sleep(submit_delay)

            # Max submit check
            if submitted_count >= max_submit:
                print(f"\nReached max submission limit ({max_submit}). Stopping.")
                break

        print(f"\nTotal submitted: {report.total_submitted}")

    # Phase 4: Gap analysis across all scanned fields
    all_fields = [f for app in report.applications for f in app.fields]
    if all_fields:
        matched, unmatched, gap_freq = analyze_gaps(all_fields, config)
        report.field_gap_summary = gap_freq

    # Phase 5: Export
    report_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    report_path = report_dir / f"linkedin_recon_{timestamp}.json"
    export_recon_report(report, report_path)

    # Phase 6: Summary
    print_run_summary(report, ledger_path, live_mode)

    return report


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# Non-US location indicators (reuse from main.py pattern)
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

_US_LOCATIONS = re.compile(
    r"\b(?:US|USA|United States|Remote\s*[-/]?\s*US|"
    r"New York|San Francisco|Seattle|Austin|Denver|Chicago|Boston|"
    r"Atlanta|Dallas|Houston|Phoenix|Portland|Salt Lake|Raleigh|"
    r"California|Texas|Virginia|Colorado|Washington|Oregon|"
    r"NYC|SF|LA|Kyle|"
    r"Remote$|Remote\))"
    r"\b",
    re.I,
)


def _is_excluded_company(company: str, exclusions: frozenset[str]) -> bool:
    """Return True if *company* matches any entry in *exclusions* (case-insensitive)."""
    return company.strip().lower() in {c.lower() for c in exclusions}


def _is_us_role(job: LinkedInJob) -> bool:
    """Return True if the job appears to be US-based or global-remote."""
    text = f"{job.title} {job.location} {job.url}"
    if _NON_US_LOCATIONS.search(text):
        return bool(_US_LOCATIONS.search(text))
    return True


def _extract_job_id(url: str) -> str:
    """Extract numeric job ID from LinkedIn URL."""
    match = re.search(r"/jobs/view/(\d+)", url)
    return match.group(1) if match else ""


def _match_custom(label: str, custom_answers: dict[str, str]) -> bool:
    """Check if a field label matches any custom_answers regex key."""
    return any(
        re.search(pattern, label, re.IGNORECASE)
        for pattern in custom_answers
    )


def analyze_gaps(
    fields: list[FieldInfo],
    config: ApplicantConfig,
) -> tuple[list[str], list[str], dict[str, int]]:
    """Returns (matched_labels, unmatched_labels, gap_frequency_dict).

    For each field, extract the best available label using the priority:
    label > aria_label > placeholder > name > id.
    Then try classify_field() against _KNOWN_FIELD_PATTERNS, and if that
    returns UNKNOWN, try _match_custom() against config.custom_answers.
    Fields that match neither are recorded as unmatched and counted in the
    gap frequency dict (sorted descending by count).
    """
    matched: list[str] = []
    unmatched: list[str] = []
    gap_counts: dict[str, int] = {}

    for f in fields:
        best_label = (
            f.label or f.aria_label or f.placeholder or f.name or f.id
        )
        if not best_label:
            best_label = "<unlabeled>"

        key = classify_field(best_label)
        if key != "UNKNOWN":
            matched.append(best_label)
            continue

        if _match_custom(best_label, config.custom_answers):
            matched.append(best_label)
            continue

        unmatched.append(best_label)
        gap_counts[best_label] = gap_counts.get(best_label, 0) + 1

    # Sort gap dict by frequency descending
    sorted_gaps = dict(
        sorted(gap_counts.items(), key=lambda item: item[1], reverse=True)
    )

    return matched, unmatched, sorted_gaps


def export_recon_report(report: ReconReport, path: Path) -> None:
    """Write recon report as JSON."""
    # Convert dataclasses to dicts, handling nested LinkedInJob
    data = {
        "total_jobs_found": report.total_jobs_found,
        "total_scanned": report.total_scanned,
        "easy_apply_count": report.easy_apply_count,
        "external_count": report.external_count,
        "ats_platforms": report.ats_platforms,
        "field_gap_summary": report.field_gap_summary,
        "timestamp": report.timestamp,
        "applications": [
            {
                "job": asdict(app.job),
                "fields": [asdict(f) for f in app.fields],
                "matched_fields": app.matched_fields,
                "unmatched_fields": app.unmatched_fields,
                "errors": app.errors,
                "timestamp": app.timestamp,
            }
            for app in report.applications
        ],
        "fill_reports": [asdict(fr) for fr in report.fill_reports],
        "total_filled": report.total_filled,
        "total_submitted": report.total_submitted,
        "total_submit_failed": report.total_submit_failed,
        "total_skipped_duplicate": report.total_skipped_duplicate,
        "total_skipped_incomplete": report.total_skipped_incomplete,
        "total_skipped_user": report.total_skipped_user,
        "total_dry_run": report.total_dry_run,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"Recon report saved: {path}")


def print_run_summary(
    report: ReconReport,
    ledger_path: Path | None,
    live_mode: bool,
) -> None:
    """Print submission summary table to console."""
    print(f"\n{'═' * 38}")
    print("  PIPELINE RUN SUMMARY")
    print(f"{'═' * 38}")
    print(f"  Jobs scanned:          {report.total_scanned:>5}")
    print(f"  Jobs filled:           {report.total_filled:>5}")
    print(f"  Submitted:             {report.total_submitted:>5}")
    print(f"  Submit failed:         {report.total_submit_failed:>5}")
    print(f"  Skipped (duplicate):   {report.total_skipped_duplicate:>5}")
    print(f"  Skipped (incomplete):  {report.total_skipped_incomplete:>5}")
    print(f"  Skipped (user):        {report.total_skipped_user:>5}")
    print(f"  Dry run:               {report.total_dry_run:>5}")
    print(f"{'═' * 38}")
    if live_mode and ledger_path:
        print(f"  Ledger: {ledger_path}")
        print(f"{'═' * 38}")
