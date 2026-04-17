"""Re-exports from the shared field matcher. Backward-compatible."""

from automation_platform.core.field_matcher import (
    STANDARD_FIELD_MAP,
    match_standard_field,
    resolve_custom_answer,
    match_field,
)

__all__ = [
    "STANDARD_FIELD_MAP",
    "match_standard_field",
    "resolve_custom_answer",
    "match_field",
]
