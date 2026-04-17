"""Git source adapter — ingests repo events from local git log.

Stub implementation that returns an empty list with appropriate logging.
Actual git log parsing integration will be added later.

Validates: Requirements 12.2, 12.4
"""

from __future__ import annotations

import logging
from typing import Any

from automation_platform.core.source_adapters.base import (
    ActivityModel,
    SourceAdapter,
)

logger = logging.getLogger("autoplatform.source_adapters.git")


class GitSourceAdapter(SourceAdapter):
    """Ingests repo events from local git log."""

    @property
    def adapter_name(self) -> str:
        return "git"

    def ingest(
        self,
        config: dict[str, Any],
        date_filter: str | None = None,
    ) -> list[ActivityModel]:
        """Ingest git log events.

        Currently a stub — returns an empty list and logs a warning.
        """
        logger.warning(
            "Git adapter: no connection configured — returning empty result set"
        )
        return []
