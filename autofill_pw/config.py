"""Re-exports from the shared models layer. Backward-compatible."""

from automation_platform.core.shared_models import (
    ApplicantConfig,
    REQUIRED_FIELDS,
    load_config,
    serialize_config,
    deserialize_config,
    update_config_custom_answer,
)

__all__ = [
    "ApplicantConfig",
    "REQUIRED_FIELDS",
    "load_config",
    "serialize_config",
    "deserialize_config",
    "update_config_custom_answer",
]
