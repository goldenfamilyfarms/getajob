"""Job queue loader for the autofill_pw package.

Reads job entries from a JSON file (default: data/job_urls.json), constructs
LinkedIn Easy Apply URLs, and optionally filters by the isEasy flag.
"""

from __future__ import annotations

import datetime
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

LINKEDIN_JOB_URL_TEMPLATE = "https://www.linkedin.com/jobs/view/{id}/"


@dataclass
class JobEntry:
    """A single job from data/job_urls.json."""

    id: str
    title: str
    is_easy: bool
    url: str  # Constructed: https://www.linkedin.com/jobs/view/{id}/


def load_job_queue(
    path: Path = Path("data/job_urls.json"),
    easy_only: bool = False,
) -> list[JobEntry]:
    """Read and parse job entries, construct URLs, optionally filter by isEasy.

    Returns a list of JobEntry instances. Exits with a descriptive error on
    missing file, invalid JSON, or empty queue after filtering.
    """
    if not path.exists():
        sys.exit(f"Job queue error: file not found — {path}")

    try:
        text = path.read_text(encoding="utf-8")
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        sys.exit(f"Job queue error ({path}): failed to parse — {exc}")

    if not isinstance(raw, list):
        sys.exit(
            f"Job queue error ({path}): expected a JSON array, got {type(raw).__name__}"
        )

    entries: list[JobEntry] = []
    for item in raw:
        entry = JobEntry(
            id=str(item["id"]),
            title=str(item.get("title", "")),
            is_easy=bool(item.get("isEasy", False)),
            url=LINKEDIN_JOB_URL_TEMPLATE.format(id=item["id"]),
        )
        entries.append(entry)

    if easy_only:
        entries = [e for e in entries if e.is_easy]

    if not entries:
        sys.exit(
            f"Job queue error ({path}): no jobs matched filter criteria"
        )

    return entries


# ---------------------------------------------------------------------------
# Live job discovery data models (LinkedIn Job Discovery feature)
# ---------------------------------------------------------------------------

VALID_JOB_STATUSES = (
    "pending",
    "direct_apply_completed",
    "direct_apply_failed",
    "sign_in_required",
    "account_creation_required",
    "unknown",
    "no_apply_button",
    "timeout",
)


@dataclass
class ScrapedJobCard:
    """Raw job card data extracted from a LinkedIn search results page."""

    job_id: str
    title: str
    company: str
    location: str
    apply_type: str  # "easy_apply" or "external"
    linkedin_url: str  # https://www.linkedin.com/jobs/view/{job_id}/


@dataclass
class LiveJobEntry:
    """A job discovered from live LinkedIn search."""

    id: str
    title: str
    company: str
    location: str
    apply_type: str  # "easy_apply" or "external"
    linkedin_url: str
    external_url: str  # Populated after URL resolution
    status: str  # One of VALID_JOB_STATUSES


def build_live_queue(
    scraped_cards: list[ScrapedJobCard],
    *,
    easy_only: bool = False,
    external_only: bool = False,
) -> list[LiveJobEntry]:
    """Convert scraped cards to LiveJobEntry list with optional filtering.

    Applies ``easy_only`` (keep only ``apply_type == "easy_apply"``) and
    ``external_only`` (keep only ``apply_type == "external"``) filters.
    Exits with a descriptive error if the queue is empty after filtering.
    """
    cards: list[ScrapedJobCard] = list(scraped_cards)

    if easy_only:
        cards = [c for c in cards if c.apply_type == "easy_apply"]

    if external_only:
        cards = [c for c in cards if c.apply_type == "external"]

    if not cards:
        sys.exit("Job queue error: no jobs matched filter criteria")

    return [
        LiveJobEntry(
            id=card.job_id,
            title=card.title,
            company=card.company,
            location=card.location,
            apply_type=card.apply_type,
            linkedin_url=card.linkedin_url,
            external_url="",
            status="pending",
        )
        for card in cards
    ]


def export_queue_summary(
    queue: list[LiveJobEntry],
    search_url: str,
    path: Path,
) -> None:
    """Write queue state as JSON for persistence/debugging.

    The output includes the search URL, a UTC timestamp, the total number of
    discovered jobs, the full job list, and a summary with counts per status.
    """
    summary: dict[str, int] = {status: 0 for status in VALID_JOB_STATUSES}
    for entry in queue:
        if entry.status in summary:
            summary[entry.status] += 1

    data = {
        "search_url": search_url,
        "scraped_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "total_discovered": len(queue),
        "jobs": [asdict(entry) for entry in queue],
        "summary": summary,
    }

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
