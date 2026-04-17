"""Pipeline stage state machine for job search.

Enforces valid pipeline stage transitions for jobs and records each
transition with a timestamp.

Valid transitions:
    saved → shortlisted
    shortlisted → applied
    applied → recruiter_contact
    applied → rejected
    recruiter_contact → interview_scheduled
    recruiter_contact → rejected
    interview_scheduled → interviewing
    interviewing → rejected
    interviewing → offer
    offer → declined
    offer → archived
    rejected → archived
    declined → archived
    saved → archived
    shortlisted → archived

Validates: Requirements 23.2, 23.6, 23.7
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from automation_platform.core.models import AuditLog
from automation_platform.workflows.linkedin.models import Job

logger = logging.getLogger("autoplatform.job_search_os.pipeline_tracker")


# ---------------------------------------------------------------------------
# Valid transition map
# ---------------------------------------------------------------------------

VALID_TRANSITIONS: dict[str, set[str]] = {
    "saved": {"shortlisted", "archived"},
    "shortlisted": {"applied", "archived"},
    "applied": {"recruiter_contact", "rejected"},
    "recruiter_contact": {"interview_scheduled", "rejected"},
    "interview_scheduled": {"interviewing"},
    "interviewing": {"rejected", "offer"},
    "offer": {"declined", "archived"},
    "rejected": {"archived"},
    "declined": {"archived"},
    "archived": set(),  # terminal state
}


class InvalidStageTransitionError(Exception):
    """Raised when an invalid pipeline stage transition is attempted."""


def transition(
    session: Session,
    job: Job,
    new_stage: str,
) -> None:
    """Transition a job to a new pipeline stage.

    Validates the transition against the allowed state machine, updates
    the job's ``pipeline_stage``, and records an AuditLog entry with
    the previous and new stage.

    Parameters
    ----------
    session:
        Active SQLAlchemy session.
    job:
        The job record to transition.
    new_stage:
        The target pipeline stage.

    Raises
    ------
    InvalidStageTransitionError
        If the transition is not valid per the state machine.
    """
    current = job.pipeline_stage
    allowed = VALID_TRANSITIONS.get(current, set())

    if new_stage not in allowed:
        logger.warning(
            "Invalid stage transition for Job id=%s: %s → %s (allowed: %s)",
            job.id,
            current,
            new_stage,
            allowed or "none",
        )
        raise InvalidStageTransitionError(
            f"Cannot transition from '{current}' to '{new_stage}'. "
            f"Allowed transitions from '{current}': {sorted(allowed) or 'none (terminal state)'}."
        )

    old_stage = current
    job.pipeline_stage = new_stage

    # Record transition in audit log
    audit = AuditLog(
        workflow_name="job_search_os",
        action_type="pipeline_stage_transition",
        target_entity=f"job:{job.id}",
        outcome="SUCCESS",
        pipeline_stage=new_stage,
        source_inputs=[f"from:{old_stage}", f"to:{new_stage}"],
    )
    session.add(audit)
    session.flush()

    logger.info(
        "Job id=%s transitioned: %s → %s",
        job.id,
        old_stage,
        new_stage,
    )
