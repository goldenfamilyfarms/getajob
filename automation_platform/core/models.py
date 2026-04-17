"""Shared SQLAlchemy ORM models for the automation platform.

Defines the declarative base and all shared models consumed across workflows:
- WorkflowRun: execution records for every workflow invocation
- AuditLog: structured audit trail of actions, outcomes, and artifacts
- Checkpoint: per-step progress tracking for workflow resume support
- NotionSyncState: per-item Notion sync tracking
- NotionSyncQueue: queue of pending Notion sync operations

All models use SQLAlchemy 2.0 ``Mapped`` / ``mapped_column`` style.

Validates: Requirements 9.2, 9.3, 30.1, 30.2, 30.3, 30.4, 36.1
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import JSON


# ---------------------------------------------------------------------------
# Declarative Base
# ---------------------------------------------------------------------------


class Base(DeclarativeBase):
    """Base class for all platform ORM models."""

    pass


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------


def _utcnow() -> datetime:
    """Return the current UTC datetime (timezone-aware)."""
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# WorkflowRun — Req 30.1, 30.3
# ---------------------------------------------------------------------------


class WorkflowRun(Base):
    """Record of a single workflow execution."""

    __tablename__ = "workflow_run"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    workflow_name: Mapped[str] = mapped_column(String(128), nullable=False)
    start_time: Mapped[datetime] = mapped_column(nullable=False, default=_utcnow)
    end_time: Mapped[datetime | None] = mapped_column(nullable=True, default=None)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="RUNNING")
    input_params_hash: Mapped[str | None] = mapped_column(
        String(64), nullable=True, default=None
    )
    error_details: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)

    # Relationship to audit log entries
    audit_logs: Mapped[list[AuditLog]] = relationship(
        "AuditLog", back_populates="workflow_run", cascade="all, delete-orphan"
    )

    # Relationship to checkpoints
    checkpoints: Mapped[list[Checkpoint]] = relationship(
        "Checkpoint", back_populates="workflow_run", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("ix_workflow_run_name_status", "workflow_name", "status"),
    )


# ---------------------------------------------------------------------------
# Checkpoint — Req 36.1 (resume/restart support)
# ---------------------------------------------------------------------------


class Checkpoint(Base):
    """Per-step progress checkpoint for workflow resume support.

    Each checkpoint records the completion of a significant step within
    a workflow run, enabling the runner to skip already-completed steps
    when resuming after an interruption.
    """

    __tablename__ = "checkpoint"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("workflow_run.id"), nullable=False
    )
    step_name: Mapped[str] = mapped_column(String(256), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(nullable=False, default=_utcnow)
    data: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True, default=None
    )

    # Relationship back to workflow run
    workflow_run: Mapped[WorkflowRun] = relationship(
        "WorkflowRun", back_populates="checkpoints"
    )

    __table_args__ = (
        Index("ix_checkpoint_run_id", "run_id"),
        Index("ix_checkpoint_run_step", "run_id", "step_name"),
    )


# ---------------------------------------------------------------------------
# AuditLog — Req 30.2, 30.4
# ---------------------------------------------------------------------------


class AuditLog(Base):
    """Structured audit trail entry for a workflow action."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    workflow_name: Mapped[str] = mapped_column(String(128), nullable=False)
    run_id: Mapped[int | None] = mapped_column(
        ForeignKey("workflow_run.id"), nullable=True, default=None
    )
    action_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_entity: Mapped[str | None] = mapped_column(
        String(256), nullable=True, default=None
    )
    timestamp: Mapped[datetime] = mapped_column(nullable=False, default=_utcnow)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)

    # JSON-serializable fields
    file_paths: Mapped[list[str] | None] = mapped_column(
        JSON, nullable=True, default=None
    )
    user_prompts: Mapped[list[str] | None] = mapped_column(
        JSON, nullable=True, default=None
    )
    source_inputs: Mapped[list[str] | None] = mapped_column(
        JSON, nullable=True, default=None
    )
    notion_pages: Mapped[list[str] | None] = mapped_column(
        JSON, nullable=True, default=None
    )
    pipeline_stage: Mapped[str | None] = mapped_column(
        String(64), nullable=True, default=None
    )

    # Relationship back to workflow run
    workflow_run: Mapped[WorkflowRun | None] = relationship(
        "WorkflowRun", back_populates="audit_logs"
    )

    __table_args__ = (
        Index("ix_audit_log_workflow_status", "workflow_name", "outcome"),
        Index("ix_audit_log_timestamp", "timestamp"),
    )


# ---------------------------------------------------------------------------
# NotionSyncState — Req 9.3 (Notion sync state tracking)
# ---------------------------------------------------------------------------


class NotionSyncState(Base):
    """Tracks per-item Notion sync status."""

    __tablename__ = "notion_sync_state"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    item_id: Mapped[str] = mapped_column(String(256), nullable=False, unique=True)
    notion_page_id: Mapped[str | None] = mapped_column(
        String(256), nullable=True, default=None
    )
    sync_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )
    last_synced: Mapped[datetime | None] = mapped_column(nullable=True, default=None)


# ---------------------------------------------------------------------------
# NotionSyncQueue — Req 9.3 (queue for pending sync operations)
# ---------------------------------------------------------------------------


class NotionSyncQueue(Base):
    """Queue entry for a pending Notion sync operation."""

    __tablename__ = "notion_sync_queue"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source_workflow: Mapped[str] = mapped_column(String(128), nullable=False)
    source_id: Mapped[str] = mapped_column(String(256), nullable=False)
    sync_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True, default=None
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )
    notion_page_id: Mapped[str | None] = mapped_column(
        String(256), nullable=True, default=None
    )
    error_message: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )

    __table_args__ = (
        Index("ix_notion_sync_queue_status", "status"),
    )
