"""Meeting action item extraction — heuristic pattern matching.

Extracts structured data (summary, decisions, action items, blockers,
follow-ups) from meeting transcripts and notes using simple pattern
matching on known markers.

Validates: Requirements 21.1, 21.2
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

logger = logging.getLogger("autoplatform.meeting_to_action.extractor")


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class ActionItem:
    """A single extracted action item."""

    description: str
    owner: str = ""
    deadline: str = ""
    status: str = "open"


@dataclass
class MeetingExtraction:
    """Structured extraction result from a meeting transcript."""

    summary: str = ""
    decisions: list[str] = field(default_factory=list)
    action_items: list[ActionItem] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    follow_ups: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Marker patterns — used for heuristic extraction
# ---------------------------------------------------------------------------

# Action item markers: lines starting with these prefixes
_ACTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"^\s*ACTION\s*:\s*(.+)", re.IGNORECASE),
    re.compile(r"^\s*TODO\s*:\s*(.+)", re.IGNORECASE),
    re.compile(r"^\s*-\s*\[\s*\]\s*(.+)"),
    re.compile(r"^\s*\*\s*\[\s*\]\s*(.+)"),
    re.compile(r"^\s*AI\s*:\s*(.+)", re.IGNORECASE),
]

# Decision markers
_DECISION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"^\s*DECISION\s*:\s*(.+)", re.IGNORECASE),
    re.compile(r"^\s*Decided\s*:\s*(.+)", re.IGNORECASE),
    re.compile(r"^\s*AGREED\s*:\s*(.+)", re.IGNORECASE),
    re.compile(r"^\s*RESOLVED\s*:\s*(.+)", re.IGNORECASE),
]

# Blocker markers
_BLOCKER_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"^\s*BLOCKER\s*:\s*(.+)", re.IGNORECASE),
    re.compile(r"^\s*Blocked\s*:\s*(.+)", re.IGNORECASE),
    re.compile(r"^\s*BLOCKING\s*:\s*(.+)", re.IGNORECASE),
]

# Follow-up markers
_FOLLOW_UP_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"^\s*FOLLOW[\s-]*UP\s*:\s*(.+)", re.IGNORECASE),
    re.compile(r"^\s*FU\s*:\s*(.+)", re.IGNORECASE),
    re.compile(r"^\s*NEXT\s+STEP\s*:\s*(.+)", re.IGNORECASE),
]

# Owner extraction from action item text: "... @owner" or "... (owner: Name)"
# The @-mention pattern captures word chars only (no spaces) to avoid
# greedily consuming deadline markers like "by 2024-03-15".
_OWNER_PATTERN = re.compile(
    r"(?:@(\w+)|\(owner\s*:\s*([^)]+)\))", re.IGNORECASE
)

# Deadline extraction: "by YYYY-MM-DD" or "due YYYY-MM-DD" or "deadline: ..."
_DEADLINE_PATTERN = re.compile(
    r"(?:by|due|deadline\s*:)\s*(\d{4}-\d{2}-\d{2}|\w+\s+\d{1,2}(?:,?\s*\d{4})?)",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Extraction logic
# ---------------------------------------------------------------------------


def _match_line(
    line: str, patterns: list[re.Pattern[str]]
) -> str | None:
    """Return the captured group if any pattern matches, else None."""
    for pattern in patterns:
        m = pattern.match(line)
        if m:
            return m.group(1).strip()
    return None


def _extract_owner(text: str) -> tuple[str, str]:
    """Extract owner from action item text.

    Returns
    -------
    tuple[str, str]
        (cleaned_text, owner) — text with owner marker removed.
    """
    m = _OWNER_PATTERN.search(text)
    if m:
        owner = (m.group(1) or m.group(2) or "").strip()
        cleaned = text[: m.start()].rstrip() + text[m.end() :]
        return cleaned.strip(), owner
    return text, ""


def _extract_deadline(text: str) -> tuple[str, str]:
    """Extract deadline from action item text.

    Returns
    -------
    tuple[str, str]
        (cleaned_text, deadline) — text with deadline marker removed.
    """
    m = _DEADLINE_PATTERN.search(text)
    if m:
        deadline = m.group(1).strip()
        cleaned = text[: m.start()].rstrip() + text[m.end() :]
        return cleaned.strip(), deadline
    return text, ""


def _build_summary(lines: list[str], metadata: dict[str, str] | None) -> str:
    """Build a brief summary from metadata and first non-empty lines."""
    parts: list[str] = []

    if metadata:
        title = metadata.get("title", "")
        if title:
            parts.append(f"Meeting: {title}")
        meeting_date = metadata.get("date", metadata.get("meeting_date", ""))
        if meeting_date:
            parts.append(f"Date: {meeting_date}")
        project = metadata.get("project", "")
        if project:
            parts.append(f"Project: {project}")

    # Add first few non-empty content lines as context
    content_lines = [
        ln.strip() for ln in lines if ln.strip() and not ln.strip().startswith("#")
    ][:3]
    if content_lines:
        parts.append("Context: " + "; ".join(content_lines))

    return " | ".join(parts) if parts else "Meeting notes processed."


def extract_from_transcript(
    text: str, metadata: dict[str, str] | None = None
) -> MeetingExtraction:
    """Extract structured data from a meeting transcript or notes.

    Uses heuristic pattern matching to identify action items, decisions,
    blockers, and follow-ups from the input text.  The extraction does
    not fabricate items — the count of extracted items is always ≤ the
    number of matching markers in the input.

    Parameters
    ----------
    text:
        Raw meeting transcript or notes text.
    metadata:
        Optional dict with keys like ``"title"``, ``"date"``,
        ``"attendees"``, ``"type"``, ``"project"``.

    Returns
    -------
    MeetingExtraction
        Structured extraction with summary, decisions, action items,
        blockers, and follow-ups.
    """
    lines = text.splitlines()
    extraction = MeetingExtraction()

    for line in lines:
        # Check action items first
        action_text = _match_line(line, _ACTION_PATTERNS)
        if action_text:
            desc, owner = _extract_owner(action_text)
            desc, deadline = _extract_deadline(desc)
            extraction.action_items.append(
                ActionItem(
                    description=desc,
                    owner=owner,
                    deadline=deadline,
                )
            )
            continue

        # Check decisions
        decision_text = _match_line(line, _DECISION_PATTERNS)
        if decision_text:
            extraction.decisions.append(decision_text)
            continue

        # Check blockers
        blocker_text = _match_line(line, _BLOCKER_PATTERNS)
        if blocker_text:
            extraction.blockers.append(blocker_text)
            continue

        # Check follow-ups
        followup_text = _match_line(line, _FOLLOW_UP_PATTERNS)
        if followup_text:
            extraction.follow_ups.append(followup_text)
            continue

    # Build summary
    extraction.summary = _build_summary(lines, metadata)

    logger.info(
        "Extracted %d action items, %d decisions, %d blockers, %d follow-ups",
        len(extraction.action_items),
        len(extraction.decisions),
        len(extraction.blockers),
        len(extraction.follow_ups),
    )

    return extraction
