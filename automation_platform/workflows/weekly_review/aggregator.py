"""Weekly review data aggregator.

Queries the database for daily summaries, meeting notes, and other
workflow outputs for a target week, then groups them by theme/project.

Consumes data from producer workflows through the DB only — imports
zero workflow modules.

Validates: Requirements 24.1, 24.2
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy.orm import Session

from automation_platform.workflows.daily_synthesis.models import (
    DailySummaryRun,
    NormalizedActivity,
)
from automation_platform.workflows.meeting_to_action.models import (
    Meeting,
    MeetingActionItem,
)

logger = logging.getLogger("autoplatform.weekly_review.aggregator")


# ---------------------------------------------------------------------------
# Data classes for aggregation results
# ---------------------------------------------------------------------------


@dataclass
class WeeklyActivityGroup:
    """Activities grouped by theme/project for a week."""

    project: str
    activities: list[dict[str, str]] = field(default_factory=list)


@dataclass
class WeeklyAggregation:
    """Complete aggregation result for a target week."""

    target_week: str
    week_start: date
    week_end: date
    daily_summaries: list[DailySummaryRun] = field(default_factory=list)
    activities_by_project: dict[str, list[dict[str, str]]] = field(
        default_factory=dict
    )
    meetings: list[Meeting] = field(default_factory=list)
    action_items: list[MeetingActionItem] = field(default_factory=list)
    wins: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    carryover: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Week date helpers
# ---------------------------------------------------------------------------


def parse_iso_week(week_str: str) -> tuple[date, date]:
    """Parse an ISO week string (e.g. '2024-W15') into (start, end) dates.

    Parameters
    ----------
    week_str:
        ISO week string in ``YYYY-Www`` format.

    Returns
    -------
    tuple[date, date]
        Monday and Sunday of the target week.
    """
    # Parse "2024-W15" format
    parts = week_str.split("-W")
    if len(parts) != 2:
        raise ValueError(
            f"Invalid ISO week format: '{week_str}'. Expected 'YYYY-Www'."
        )
    year = int(parts[0])
    week = int(parts[1])
    # Monday of the ISO week
    monday = date.fromisocalendar(year, week, 1)
    sunday = monday + timedelta(days=6)
    return monday, sunday


def current_iso_week() -> str:
    """Return the current ISO week string (e.g. '2024-W15')."""
    today = date.today()
    year, week, _ = today.isocalendar()
    return f"{year}-W{week:02d}"


# ---------------------------------------------------------------------------
# Aggregation logic
# ---------------------------------------------------------------------------


def aggregate_week_data(
    session: Session,
    target_week: str,
) -> WeeklyAggregation:
    """Query DB for all relevant data for the target week.

    Gathers daily summaries, normalized activities, meeting records,
    and action items for the date range of the target week.  Groups
    activities by project/topic.

    Parameters
    ----------
    session:
        Active SQLAlchemy session.
    target_week:
        ISO week string (e.g. ``"2024-W15"``).

    Returns
    -------
    WeeklyAggregation
        Aggregated data for the target week.
    """
    week_start, week_end = parse_iso_week(target_week)

    logger.info(
        "Aggregating data for %s (%s to %s)",
        target_week,
        week_start.isoformat(),
        week_end.isoformat(),
    )

    # Query daily summary runs for the week
    daily_runs = (
        session.query(DailySummaryRun)
        .filter(
            DailySummaryRun.target_date >= week_start,
            DailySummaryRun.target_date <= week_end,
        )
        .order_by(DailySummaryRun.target_date)
        .all()
    )

    # Query normalized activities for those runs
    run_ids = [r.id for r in daily_runs]
    activities: list[NormalizedActivity] = []
    if run_ids:
        activities = (
            session.query(NormalizedActivity)
            .filter(NormalizedActivity.run_id.in_(run_ids))
            .order_by(NormalizedActivity.timestamp)
            .all()
        )

    # Group activities by project
    activities_by_project: dict[str, list[dict[str, str]]] = defaultdict(list)
    for act in activities:
        project_key = act.project.strip() or act.topic.strip() or "general"
        activities_by_project[project_key].append(
            {
                "source": act.source_adapter,
                "type": act.activity_type,
                "content": act.content,
                "timestamp": act.timestamp.isoformat(),
                "topic": act.topic,
            }
        )

    # Query meetings for the week
    meetings = (
        session.query(Meeting)
        .filter(
            Meeting.meeting_date >= week_start,
            Meeting.meeting_date <= week_end,
        )
        .order_by(Meeting.meeting_date)
        .all()
    )

    # Collect action items from meetings
    meeting_ids = [m.id for m in meetings]
    action_items: list[MeetingActionItem] = []
    if meeting_ids:
        action_items = (
            session.query(MeetingActionItem)
            .filter(MeetingActionItem.meeting_id.in_(meeting_ids))
            .all()
        )

    # Identify blockers from action items and meetings
    blockers = [
        ai.description
        for ai in action_items
        if ai.status == "blocked"
    ]

    # Identify carryover (open items from previous weeks' meetings)
    carryover_items = (
        session.query(MeetingActionItem)
        .join(Meeting)
        .filter(
            Meeting.meeting_date < week_start,
            MeetingActionItem.status == "open",
        )
        .all()
    )
    carryover = [
        f"{ci.description} (from {ci.meeting.title})"
        for ci in carryover_items
    ]

    aggregation = WeeklyAggregation(
        target_week=target_week,
        week_start=week_start,
        week_end=week_end,
        daily_summaries=daily_runs,
        activities_by_project=dict(activities_by_project),
        meetings=meetings,
        action_items=action_items,
        blockers=blockers,
        carryover=carryover,
    )

    logger.info(
        "Aggregated: %d daily runs, %d activities, %d meetings, "
        "%d action items, %d blockers, %d carryover",
        len(daily_runs),
        len(activities),
        len(meetings),
        len(action_items),
        len(blockers),
        len(carryover),
    )

    return aggregation
