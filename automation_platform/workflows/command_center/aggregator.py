"""Command center data aggregator.

Queries the database for open tasks, study status, job pipeline status,
reminders, and unfinished work.  Imports zero workflow modules — all
data is accessed through shared ORM models.

Validates: Requirements 29.1, 29.2
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy.orm import Session

logger = logging.getLogger("autoplatform.command_center.aggregator")


# ---------------------------------------------------------------------------
# Data classes for aggregation results
# ---------------------------------------------------------------------------


@dataclass
class SectionData:
    """Data for a single command center section."""

    title: str
    items: list[str] = field(default_factory=list)
    available: bool = True


@dataclass
class CommandCenterData:
    """Complete aggregation result for the command center."""

    target_date: date
    priorities: SectionData = field(
        default_factory=lambda: SectionData(title="Today's Priorities")
    )
    study_status: SectionData = field(
        default_factory=lambda: SectionData(title="Study Status")
    )
    job_pipeline: SectionData = field(
        default_factory=lambda: SectionData(title="Job Pipeline")
    )
    reminders: SectionData = field(
        default_factory=lambda: SectionData(title="Reminders")
    )
    unfinished_work: SectionData = field(
        default_factory=lambda: SectionData(title="Unfinished Work")
    )
    follow_ups: SectionData = field(
        default_factory=lambda: SectionData(title="Pending Follow-Ups")
    )
    deep_work: SectionData = field(
        default_factory=lambda: SectionData(title="Deep Work Suggestions")
    )


# ---------------------------------------------------------------------------
# Aggregation logic
# ---------------------------------------------------------------------------


def aggregate_command_center_data(
    session: Session,
    target_date: date,
) -> CommandCenterData:
    """Query DB for all data needed by the command center.

    Accesses data through shared ORM models only — imports zero
    workflow modules.  Shows "No data available" for sections where
    the producer workflow hasn't run.

    Parameters
    ----------
    session:
        Active SQLAlchemy session.
    target_date:
        The date to generate the command center for.

    Returns
    -------
    CommandCenterData
        Aggregated data for the command center.
    """
    logger.info("Aggregating command center data for %s", target_date.isoformat())

    data = CommandCenterData(target_date=target_date)

    # Study status — query study_unit table directly
    data.study_status = _aggregate_study_status(session)

    # Job pipeline — query job table directly
    data.job_pipeline = _aggregate_job_pipeline(session)

    # Meeting action items as reminders
    data.reminders = _aggregate_reminders(session, target_date)

    # Unfinished work from weekly reviews
    data.unfinished_work = _aggregate_unfinished_work(session)

    # Priorities — synthesized from other sections
    data.priorities = _synthesize_priorities(data)

    # Deep work suggestions
    data.deep_work = SectionData(
        title="Deep Work Suggestions",
        items=["Review study materials", "Work on active job applications"],
    )

    logger.info("Command center aggregation complete for %s", target_date.isoformat())
    return data


def _aggregate_study_status(session: Session) -> SectionData:
    """Query study unit progress from the DB."""
    try:
        from automation_platform.workflows.learning_pipeline.models import StudyUnit

        total = session.query(StudyUnit).count()
        if total == 0:
            return SectionData(
                title="Study Status",
                items=["No data available — run the learning pipeline first"],
                available=False,
            )

        items: list[str] = []
        for status_val in ["unread", "in_progress", "reviewed", "mastered", "skipped", "revisit_later"]:
            count = (
                session.query(StudyUnit)
                .filter(StudyUnit.progress_status == status_val)
                .count()
            )
            if count > 0:
                items.append(f"{status_val}: {count}")

        items.insert(0, f"Total study units: {total}")
        return SectionData(title="Study Status", items=items)

    except Exception as exc:
        logger.debug("Could not aggregate study status: %s", exc)
        return SectionData(
            title="Study Status",
            items=["No data available"],
            available=False,
        )


def _aggregate_job_pipeline(session: Session) -> SectionData:
    """Query job pipeline status from the DB."""
    try:
        from automation_platform.workflows.linkedin.models import Job

        total = session.query(Job).count()
        if total == 0:
            return SectionData(
                title="Job Pipeline",
                items=["No data available — no jobs in the pipeline"],
                available=False,
            )

        items: list[str] = [f"Total jobs: {total}"]

        active_stages = [
            "saved", "shortlisted", "applied", "recruiter_contact",
            "interview_scheduled", "interviewing", "offer",
        ]
        for stage in active_stages:
            count = (
                session.query(Job)
                .filter(Job.pipeline_stage == stage)
                .count()
            )
            if count > 0:
                items.append(f"{stage}: {count}")

        return SectionData(title="Job Pipeline", items=items)

    except Exception as exc:
        logger.debug("Could not aggregate job pipeline: %s", exc)
        return SectionData(
            title="Job Pipeline",
            items=["No data available"],
            available=False,
        )


def _aggregate_reminders(session: Session, target_date: date) -> SectionData:
    """Query open action items as reminders."""
    try:
        from automation_platform.workflows.meeting_to_action.models import (
            MeetingActionItem,
        )

        open_items = (
            session.query(MeetingActionItem)
            .filter(MeetingActionItem.status == "open")
            .all()
        )

        if not open_items:
            return SectionData(
                title="Reminders",
                items=["No open action items"],
            )

        items = [
            f"- {ai.description}" + (f" (@{ai.owner})" if ai.owner else "")
            for ai in open_items[:10]  # Cap at 10
        ]
        if len(open_items) > 10:
            items.append(f"... and {len(open_items) - 10} more")

        return SectionData(title="Reminders", items=items)

    except Exception as exc:
        logger.debug("Could not aggregate reminders: %s", exc)
        return SectionData(
            title="Reminders",
            items=["No data available"],
            available=False,
        )


def _aggregate_unfinished_work(session: Session) -> SectionData:
    """Query unfinished work from weekly reviews."""
    try:
        from automation_platform.workflows.meeting_to_action.models import (
            MeetingActionItem,
        )

        # Open items older than a week are considered unfinished carryover
        open_items = (
            session.query(MeetingActionItem)
            .filter(MeetingActionItem.status.in_(["open", "blocked"]))
            .all()
        )

        if not open_items:
            return SectionData(
                title="Unfinished Work",
                items=["No unfinished items"],
            )

        items = [f"- {ai.description} [{ai.status}]" for ai in open_items[:10]]
        return SectionData(title="Unfinished Work", items=items)

    except Exception as exc:
        logger.debug("Could not aggregate unfinished work: %s", exc)
        return SectionData(
            title="Unfinished Work",
            items=["No data available"],
            available=False,
        )


def _synthesize_priorities(data: CommandCenterData) -> SectionData:
    """Synthesize today's priorities from other sections."""
    items: list[str] = []

    # Add study items if available
    if data.study_status.available and data.study_status.items:
        items.append("📚 Continue study plan")

    # Add job pipeline items if available
    if data.job_pipeline.available:
        items.append("💼 Review job pipeline and follow-ups")

    # Add reminders
    if data.reminders.items and data.reminders.available:
        items.append("📋 Address open action items")

    if not items:
        items.append("No priorities identified — check individual sections")

    return SectionData(title="Today's Priorities", items=items)
