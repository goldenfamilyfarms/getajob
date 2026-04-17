"""Source adapter protocol and common activity data model.

Defines :class:`SourceAdapter` — the abstract base class that every
source ingestion adapter must implement — and :class:`ActivityModel` —
the normalized data model for all ingested activities.

Validates: Requirements 12.1, 12.3, 12.5
"""

from __future__ import annotations

import enum
import hashlib
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# ActivityType enum — Req 12.3
# ---------------------------------------------------------------------------


class ActivityType(str, enum.Enum):
    """Classification of ingested activity entries.

    Inherits from ``str`` so values serialize cleanly to JSON / DB.
    """

    CONVERSATION_ENTRY = "conversation_entry"
    CODING_ACTIVITY = "coding_activity"
    REPO_EVENT = "repo_event"
    MR_PR_EVENT = "mr_pr_event"
    JIRA_ACTIVITY = "jira_activity"


# ---------------------------------------------------------------------------
# ActivityModel — Req 12.3, 12.5
# ---------------------------------------------------------------------------


def _compute_dedup_hash(content: str, source: str, timestamp: datetime) -> str:
    """Compute a deterministic dedup hash from content + source + timestamp.

    Uses SHA-256 truncated to 64 hex characters for uniqueness without
    excessive storage overhead.
    """
    raw = f"{content}|{source}|{timestamp.isoformat()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass
class ActivityModel:
    """Normalized activity entry produced by source adapters.

    All source data is normalized into this common model so that
    downstream consumers (summarizer, daily synthesis, weekly review)
    work with a single schema regardless of origin.

    Parameters
    ----------
    source:
        Identifier of the source adapter that produced this entry
        (e.g. ``"chatgpt"``, ``"git"``, ``"github"``).
    activity_type:
        Classification of the activity.
    content:
        Human-readable description of the activity.
    timestamp:
        When the activity occurred.
    topic:
        Optional topic or category label.
    project:
        Optional project name or identifier.
    dedup_hash:
        Content hash for deduplication.  Auto-computed from
        ``content + source + timestamp`` if not provided.
    """

    source: str
    activity_type: ActivityType
    content: str
    timestamp: datetime
    topic: str = ""
    project: str = ""
    dedup_hash: str = ""

    def __post_init__(self) -> None:
        """Auto-compute dedup_hash if not explicitly provided."""
        if not self.dedup_hash:
            self.dedup_hash = _compute_dedup_hash(
                self.content, self.source, self.timestamp
            )

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a plain dict for JSON / DB storage."""
        return {
            "source": self.source,
            "activity_type": self.activity_type.value,
            "content": self.content,
            "timestamp": self.timestamp.isoformat(),
            "topic": self.topic,
            "project": self.project,
            "dedup_hash": self.dedup_hash,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ActivityModel:
        """Reconstruct an ActivityModel from a dict.

        Parameters
        ----------
        data:
            Dict with keys matching :meth:`to_dict` output.
        """
        return cls(
            source=data["source"],
            activity_type=ActivityType(data["activity_type"]),
            content=data["content"],
            timestamp=datetime.fromisoformat(data["timestamp"]),
            topic=data.get("topic", ""),
            project=data.get("project", ""),
            dedup_hash=data.get("dedup_hash", ""),
        )


# ---------------------------------------------------------------------------
# SourceAdapter ABC — Req 12.1
# ---------------------------------------------------------------------------


class SourceAdapter(ABC):
    """Abstract base class for pluggable source ingestion.

    Each concrete adapter connects to a specific data source (ChatGPT
    export, Git log, GitHub API, etc.) and returns a list of
    :class:`ActivityModel` entries normalized to the common schema.

    Subclasses must implement :meth:`ingest`.
    """

    @property
    @abstractmethod
    def adapter_name(self) -> str:
        """Human-readable name of this adapter (e.g. ``"chatgpt"``)."""
        ...

    @abstractmethod
    def ingest(
        self,
        config: dict[str, Any],
        date_filter: str | None = None,
    ) -> list[ActivityModel]:
        """Ingest activities from the source.

        Parameters
        ----------
        config:
            Source-specific configuration (API keys, paths, etc.).
        date_filter:
            Optional ISO-8601 date string (``YYYY-MM-DD``) to limit
            ingestion to a single day.

        Returns
        -------
        list[ActivityModel]
            Normalized activity entries.  Returns an empty list on
            connection failure (no workflow abort).
        """
        ...
