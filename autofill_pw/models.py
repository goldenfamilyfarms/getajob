"""Re-exports from the shared models layer. Backward-compatible."""

from automation_platform.core.shared_models import (
    VALID_STATUSES,
    FieldDescriptor,
    FillResult,
    FillReport,
    BatchSummary,
    FillAction,
)

__all__ = [
    "VALID_STATUSES",
    "FieldDescriptor",
    "FillResult",
    "FillReport",
    "BatchSummary",
    "FillAction",
]
