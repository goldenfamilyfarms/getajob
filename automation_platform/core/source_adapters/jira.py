"""Jira source adapter — ingests activity from Jira API.

Stub implementation that returns an empty list with appropriate logging.
Actual Jira API integration will be added later.

Validates: Requirements 12.2, 12.4
"""

from __future__ import annotations

import logging
from typing import Any

from automation_platform.core.source_adapters.base import (
    ActivityModel,
    SourceAdapter,
)

logger = logging.getLogger("autoplatform.source_adapters.jira")


class JiraSourceAdapter(SourceAdapter):
    """Ingests activity entries from Jira API."""

    @property
    def adapter_name(self) -> str:
        return "jira"

    def ingest(
        self,
        config: dict[str, Any],
        date_filter: str | None = None,
    ) -> list[ActivityModel]:
        """Ingest Jira activity.

        Currently a stub — returns an empty list and logs a warning.
        """
        logger.warning(
            "Jira adapter: no connection configured — returning empty result set"
        )
        return []
