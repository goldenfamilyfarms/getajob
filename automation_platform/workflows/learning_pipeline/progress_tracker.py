"""Study unit progress state machine.

Enforces valid status transitions for study units and records each
transition as a StudyProgress entry in the database.

Valid transitions:
    unread → in_progress
    in_progress → reviewed
    in_progress → skipped
    reviewed → mastered
    reviewed → revisit_later
    revisit_later → in_progress
    skipped → in_progress

Validates: Requirements 22.4, 22.5, 22.6
"""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from automation_platform.workflows.learning_pipeline.models import (
    StudyProgress,
    StudyUnit,
)

logger = logging.getLogger("autoplatform.learning_pipeline.progress_tracker")


# ---------------------------------------------------------------------------
# Valid transition map
# ---------------------------------------------------------------------------

VALID_TRANSITIONS: dict[str, set[str]] = {
    "unread": {"in_progress"},
    "in_progress": {"reviewed", "skipped"},
    "reviewed": {"mastered", "revisit_later"},
    "revisit_later": {"in_progress"},
    "skipped": {"in_progress"},
    "mastered": set(),  # terminal state
}


class InvalidTransitionError(Exception):
    """Raised when an invalid study unit status transition is attempted."""


def transition(
    session: Session,
    study_unit: StudyUnit,
    new_status: str,
) -> StudyProgress:
    """Transition a study unit to a new status.

    Validates the transition against the allowed state machine, updates
    the unit's ``progress_status``, and records a :class:`StudyProgress`
    entry with the previous and new status.

    Parameters
    ----------
    session:
        Active SQLAlchemy session.
    study_unit:
        The study unit to transition.
    new_status:
        The target status.

    Returns
    -------
    StudyProgress
        The recorded progress entry.

    Raises
    ------
    InvalidTransitionError
        If the transition is not valid per the state machine.
    """
    current = study_unit.progress_status
    allowed = VALID_TRANSITIONS.get(current, set())

    if new_status not in allowed:
        logger.warning(
            "Invalid transition for StudyUnit id=%s: %s → %s (allowed: %s)",
            study_unit.id,
            current,
            new_status,
            allowed or "none",
        )
        raise InvalidTransitionError(
            f"Cannot transition from '{current}' to '{new_status}'. "
            f"Allowed transitions from '{current}': {sorted(allowed) or 'none (terminal state)'}."
        )

    old_status = current
    study_unit.progress_status = new_status

    progress = StudyProgress(
        study_unit_id=study_unit.id,
        from_status=old_status,
        to_status=new_status,
    )
    session.add(progress)
    session.flush()

    logger.info(
        "StudyUnit id=%s transitioned: %s → %s",
        study_unit.id,
        old_status,
        new_status,
    )
    return progress
