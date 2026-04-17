"""Pluggable source ingestion adapters for the automation platform.

Provides :class:`SourceAdapter` (abstract base), :class:`ActivityModel`
(common data model), :class:`ActivityType` (activity classification enum),
and concrete adapter stubs for each supported source.

Validates: Requirements 12.1, 12.2, 12.3, 12.4
"""

from automation_platform.core.source_adapters.base import (
    ActivityModel,
    ActivityType,
    SourceAdapter,
)

__all__ = [
    "ActivityModel",
    "ActivityType",
    "SourceAdapter",
]
