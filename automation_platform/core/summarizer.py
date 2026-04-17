"""Shared summarization utilities — dedup, cluster, markdown generation.

Provides :class:`Summarizer` — used by daily synthesis, weekly review,
and meeting-to-action workflows for consistent summary composition.

Validates: Requirements 11.1, 11.2, 11.3, 11.4, 11.5
"""

from __future__ import annotations

import logging
from collections import defaultdict
from typing import Any

from automation_platform.core.source_adapters.base import ActivityModel, ActivityType

logger = logging.getLogger("autoplatform.summarizer")


# ---------------------------------------------------------------------------
# Activity category classification — Req 11.3
# ---------------------------------------------------------------------------

_DISCUSSION_TYPES: frozenset[ActivityType] = frozenset(
    {ActivityType.CONVERSATION_ENTRY, ActivityType.JIRA_ACTIVITY}
)

_IMPLEMENTATION_TYPES: frozenset[ActivityType] = frozenset(
    {ActivityType.CODING_ACTIVITY, ActivityType.REPO_EVENT}
)

_PUBLICATION_TYPES: frozenset[ActivityType] = frozenset(
    {ActivityType.MR_PR_EVENT}
)


def _classify_activity(activity: ActivityModel) -> str:
    """Return a human-readable category for an activity type."""
    if activity.activity_type in _DISCUSSION_TYPES:
        return "Discussion"
    if activity.activity_type in _IMPLEMENTATION_TYPES:
        return "Implementation"
    if activity.activity_type in _PUBLICATION_TYPES:
        return "Publication"
    return "Other"


# ---------------------------------------------------------------------------
# Default section headings — Req 11.4
# ---------------------------------------------------------------------------

DEFAULT_DAILY_HEADINGS: dict[str, str] = {
    "title": "Daily Summary",
    "discussion": "💬 Discussion",
    "implementation": "🛠️ Implementation",
    "publication": "📤 Publication",
    "other": "📋 Other",
}

DEFAULT_STANDUP_HEADINGS: dict[str, str] = {
    "title": "Standup Update",
    "yesterday": "Yesterday",
    "today": "Today",
    "blockers": "Blockers",
}

DEFAULT_WEEKLY_HEADINGS: dict[str, str] = {
    "title": "Weekly Summary",
    "highlights": "Highlights",
    "details": "Daily Breakdown",
}


# ---------------------------------------------------------------------------
# Summarizer — Req 11.1–11.5
# ---------------------------------------------------------------------------


