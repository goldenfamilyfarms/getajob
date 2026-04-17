"""ChatGPT source adapter — ingests conversation history exports.

Stub implementation that returns an empty list with appropriate logging.
Actual API / export parsing integration will be added later.

Validates: Requirements 12.2, 12.4
"""

from __future__ import annotations

import logging
from typing import Any

from automation_platform.core.source_adapters.base import (
    ActivityModel,
    SourceAdapter,
)

logger = logging.getLogger("autoplatform.source_adapters.chatgpt")


class ChatGPTSourceAdapter(SourceAdapter):
    """Ingests conversation entries from ChatGPT exports."""

    @property
    def adapter_name(self) -> str:
        return "chatgpt"

    def ingest(
        self,
        config: dict[str, Any],
        date_filter: str | None = None,
    ) -> list[ActivityModel]:
        """Ingest ChatGPT conversation entries.

        Currently a stub — returns an empty list and logs a warning.
        """
        logger.warning(
            "ChatGPT adapter: no connection configured — returning empty result set"
        )
        return []
