"""Status-to-stage mapper for cross-pipeline integration.

Maps autofill_pw processing statuses to job_search_os pipeline stages.
Pure function with no external dependencies.
"""

from __future__ import annotations

STATUS_TO_STAGE: dict[str, str] = {
    "direct_apply_completed": "applied",
    "direct_apply_failed": "saved",
    "sign_in_required": "saved",
    "account_creation_required": "saved",
    "no_apply_button": "saved",
    "timeout": "saved",
    "pending": "saved",
    "unknown": "saved",
}


def map_status_to_stage(processing_status: str) -> str:
    """Return the pipeline stage for a given processing status.

    Defaults to ``"saved"`` for unrecognized statuses.
    """
    return STATUS_TO_STAGE.get(processing_status, "saved")
