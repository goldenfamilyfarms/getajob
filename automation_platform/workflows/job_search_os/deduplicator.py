"""Job deduplication logic.

Deduplicates jobs by (company_normalized, role_normalized, url_domain)
and links records to LinkedIn Workflow results by matching job URL.

Validates: Requirements 23.3
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from automation_platform.workflows.linkedin.models import Job

logger = logging.getLogger("autoplatform.job_search_os.deduplicator")


# ---------------------------------------------------------------------------
# Normalization helpers
# ---------------------------------------------------------------------------


def _normalize_company(name: str) -> str:
    """Normalize a company name for dedup comparison.

    Lowercases, strips whitespace, removes common suffixes (Inc, LLC, etc.),
    and collapses multiple spaces.
    """
    normalized = name.lower().strip()
    # Remove common corporate suffixes
    for suffix in [
        ", inc.", ", inc", " inc.", " inc",
        ", llc", " llc",
        ", ltd.", ", ltd", " ltd.", " ltd",
        ", corp.", ", corp", " corp.", " corp",
        ", co.", ", co", " co.", " co",
    ]:
        if normalized.endswith(suffix):
            normalized = normalized[: -len(suffix)]
    return re.sub(r"\s+", " ", normalized).strip()


def _normalize_role(title: str) -> str:
    """Normalize a role title for dedup comparison.

    Lowercases, strips whitespace, removes level indicators (Sr., Jr., etc.),
    and collapses multiple spaces.
    """
    normalized = title.lower().strip()
    # Remove common level prefixes
    for prefix in ["sr. ", "sr ", "senior ", "jr. ", "jr ", "junior ", "lead ", "staff ", "principal "]:
        if normalized.startswith(prefix):
            normalized = normalized[len(prefix):]
    return re.sub(r"\s+", " ", normalized).strip()


def _extract_domain(url: str) -> str:
    """Extract the domain from a URL for dedup comparison."""
    try:
        parsed = urlparse(url)
        domain = parsed.netloc or parsed.path
        # Remove www. prefix
        if domain.startswith("www."):
            domain = domain[4:]
        return domain.lower()
    except Exception:
        return url.lower()


@dataclass
class DedupKey:
    """Composite deduplication key for a job."""

    company_normalized: str
    role_normalized: str
    url_domain: str


def make_dedup_key(job: Job) -> DedupKey:
    """Create a dedup key from a Job record."""
    return DedupKey(
        company_normalized=_normalize_company(job.company),
        role_normalized=_normalize_role(job.role),
        url_domain=_extract_domain(job.job_url),
    )


def deduplicate_jobs(
    session: Session,
    jobs: list[Job],
) -> list[Job]:
    """Deduplicate a list of jobs by composite key.

    For each group of duplicates, keeps the earliest-discovered job
    and logs the duplicates.

    Parameters
    ----------
    session:
        Active SQLAlchemy session (unused currently but available for
        future linking logic).
    jobs:
        List of Job records to deduplicate.

    Returns
    -------
    list[Job]
        Deduplicated list of jobs (one per unique dedup key).
    """
    seen: dict[tuple[str, str, str], Job] = {}
    duplicates: list[Job] = []

    for job in jobs:
        key = make_dedup_key(job)
        key_tuple = (key.company_normalized, key.role_normalized, key.url_domain)

        if key_tuple in seen:
            duplicates.append(job)
            logger.debug(
                "Duplicate detected: Job id=%s matches id=%s (key=%s)",
                job.id,
                seen[key_tuple].id,
                key_tuple,
            )
        else:
            seen[key_tuple] = job

    if duplicates:
        logger.info(
            "Deduplication: %d input → %d unique, %d duplicates removed",
            len(jobs),
            len(seen),
            len(duplicates),
        )

    return list(seen.values())


def link_to_linkedin_results(
    session: Session,
    jobs: list[Job],
) -> int:
    """Link job records to LinkedIn Workflow application results by URL.

    Finds existing Job records in the DB that match by ``job_url`` and
    returns the count of linked records.

    Parameters
    ----------
    session:
        Active SQLAlchemy session.
    jobs:
        Jobs to attempt linking.

    Returns
    -------
    int
        Number of jobs successfully linked to existing LinkedIn results.
    """
    linked = 0
    for job in jobs:
        existing = (
            session.query(Job)
            .filter(Job.job_url == job.job_url, Job.id != job.id)
            .first()
        )
        if existing:
            logger.debug(
                "Job id=%s linked to existing LinkedIn result id=%s via URL",
                job.id,
                existing.id,
            )
            linked += 1

    if linked:
        logger.info("Linked %d jobs to existing LinkedIn results", linked)

    return linked
