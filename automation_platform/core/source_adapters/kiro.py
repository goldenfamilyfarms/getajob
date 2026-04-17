"""Kiro IDE source adapter — ingests coding activity from Kiro history.

Stub implementation that returns an empty list with appropriate logging.
Actual integration will be added later.

Validates: Requirements 12.2, 12.4
"""

from __future__ import annotations

import logging
from typing import Any

from automation_platform.core.source_adapters.base import (
    ActivityModel,
    SourceAdapter,
)

logger = logging.getLogger("autoplatform.source_adapters.kiro")


class KiroSourceAdapter(SourceAdapter):
    """Ingests coding activity entries from Kiro IDE history."""

    @property
    def adapter_name(self) -> str:
        return "kiro"

    def ingest(
        self,
        config: dict[str, Any],
        date_filter: str | None = None,
    ) -> list[ActivityModel]:
        """Ingest Kiro IDE coding activity.

        Currently a stub — returns an empty list and logs a warning.
        """
        logger.warning(
            "Kiro adapter: no connection configured — returning empty result set"
        )
        return []
