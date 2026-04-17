"""GitHub source adapter — ingests repo events from GitHub API.

Stub implementation that returns an empty list with appropriate logging.
Actual GitHub API integration will be added later.

Validates: Requirements 12.2, 12.4
"""

from __future__ import annotations

import logging
from typing import Any

from automation_platform.core.source_adapters.base import (
    ActivityModel,
    SourceAdapter,
)

logger = logging.getLogger("autoplatform.source_adapters.github")


class GitHubSourceAdapter(SourceAdapter):
    """Ingests repo events and PR activity from GitHub API."""

    @property
    def adapter_name(self) -> str:
        return "github"

    def ingest(
        self,
        config: dict[str, Any],
        date_filter: str | None = None,
    ) -> list[ActivityModel]:
        """Ingest GitHub events.

        Currently a stub — returns an empty list and logs a warning.
        """
        logger.warning(
            "GitHub adapter: no connection configured — returning empty result set"
        )
        return []
