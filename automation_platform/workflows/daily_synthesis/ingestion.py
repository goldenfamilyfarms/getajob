"""Source adapter orchestration for the Daily Synthesis workflow.

Calls each configured :class:`SourceAdapter` with a date filter, collects
:class:`ActivityModel` entries, and handles adapter failures gracefully
(log + continue, never abort the workflow).

Validates: Requirements 20.1, 20.6
"""

from __future__ import annotations

import logging
from typing import Any

from automation_platform.core.source_adapters.base import ActivityModel, SourceAdapter
from automation_platform.core.source_adapters.chatgpt import ChatGPTSourceAdapter
from automation_platform.core.source_adapters.git import GitSourceAdapter
from automation_platform.core.source_adapters.github import GitHubSourceAdapter
from automation_platform.core.source_adapters.gitlab import GitLabSourceAdapter
from automation_platform.core.source_adapters.jira import JiraSourceAdapter
from automation_platform.core.source_adapters.kiro import KiroSourceAdapter

logger = logging.getLogger("autoplatform.daily_synthesis.ingestion")


# ---------------------------------------------------------------------------
# Default adapter registry
# ---------------------------------------------------------------------------

_DEFAULT_ADAPTERS: list[type[SourceAdapter]] = [
    ChatGPTSourceAdapter,
    KiroSourceAdapter,
    GitSourceAdapter,
    GitLabSourceAdapter,
    GitHubSourceAdapter,
    JiraSourceAdapter,
]


# ---------------------------------------------------------------------------
# IngestionResult
# ---------------------------------------------------------------------------


class IngestionResult:
    """Outcome of the ingestion step.

    Attributes
    ----------
    activities:
        All successfully ingested activity entries.
    adapters_used:
        Names of adapters that returned results (even if empty).
    adapters_failed:
        Names of adapters that raised exceptions.
    """

    def __init__(self) -> None:
        self.activities: list[ActivityModel] = []
        self.adapters_used: list[str] = []
        self.adapters_failed: list[str] = []


# ---------------------------------------------------------------------------
# Ingestion orchestrator
# ---------------------------------------------------------------------------


def ingest_activities(
    date_filter: str,
    adapter_configs: dict[str, dict[str, Any]] | None = None,
    adapters: list[SourceAdapter] | None = None,
) -> IngestionResult:
    """Orchestrate source adapter calls and collect activities.

    Each adapter is called independently.  If an adapter raises an
    exception, the failure is logged and the adapter is recorded in
    ``adapters_failed`` — the workflow continues with remaining sources.

    Parameters
    ----------
    date_filter:
        ISO-8601 date string (``YYYY-MM-DD``) passed to each adapter.
    adapter_configs:
        Optional per-adapter configuration dicts keyed by adapter name.
        Defaults to empty dicts for all adapters.
    adapters:
        Optional list of pre-instantiated adapters.  When ``None``,
        the default adapter set is instantiated.

    Returns
    -------
    IngestionResult
        Collected activities plus adapter success/failure metadata.
    """
    adapter_configs = adapter_configs or {}

    if adapters is None:
        adapters = [cls() for cls in _DEFAULT_ADAPTERS]

    result = IngestionResult()

    for adapter in adapters:
        name = adapter.adapter_name
        config = adapter_configs.get(name, {})

        try:
            activities = adapter.ingest(config=config, date_filter=date_filter)
            result.activities.extend(activities)
            result.adapters_used.append(name)

            logger.info(
                "Adapter '%s' returned %d activities", name, len(activities)
            )

        except Exception:
            logger.exception(
                "Adapter '%s' failed — continuing with remaining sources", name
            )
            result.adapters_failed.append(name)

    logger.info(
        "Ingestion complete: %d activities from %d adapters (%d failed)",
        len(result.activities),
        len(result.adapters_used),
        len(result.adapters_failed),
    )

    return result
