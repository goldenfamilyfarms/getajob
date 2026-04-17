"""GitLab source adapter — ingests MR/PR events from GitLab API.

Stub implementation that returns an empty list with appropriate logging.
Actual GitLab API integration will be added later.

Validates: Requirements 12.2, 12.4
"""

from __future__ import annotations

import logging
from typing import Any

from automation_platform.core.source_adapters.base import (
    ActivityModel,
    SourceAdapter,
)

logger = logging.getLogger("autoplatform.source_adapters.gitlab")


class GitLabSourceAdapter(SourceAdapter):
    """Ingests MR/PR events and repo activity from GitLab API."""

    @property
    def adapter_name(self) -> str:
        return "gitlab"

    def ingest(
        self,
        config: dict[str, Any],
        date_filter: str | None = None,
    ) -> list[ActivityModel]:
        """Ingest GitLab events.

        Currently a stub — returns an empty list and logs a warning.
        """
        logger.warning(
            "GitLab adapter: no connection configured — returning empty result set"
        )
        return []
