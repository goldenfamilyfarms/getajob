"""Tests for automation_platform.core.database and automation_platform.core.models.

Covers:
- DatabaseManager session creation, table creation, WAL mode
- WorkflowRun CRUD operations
- AuditLog with JSON fields
- NotionSyncState and NotionSyncQueue operations
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

from automation_platform.core.database import DatabaseError, DatabaseManager
from automation_platform.core.models import (
    AuditLog,
    Base,
    NotionSyncQueue,
    NotionSyncState,
    WorkflowRun,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def db(tmp_path: Path) -> DatabaseManager:
    """Create a DatabaseManager with a temp SQLite file and tables."""
    db_path = tmp_path / "test.db"
    mgr = DatabaseManager(db_path)
    mgr.create_tables()
    yield mgr
    mgr.close()


# ---------------------------------------------------------------------------
# DatabaseManager basics
# ---------------------------------------------------------------------------


class TestDatabaseManager:
    def test_creates_parent_dirs(self, tmp_path: Path) -> None:
        nested = tmp_path / "a" / "b" / "c" / "test.db"
        mgr = DatabaseManager(nested)
        assert nested.parent.is_dir()
        mgr.close()

    def test_create_tables_idempotent(self, db: DatabaseManager) -> None:
        # Calling twice should not raise.
        db.create_tables()
        db.create_tables()

    def test_get_session_returns_session(self, db: DatabaseManager) -> None:
        session = db.get_session()
        assert session is not None
        session.close()

    def test_wal_mode_enabled(self, db: DatabaseManager) -> None:
        with db.engine.connect() as conn:
            result = conn.execute(text("PRAGMA journal_mode"))
            mode = result.scalar()
        assert mode == "wal"

    def test_migrate_is_noop(self, db: DatabaseManager) -> None:
        # Should not raise.
        db.migrate()

    def test_close_disposes_engine(self, tmp_path: Path) -> None:
        mgr = DatabaseManager(tmp_path / "close_test.db")
        mgr.create_tables()
        mgr.close()
        # Engine pool is disposed; new connections still possible via
        # recreate but the pool itself is cleared.


# ---------------------------------------------------------------------------
# WorkflowRun CRUD
# ---------------------------------------------------------------------------


class TestWorkflowRun:
    def test_create_and_read(self, db: DatabaseManager) -> None:
        now = datetime.now(timezone.utc)
        run = WorkflowRun(
            workflow_name="linkedin",
            start_time=now,
            status="SUCCESS",
            input_params_hash="abc123",
        )
        with db.get_session() as session:
            session.add(run)
            session.commit()
            run_id = run.id

        with db.get_session() as session:
            loaded = session.get(WorkflowRun, run_id)
            assert loaded is not None
            assert loaded.workflow_name == "linkedin"
            assert loaded.status == "SUCCESS"
            assert loaded.input_params_hash == "abc123"
            assert loaded.end_time is None
            assert loaded.error_details is None

    def test_update_status_and_end_time(self, db: DatabaseManager) -> None:
        run = WorkflowRun(
            workflow_name="daily_synthesis",
            start_time=datetime.now(timezone.utc),
            status="RUNNING",
        )
        with db.get_session() as session:
            session.add(run)
            session.commit()
            run_id = run.id

        end = datetime.now(timezone.utc)
        with db.get_session() as session:
            loaded = session.get(WorkflowRun, run_id)
            loaded.status = "FAILED"
            loaded.end_time = end
            loaded.error_details = "Timeout after 30s"
            session.commit()

        with db.get_session() as session:
            loaded = session.get(WorkflowRun, run_id)
            assert loaded.status == "FAILED"
            assert loaded.end_time is not None
            assert loaded.error_details == "Timeout after 30s"

    def test_stores_workflow_status_as_string(self, db: DatabaseManager) -> None:
        """WorkflowStatus enum value stored as plain string."""
        from automation_platform.core.retry import WorkflowStatus

        run = WorkflowRun(
            workflow_name="books",
            start_time=datetime.now(timezone.utc),
            status=WorkflowStatus.PARTIAL_SUCCESS.value,
        )
        with db.get_session() as session:
            session.add(run)
            session.commit()
            run_id = run.id

        with db.get_session() as session:
            loaded = session.get(WorkflowRun, run_id)
            assert loaded.status == "PARTIAL_SUCCESS"

    def test_multiple_runs_queryable(self, db: DatabaseManager) -> None:
        with db.get_session() as session:
            for name in ("linkedin", "linkedin", "books"):
                session.add(
                    WorkflowRun(
                        workflow_name=name,
                        start_time=datetime.now(timezone.utc),
                        status="SUCCESS",
                    )
                )
            session.commit()

        with db.get_session() as session:
            linkedin_runs = (
                session.query(WorkflowRun)
                .filter_by(workflow_name="linkedin")
                .all()
            )
            assert len(linkedin_runs) == 2


# ---------------------------------------------------------------------------
# AuditLog with JSON fields
# ---------------------------------------------------------------------------


class TestAuditLog:
    def test_create_with_json_fields(self, db: DatabaseManager) -> None:
        run = WorkflowRun(
            workflow_name="linkedin",
            start_time=datetime.now(timezone.utc),
            status="SUCCESS",
        )
        with db.get_session() as session:
            session.add(run)
            session.commit()
            run_id = run.id

        log = AuditLog(
            workflow_name="linkedin",
            run_id=run_id,
            action_type="submit_application",
            target_entity="job-12345",
            outcome="SUCCESS",
            file_paths=["/reports/linkedin_2024.json", "/reports/linkedin_2024.md"],
            user_prompts=["Confirm submit?"],
            source_inputs=["resume.pdf"],
            notion_pages=["page-abc"],
            pipeline_stage="applied",
        )
        with db.get_session() as session:
            session.add(log)
            session.commit()
            log_id = log.id

        with db.get_session() as session:
            loaded = session.get(AuditLog, log_id)
            assert loaded.workflow_name == "linkedin"
            assert loaded.run_id == run_id
            assert loaded.action_type == "submit_application"
            assert loaded.outcome == "SUCCESS"
            assert loaded.file_paths == [
                "/reports/linkedin_2024.json",
                "/reports/linkedin_2024.md",
            ]
            assert loaded.user_prompts == ["Confirm submit?"]
            assert loaded.source_inputs == ["resume.pdf"]
            assert loaded.notion_pages == ["page-abc"]
            assert loaded.pipeline_stage == "applied"

    def test_audit_log_without_run(self, db: DatabaseManager) -> None:
        """AuditLog can exist without a parent WorkflowRun (run_id=None)."""
        log = AuditLog(
            workflow_name="manual",
            action_type="cleanup",
            outcome="SUCCESS",
        )
        with db.get_session() as session:
            session.add(log)
            session.commit()
            log_id = log.id

        with db.get_session() as session:
            loaded = session.get(AuditLog, log_id)
            assert loaded.run_id is None
            assert loaded.file_paths is None

    def test_audit_log_relationship(self, db: DatabaseManager) -> None:
        """WorkflowRun.audit_logs relationship works."""
        run = WorkflowRun(
            workflow_name="books",
            start_time=datetime.now(timezone.utc),
            status="SUCCESS",
        )
        with db.get_session() as session:
            session.add(run)
            session.commit()
            run_id = run.id

        with db.get_session() as session:
            for action in ("split_pdf", "generate_manifest"):
                session.add(
                    AuditLog(
                        workflow_name="books",
                        run_id=run_id,
                        action_type=action,
                        outcome="SUCCESS",
                    )
                )
            session.commit()

        with db.get_session() as session:
            loaded_run = session.get(WorkflowRun, run_id)
            assert len(loaded_run.audit_logs) == 2

    def test_query_by_workflow_and_outcome(self, db: DatabaseManager) -> None:
        """Req 30.4: query audit_log by workflow name and status."""
        with db.get_session() as session:
            session.add(
                AuditLog(
                    workflow_name="linkedin",
                    action_type="apply",
                    outcome="SUCCESS",
                )
            )
            session.add(
                AuditLog(
                    workflow_name="linkedin",
                    action_type="apply",
                    outcome="FAILED",
                )
            )
            session.add(
                AuditLog(
                    workflow_name="books",
                    action_type="split",
                    outcome="SUCCESS",
                )
            )
            session.commit()

        with db.get_session() as session:
            results = (
                session.query(AuditLog)
                .filter_by(workflow_name="linkedin", outcome="SUCCESS")
                .all()
            )
            assert len(results) == 1
            assert results[0].action_type == "apply"


# ---------------------------------------------------------------------------
# NotionSyncState
# ---------------------------------------------------------------------------


class TestNotionSyncState:
    def test_create_and_read(self, db: DatabaseManager) -> None:
        state = NotionSyncState(
            item_id="book-001",
            notion_page_id="page-xyz",
            sync_status="synced",
            last_synced=datetime.now(timezone.utc),
        )
        with db.get_session() as session:
            session.add(state)
            session.commit()
            state_id = state.id

        with db.get_session() as session:
            loaded = session.get(NotionSyncState, state_id)
            assert loaded.item_id == "book-001"
            assert loaded.notion_page_id == "page-xyz"
            assert loaded.sync_status == "synced"
            assert loaded.last_synced is not None

    def test_item_id_unique(self, db: DatabaseManager) -> None:
        with db.get_session() as session:
            session.add(NotionSyncState(item_id="dup-item", sync_status="pending"))
            session.commit()

        with pytest.raises(Exception):
            with db.get_session() as session:
                session.add(
                    NotionSyncState(item_id="dup-item", sync_status="pending")
                )
                session.commit()

    def test_update_sync_status(self, db: DatabaseManager) -> None:
        with db.get_session() as session:
            session.add(NotionSyncState(item_id="item-a", sync_status="pending"))
            session.commit()

        with db.get_session() as session:
            state = (
                session.query(NotionSyncState).filter_by(item_id="item-a").one()
            )
            state.sync_status = "synced"
            state.last_synced = datetime.now(timezone.utc)
            session.commit()

        with db.get_session() as session:
            state = (
                session.query(NotionSyncState).filter_by(item_id="item-a").one()
            )
            assert state.sync_status == "synced"


# ---------------------------------------------------------------------------
# NotionSyncQueue
# ---------------------------------------------------------------------------


class TestNotionSyncQueue:
    def test_create_and_read(self, db: DatabaseManager) -> None:
        entry = NotionSyncQueue(
            source_workflow="books",
            source_id="book-001",
            sync_type="create_page",
            payload={"title": "My Book", "chunks": 5},
            status="pending",
        )
        with db.get_session() as session:
            session.add(entry)
            session.commit()
            entry_id = entry.id

        with db.get_session() as session:
            loaded = session.get(NotionSyncQueue, entry_id)
            assert loaded.source_workflow == "books"
            assert loaded.source_id == "book-001"
            assert loaded.sync_type == "create_page"
            assert loaded.payload == {"title": "My Book", "chunks": 5}
            assert loaded.status == "pending"
            assert loaded.notion_page_id is None
            assert loaded.error_message is None

    def test_update_after_sync(self, db: DatabaseManager) -> None:
        with db.get_session() as session:
            entry = NotionSyncQueue(
                source_workflow="daily_synthesis",
                source_id="summary-2024-01-15",
                sync_type="create_page",
                payload={"date": "2024-01-15"},
                status="pending",
            )
            session.add(entry)
            session.commit()
            entry_id = entry.id

        with db.get_session() as session:
            loaded = session.get(NotionSyncQueue, entry_id)
            loaded.status = "completed"
            loaded.notion_page_id = "notion-page-123"
            session.commit()

        with db.get_session() as session:
            loaded = session.get(NotionSyncQueue, entry_id)
            assert loaded.status == "completed"
            assert loaded.notion_page_id == "notion-page-123"

    def test_record_error(self, db: DatabaseManager) -> None:
        with db.get_session() as session:
            entry = NotionSyncQueue(
                source_workflow="meeting",
                source_id="meeting-42",
                sync_type="upload_file",
                status="pending",
            )
            session.add(entry)
            session.commit()
            entry_id = entry.id

        with db.get_session() as session:
            loaded = session.get(NotionSyncQueue, entry_id)
            loaded.status = "failed"
            loaded.error_message = "Notion API rate limit exceeded"
            session.commit()

        with db.get_session() as session:
            loaded = session.get(NotionSyncQueue, entry_id)
            assert loaded.status == "failed"
            assert "rate limit" in loaded.error_message

    def test_query_pending(self, db: DatabaseManager) -> None:
        with db.get_session() as session:
            session.add(
                NotionSyncQueue(
                    source_workflow="books",
                    source_id="b1",
                    sync_type="create_page",
                    status="pending",
                )
            )
            session.add(
                NotionSyncQueue(
                    source_workflow="books",
                    source_id="b2",
                    sync_type="create_page",
                    status="completed",
                )
            )
            session.add(
                NotionSyncQueue(
                    source_workflow="daily",
                    source_id="d1",
                    sync_type="create_page",
                    status="pending",
                )
            )
            session.commit()

        with db.get_session() as session:
            pending = (
                session.query(NotionSyncQueue).filter_by(status="pending").all()
            )
            assert len(pending) == 2
