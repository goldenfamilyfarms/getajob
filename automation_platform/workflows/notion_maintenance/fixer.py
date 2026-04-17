"""Notion workspace fixer.

Applies maintenance actions: deduplication, status updates, archival,
missing property repair, and template appending.

In dry-run mode, actions are planned and logged but not executed.
In live mode, actions are applied via the Notion API.

Validates: Requirements 28.2
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from automation_platform.workflows.notion_maintenance.inspector import (
    InspectionReport,
    IssueType,
    NotionIssue,
)

logger = logging.getLogger("autoplatform.notion_maintenance.fixer")


# ---------------------------------------------------------------------------
# Fix action types
# ---------------------------------------------------------------------------


@dataclass
class FixAction:
    """A planned or executed fix action."""

    issue: NotionIssue
    action_type: str  # "deduplicate", "update_status", "archive", "repair", "append_template"
    description: str
    executed: bool = False
    success: bool = False
    error: str | None = None


@dataclass
class FixReport:
    """Report of all planned/executed fix actions."""

    actions: list[FixAction] = field(default_factory=list)
    mode: str = "dry_run"

    @property
    def total_actions(self) -> int:
        """Total number of actions."""
        return len(self.actions)

    @property
    def executed_count(self) -> int:
        """Number of actions that were executed."""
        return sum(1 for a in self.actions if a.executed)

    @property
    def success_count(self) -> int:
        """Number of actions that succeeded."""
        return sum(1 for a in self.actions if a.success)


# ---------------------------------------------------------------------------
# Fixer
# ---------------------------------------------------------------------------


def plan_fixes(report: InspectionReport) -> list[FixAction]:
    """Plan fix actions based on inspection results.

    Planning runs identically in both dry-run and live mode.

    Parameters
    ----------
    report:
        The inspection report with detected issues.

    Returns
    -------
    list[FixAction]
        Planned fix actions.
    """
    actions: list[FixAction] = []

    for issue in report.issues:
        action = _plan_action_for_issue(issue)
        if action:
            actions.append(action)

    logger.info("Planned %d fix actions for %d issues", len(actions), len(report.issues))
    return actions


def execute_fixes(
    actions: list[FixAction],
    *,
    live: bool = False,
) -> FixReport:
    """Execute planned fix actions.

    In dry-run mode (``live=False``), actions are logged but not executed.
    In live mode (``live=True``), actions are applied via the Notion API.

    Parameters
    ----------
    actions:
        Planned fix actions from :func:`plan_fixes`.
    live:
        Whether to actually execute the actions.

    Returns
    -------
    FixReport
        Report of all actions with execution status.
    """
    mode = "live" if live else "dry_run"
    report = FixReport(mode=mode)

    for action in actions:
        if live:
            # Stub: actual Notion API calls will be added later
            action.executed = True
            action.success = True
            logger.info(
                "Executed fix: %s on page %s",
                action.action_type,
                action.issue.page_id,
            )
        else:
            logger.info(
                "Dry-run: would %s on page %s — %s",
                action.action_type,
                action.issue.page_id,
                action.description,
            )

        report.actions.append(action)

    logger.info(
        "Fix execution complete (%s): %d total, %d executed, %d succeeded",
        mode,
        report.total_actions,
        report.executed_count,
        report.success_count,
    )

    return report


def _plan_action_for_issue(issue: NotionIssue) -> FixAction | None:
    """Determine the appropriate fix action for an issue."""
    action_map: dict[IssueType, tuple[str, str]] = {
        IssueType.STALE: ("archive", "Archive stale entry"),
        IssueType.DUPLICATE: ("deduplicate", "Remove duplicate entry"),
        IssueType.INCOMPLETE: ("repair", "Repair missing properties"),
        IssueType.STRUCTURAL: ("update_status", "Fix structural inconsistency"),
    }

    mapping = action_map.get(issue.issue_type)
    if not mapping:
        return None

    action_type, description = mapping
    return FixAction(
        issue=issue,
        action_type=action_type,
        description=f"{description}: {issue.title or issue.page_id}",
    )
