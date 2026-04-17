"""Search jobs.insightglobal.com for remote roles using Playwright.

Constructs search URLs for predefined keywords with the Remote filter,
navigates to each to verify it loads, extracts result counts,
and returns a dictionary of keyword -> search URL.

Context: LOCAL
Requires: playwright (python -m pip install playwright && playwright install chromium)
"""

from __future__ import annotations

import asyncio
import re
from urllib.parse import quote_plus

from playwright.async_api import async_playwright

BASE_URL = "https://jobs.insightglobal.com"
SEARCH_TEMPLATE = f"{BASE_URL}/find_a_job/?srch={{keyword}}&rd=Distance&remote=true"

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
    "Observability Architect",
    "Solutions Engineer",
    "DevOps Engineer",
    "Site Reliability Engineer",
    "Technical Lead",
    "platform engineer",    
    "principal software engineer",
    "principal engineer",
    "staff engineer",
    "technical architect",
    "cloud architect",
    "data architect",
    "backend engineer",
    "backend developer",
    "frontend engineer",
    "frontend developer",
]


def build_search_url(keyword: str) -> str:
    """Build the remote job search URL for a given keyword."""
    return SEARCH_TEMPLATE.format(keyword=quote_plus(keyword))


async def search_remote_jobs(*, headless: bool = False) -> dict[str, str]:
    """Navigate to each keyword search URL and collect results.

    Returns:
        dict mapping keyword -> verified search URL
    """
    results: dict[str, str] = {}

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=headless)
        page = await browser.new_page()

        for keyword in KEYWORDS:
            url = build_search_url(keyword)
            await page.goto(url, wait_until="domcontentloaded")
            await page.wait_for_timeout(1500)

            # Try to extract result count from page text
            try:
                body_text = await page.inner_text("body")
                match = re.search(r"(\d+)\s+Results?\s+for", body_text)
                count = match.group(1) if match else "?"
            except Exception:
                count = "?"

            results[keyword] = url
            print(f"[✓] {keyword}: {count} results — {url}")

        await browser.close()

    return results


def main() -> None:
    results = asyncio.run(search_remote_jobs())
    print("\n--- Remote Job Search Links ---")
    print("{")
    for keyword, url in results.items():
        print(f'    "{keyword}": "{url}",')
    print("}")


if __name__ == "__main__":
    main()
