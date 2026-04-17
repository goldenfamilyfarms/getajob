"""Job ID resolver and URL construction.

Provides build_job_url (positive integer + CompanyProfile → URL),
extract_job_id (URL → integer), and prompt_job_id (interactive input
with validation and config defaults).
"""

import re
from urllib.parse import urlparse

from autofill.companies import CompanyProfile


def build_job_url(job_id: int, profile: CompanyProfile) -> str:
    """Construct job URL from a positive integer ID and company profile.

    Raises ValueError if job_id is not a positive integer.
    """
    if job_id <= 0:
        raise ValueError(f"Job ID must be a positive integer, got {job_id}")
    return profile.base_url.format(job_id=job_id)


def extract_job_id(url: str) -> int | None:
    """Extract numeric job ID from a Greenhouse URL.

    Finds the last sequence of digits in the URL path.
    Returns None if no numeric ID is found.
    """
    parsed = urlparse(url)
    matches = re.findall(r"\d+", parsed.path)
    if not matches:
        return None
    return int(matches[-1])


def prompt_job_id(profile: CompanyProfile, default_url: str | None = None) -> str:
    """Interactive prompt for job ID.

    - Shows default_url if provided (from config), user can press Enter to accept
    - Validates input is a positive integer
    - Re-prompts on invalid input
    - Returns constructed URL using company profile
    """
    if default_url:
        extracted = extract_job_id(default_url)
        default_display = f" [{default_url}]" if extracted else ""
    else:
        extracted = None
        default_display = ""

    while True:
        raw = input(f"Enter job ID for {profile.display_name}{default_display}: ").strip()

        # Accept default on empty input when a valid default exists
        if not raw and extracted is not None:
            return default_url  # type: ignore[return-value]

        # Validate as positive integer
        try:
            job_id = int(raw)
        except ValueError:
            print(f"Invalid input '{raw}'. Please enter a positive integer job ID.")
            continue

        if job_id <= 0:
            print(f"Job ID must be a positive integer, got {job_id}.")
            continue

        return build_job_url(job_id, profile)
