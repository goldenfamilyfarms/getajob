"""Summary composition for the Daily Synthesis workflow.

Generates daily summary markdown, standup update, Jira-ready update,
and knowledge capture summary from normalized activities.

Validates: Requirements 20.3
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from automation_platform.core.source_adapters.base import ActivityModel
from automation_platform.core.summarizer import Summarizer

logger = logging.getLogger("autoplatform.daily_synthesis.composer")


# ---------------------------------------------------------------------------
# CompositionResult
# ---------------------------------------------------------------------------


@dataclass
class CompositionResult:
    """All generated summary artifacts from the composition step.

    Attributes
    ----------
    daily_summary:
        Full markdown daily summary.
    standup_update:
        Concise standup-ready update.
    jira_update:
        Jira-formatted update (plain text, suitable for comments).
    knowledge_capture:
        Knowledge capture summary highlighting learnings and decisions.
    """

    daily_summary: str = ""
    standup_update: str = ""
    jira_update: str = ""
    knowledge_capture: str = ""


# ---------------------------------------------------------------------------
# Composer
# ---------------------------------------------------------------------------


def compose_summaries(
    activities: list[ActivityModel],
    date: str,
    summarizer: Summarizer | None = None,
) -> CompositionResult:
    """Generate all summary artifacts from normalized activities.

    Parameters
    ----------
    activities:
        Deduplicated, normalized activity list.
    date:
        ISO-8601 date string for the summary header.
    summarizer:
        Optional :class:`Summarizer` instance.  A default is created
        if not provided.

    Returns
    -------
    CompositionResult
        All generated summary artifacts.
    """
    summarizer = summarizer or Summarizer()
    result = CompositionResult()

    # Daily summary markdown — Req 20.3
    result.daily_summary = summarizer.generate_daily_summary(activities, date)

    # Standup update — Req 20.3
    result.standup_update = summarizer.generate_standup(activities)

    # Jira-ready update — Req 20.3
    result.jira_update = _generate_jira_update(activities, date)

    # Knowledge capture summary — Req 20.3
    result.knowledge_capture = _generate_knowledge_capture(activities, date)

    logger.info(
        "Composition complete for %s: %d activities → 4 artifacts",
        date,
        len(activities),
    )

    return result


# ---------------------------------------------------------------------------
# Jira update generator
# ---------------------------------------------------------------------------


def _generate_jira_update(activities: list[ActivityModel], date: str) -> str:
    """Generate a Jira-formatted update from activities.

    Produces plain text suitable for Jira work log comments or ticket
    updates.  Groups by project when available.
    """
    if not activities:
        return f"Daily Update — {date}\n\nNo activities recorded.\n"

    lines: list[str] = [f"Daily Update — {date}\n"]

    # Group by project
    by_project: dict[str, list[ActivityModel]] = {}
    for activity in sorted(activities, key=lambda a: a.timestamp):
        key = activity.project or "General"
        by_project.setdefault(key, []).append(activity)

    for project, items in by_project.items():
        lines.append(f"\n[{project}]")
        for item in items:
            lines.append(f"  * {item.content}")

    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Knowledge capture generator
# ---------------------------------------------------------------------------


def _generate_knowledge_capture(
    activities: list[ActivityModel], date: str
) -> str:
    """Generate a knowledge capture summary highlighting learnings.

    Focuses on conversation entries and coding activities that likely
    contain learnings, decisions, or reusable knowledge.
    """
    if not activities:
        return f"# Knowledge Capture — {date}\n\n_No activities recorded._\n"

    lines: list[str] = [f"# Knowledge Capture — {date}\n"]

    # Filter for knowledge-rich activity types
    knowledge_items = [
        a
        for a in activities
        if a.activity_type.value in ("conversation_entry", "coding_activity")
    ]

    if not knowledge_items:
        lines.append("\n_No knowledge-rich activities identified._\n")
    else:
        lines.append("\n## Learnings & Decisions\n")
        for item in sorted(knowledge_items, key=lambda a: a.timestamp):
            topic_tag = f" ({item.topic})" if item.topic else ""
            lines.append(f"- {item.content}{topic_tag}")

    lines.append("")
    return "\n".join(lines)