class Summarizer:
    """Deduplication, clustering, and markdown summary generation.

    All methods are stateless — they accept activity lists and return
    processed results.  Configuration is passed via constructor kwargs.

    Parameters
    ----------
    daily_headings:
        Override section headings for daily summaries.
    standup_headings:
        Override section headings for standup updates.
    weekly_headings:
        Override section headings for weekly summaries.
    """

    def __init__(
        self,
        *,
        daily_headings: dict[str, str] | None = None,
        standup_headings: dict[str, str] | None = None,
        weekly_headings: dict[str, str] | None = None,
    ) -> None:
        self._daily_headings = daily_headings or DEFAULT_DAILY_HEADINGS
        self._standup_headings = standup_headings or DEFAULT_STANDUP_HEADINGS
        self._weekly_headings = weekly_headings or DEFAULT_WEEKLY_HEADINGS

    # -- Deduplication — Req 11.1 -------------------------------------------

    def deduplicate(
        self, activities: list[ActivityModel]
    ) -> list[ActivityModel]:
        """Remove duplicate activities by content hash.

        Preserves the first occurrence of each unique ``dedup_hash``.

        Parameters
        ----------
        activities:
            Raw activity list (may contain duplicates).

        Returns
        -------
        list[ActivityModel]
            Deduplicated list with ``len(result) <= len(activities)``.
        """
        seen: set[str] = set()
        result: list[ActivityModel] = []

        for activity in activities:
            if activity.dedup_hash not in seen:
                seen.add(activity.dedup_hash)
                result.append(activity)
            else:
                logger.debug(
                    "Duplicate skipped: hash=%s source=%s",
                    activity.dedup_hash[:12],
                    activity.source,
                )

        removed = len(activities) - len(result)
        if removed:
            logger.info(
                "Deduplicated %d → %d activities (%d duplicates removed)",
                len(activities),
                len(result),
                removed,
            )

        return result

    # -- Clustering — Req 11.2 ----------------------------------------------

    def cluster_by_topic(
        self, activities: list[ActivityModel]
    ) -> dict[str, list[ActivityModel]]:
        """Group activities by topic or project.

        Activities with an empty topic are grouped under ``"general"``.
        Within each group, activities are sorted by timestamp.

        Parameters
        ----------
        activities:
            Deduplicated activity list.

        Returns
        -------
        dict[str, list[ActivityModel]]
            Mapping of topic key → sorted activity list.
        """
        clusters: dict[str, list[ActivityModel]] = defaultdict(list)

        for activity in activities:
            key = activity.topic.strip() or activity.project.strip() or "general"
            clusters[key].append(activity)

        # Sort each cluster by timestamp
        for key in clusters:
            clusters[key].sort(key=lambda a: a.timestamp)

        logger.info(
            "Clustered %d activities into %d topic groups",
            len(activities),
            len(clusters),
        )

        return dict(clusters)

    # -- Daily summary — Req 11.3, 11.4, 11.5 ------------------------------

    def generate_daily_summary(
        self,
        activities: list[ActivityModel],
        date: str,
    ) -> str:
        """Generate a markdown daily summary.

        Groups activities by category (discussion, implementation,
        publication) and renders each group under its configured heading.

        Parameters
        ----------
        activities:
            Deduplicated and optionally clustered activity list.
        date:
            ISO-8601 date string for the summary header.

        Returns
        -------
        str
            Markdown-formatted daily summary.
        """
        if not activities:
            return (
                f"# {self._daily_headings['title']} — {date}\n\n"
                "_No activities recorded for this date._\n"
            )

        # Group by category
        categorized: dict[str, list[ActivityModel]] = defaultdict(list)
        for activity in activities:
            category = _classify_activity(activity)
            categorized[category].append(activity)

        lines: list[str] = [f"# {self._daily_headings['title']} — {date}\n"]

        category_heading_map = {
            "Discussion": self._daily_headings["discussion"],
            "Implementation": self._daily_headings["implementation"],
            "Publication": self._daily_headings["publication"],
            "Other": self._daily_headings["other"],
        }

        for category in ("Discussion", "Implementation", "Publication", "Other"):
            items = categorized.get(category, [])
            if not items:
                continue

            heading = category_heading_map[category]
            lines.append(f"\n## {heading}\n")

            for item in sorted(items, key=lambda a: a.timestamp):
                time_str = item.timestamp.strftime("%H:%M")
                project_tag = f" [{item.project}]" if item.project else ""
                topic_tag = f" ({item.topic})" if item.topic else ""
                lines.append(
                    f"- **{time_str}**{project_tag}{topic_tag}: {item.content}"
                )

        lines.append("")  # trailing newline
        return "\n".join(lines)

    # -- Standup update — Req 11.3 ------------------------------------------

    def generate_standup(self, activities: list[ActivityModel]) -> str:
        """Generate a concise standup update from activities.

        Produces a bullet-point summary suitable for daily standup
        meetings or Slack posts.

        Parameters
        ----------
        activities:
            Deduplicated activity list (typically one day's worth).

        Returns
        -------
        str
            Markdown-formatted standup update.
        """
        if not activities:
            return (
                f"# {self._standup_headings['title']}\n\n"
                "_No activities recorded._\n"
            )

        lines: list[str] = [f"# {self._standup_headings['title']}\n"]
        lines.append(f"\n## {self._standup_headings['yesterday']}\n")

        for item in sorted(activities, key=lambda a: a.timestamp):
            category = _classify_activity(item).lower()
            lines.append(f"- [{category}] {item.content}")

        lines.append(f"\n## {self._standup_headings['today']}\n")
        lines.append("- _(to be filled)_")

        lines.append(f"\n## {self._standup_headings['blockers']}\n")
        lines.append("- None")

        lines.append("")
        return "\n".join(lines)

    # -- Weekly summary — Req 11.3 ------------------------------------------

    def generate_weekly_summary(
        self,
        daily_summaries: list[str],
        extras: dict[str, Any] | None = None,
    ) -> str:
        """Generate a weekly summary from daily summaries.

        Combines multiple daily summaries into a single weekly overview
        with optional extra sections (wins, blockers, carryover, etc.).

        Parameters
        ----------
        daily_summaries:
            List of markdown daily summary strings.
        extras:
            Optional dict with keys like ``"wins"``, ``"blockers"``,
            ``"carryover"``, ``"priorities"`` — each a list of strings.

        Returns
        -------
        str
            Markdown-formatted weekly summary.
        """
        extras = extras or {}

        if not daily_summaries:
            return (
                f"# {self._weekly_headings['title']}\n\n"
                "_No activities recorded for this week._\n"
            )

        lines: list[str] = [f"# {self._weekly_headings['title']}\n"]

        # Highlights section from extras
        if extras:
            lines.append(f"\n## {self._weekly_headings['highlights']}\n")
            for section_name, items in extras.items():
                if items:
                    lines.append(f"\n### {section_name.replace('_', ' ').title()}\n")
                    for item in items:
                        lines.append(f"- {item}")

        # Daily breakdown
        lines.append(f"\n## {self._weekly_headings['details']}\n")
        for i, summary in enumerate(daily_summaries, 1):
            lines.append(f"\n### Day {i}\n")
            lines.append(summary)

        lines.append("")
        return "\n".join(lines)
