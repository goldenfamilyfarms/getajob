"""Notion Sync workflow models.

The core sync models (NotionSyncState, NotionSyncQueue) are defined in
``automation_platform.core.models`` and shared across all workflows.

This module re-exports them for convenience and defines any
workflow-specific Pydantic schemas used by the sync engine.

Validates: Requirements 19.1, 19.4
"""

from __future__ import annotations

from automation_platform.core.models import NotionSyncQueue, NotionSyncState

__all__ = ["NotionSyncQueue", "NotionSyncState"]
