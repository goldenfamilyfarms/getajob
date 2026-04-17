"""Activity normalization for the Daily Synthesis workflow.

Deduplicates and clusters ingested activities using the shared
:class:`Summarizer`.

Validates: Requirements 20.2, 20.7
"""

from __future__ import annotations

import logging

from automation_platform.core.source_adapters.base import ActivityModel
from automation_platform.core.summarizer import Summarizer

logger = logging.getLogger("autoplatform.daily_synthesis.normalizer")


# ---------------------------------------------------------------------------
# NormalizationResult
# ---------------------------------------------------------------------------


class NormalizationResult:
    """Outcome of the normalization step.

    Attributes
    ----------
    deduplicated:
        Activities after deduplication.
    clusters:
        Activities grouped by topic/project.
    duplicates_removed:
        Number of duplicate entries removed.
    """

    def __init__(self) -> None:
        self.deduplicated: list[ActivityModel] = []
        self.clusters: dict[str, list[ActivityModel]] = {}
        self.duplicates_removed: int = 0


# ---------------------------------------------------------------------------
# Normalizer
# ---------------------------------------------------------------------------


def normalize_activities(
    activities: list[ActivityModel],
    summarizer: Summarizer | None = None,
) -> NormalizationResult:
    """Deduplicate and cluster activities.

    Parameters
    ----------
    activities:
        Raw ingested activities (may contain duplicates).
    summarizer:
        Optional :class:`Summarizer` instance.  A default is created
        if not provided.

    Returns
    -------
    NormalizationResult
        Deduplicated activities and topic clusters.
    """
    summarizer = summarizer or Summarizer()
    result = NormalizationResult()

    # Deduplicate by content hash — Req 20.7
    result.deduplicated = summarizer.deduplicate(activities)
    result.duplicates_removed = len(activities) - len(result.deduplicated)

    # Cluster by topic/project — Req 20.7
    result.clusters = summarizer.cluster_by_topic(result.deduplicated)

    logger.info(
        "Normalization complete: %d → %d activities (%d duplicates), %d clusters",
        len(activities),
        len(result.deduplicated),
        result.duplicates_removed,
        len(result.clusters),
    )

    return result
